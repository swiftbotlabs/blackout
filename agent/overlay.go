package main

import (
	"bytes"
	"crypto/rand"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"net/netip"
	"os"
	"sync"
	"time"

	"golang.org/x/sys/unix"
)

// The overlay gives every machine an address that a fork keeps. Virtax gives each fork a new address, which would end
// every TCP connection the frozen programs hold. On the overlay those programs see the address they had, and only the
// map from overlay address to virtax address changes.
//
// Nobody outside tells the machines who is where. Each says hello to every address of its virtax network, again and
// again, so forks that wake up side by side find each other by themselves. That has to be quick: a server that kept
// running should notice as little as possible, and after a second or two without its peers it elects another leader.
//
// Every packet of the programs carries a number per direction and a mark no other packet has. The sender remembers the
// marks it used, the receiver the last one it got. A machine that wakes up as a fork puts that aside before anything new
// arrives. It is enough to check that a set of frozen machines is one consistent instant; see sent.
const (
	port      = 4200
	header    = 1 + 8 + 16 // kind, number, mark
	mtu       = 1450 - 28 - header
	remembers = 1 << 14

	kindData  = 1
	kindHello = 2 // followed by the sender's overlay address and its life

	lookEvery  = 20 * time.Millisecond
	greetEvery = 250 * time.Millisecond
	// For so long after it got its address, a machine says hello at every look, and keeps what its programs send to a
	// peer it has not met yet. After that a peer that is not there has lost power.
	fresh = 2 * time.Second
	keeps = 64 // packets for one peer
)

// A mark is eight random bytes and the time in nanoseconds. A fork starts with its source's random state, so until the
// kernel reseeds it, it could draw the bytes its source drew after the capture. With the time beside them a packet sent
// again after the fork cannot pass for the first.
type nonce [16]byte

func newMark() (m nonce) {
	rand.Read(m[:8])
	binary.BigEndian.PutUint64(m[8:], uint64(time.Now().UnixNano()))
	return m
}

type direction struct {
	tx     uint64           // the number of the last packet sent
	marks  [remembers]nonce // what the last packets were sent with, packet n at n modulo remembers
	rx     uint64           // the highest number received
	rxMark nonce
	life   nonce      // of the peer, when it sent that
	before *direction // as it was when this machine woke up last: older marks are only there
}

type overlay struct {
	tun    *os.File
	udp    *net.UDPConn
	self   netip.Addr
	block  int               // how many leading bits the addresses of one virtax network share
	here   func() netip.Addr // this machine's virtax address now, or no address while it has none
	forked func()            // called each time this machine woke up as a fork
	life   nonce             // drawn at the start: a fork has its source's, a machine that lost power a new one

	mu      sync.Mutex
	at      netip.Addr                // this machine's virtax address
	since   time.Time                 // since when
	looked  time.Time                 // when it last looked and still had it
	outer   map[netip.Addr]netip.Addr // overlay address -> virtax address
	inner   map[netip.Addr]netip.Addr // virtax address -> overlay address
	blocked map[netip.Addr]bool
	waiting map[netip.Addr][][]byte // for peers not met yet
	dirs    map[netip.Addr]*direction
	asleep  map[netip.Addr]*direction    // dirs as they were when this machine was frozen
	slept   time.Time                    // when that was, to within a look
	apart   map[netip.Addr]time.Duration // from then until a peer was met again
}

func newOverlay(self string, block int, forked func()) (*overlay, error) {
	addr, err := netip.ParseAddr(self)
	if err != nil {
		return nil, err
	}
	tun, err := openTun("bo0", addr)
	if err != nil {
		return nil, fmt.Errorf("the overlay device: %w", err)
	}
	udp, err := net.ListenUDP("udp4", &net.UDPAddr{Port: port})
	if err != nil {
		return nil, err
	}
	o := &overlay{tun: tun, udp: udp, self: addr, block: block, here: virtaxAddress, forked: forked, life: newMark(),
		outer: map[netip.Addr]netip.Addr{}, inner: map[netip.Addr]netip.Addr{}, blocked: map[netip.Addr]bool{}, waiting: map[netip.Addr][][]byte{}, dirs: map[netip.Addr]*direction{}}
	go o.out()
	go o.in()
	go o.attend()
	return o, nil
}

// attend looks after the machine's own address, and says hello.
func (o *overlay) attend() {
	var greeted time.Time
	for range time.Tick(lookEvery) {
		o.look()
		o.mu.Lock()
		new := time.Since(o.since) < fresh
		o.mu.Unlock()
		if new || time.Since(greeted) >= greetEvery {
			greeted = time.Now()
			o.greet(o.neighbours()...)
		}
	}
}

// look compares the machine's virtax address with the one it had. Another one means that it is a fork that woke up: it
// puts aside what it knew, and forgets where its peers were, because that is where its source's peers are.
func (o *overlay) look() {
	o.mu.Lock()
	now := o.here()
	if now == o.at {
		o.looked = time.Now()
	}
	if now == o.at || !now.IsValid() {
		o.mu.Unlock()
		return
	}
	fork := o.at.IsValid()
	o.at, o.since = now, time.Now()
	clear(o.outer)
	clear(o.inner)
	clear(o.waiting)
	if fork {
		o.slept, o.apart, o.asleep, o.dirs = o.looked, map[netip.Addr]time.Duration{}, o.dirs, map[netip.Addr]*direction{}
		for peer, d := range o.asleep { // not a copy: a fork reads its memory in as it touches it, and is in a hurry now
			o.dirs[peer] = &direction{tx: d.tx, rx: d.rx, rxMark: d.rxMark, life: d.life, before: d}
		}
		clear(o.blocked)
	}
	o.mu.Unlock()
	if fork {
		o.forked()
	}
}

func virtaxAddress() netip.Addr {
	s, err := unix.Socket(unix.AF_INET, unix.SOCK_DGRAM|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return netip.Addr{}
	}
	defer unix.Close(s)
	ifr, err := unix.NewIfreq("eth0")
	if err != nil || unix.IoctlIfreq(s, unix.SIOCGIFADDR, ifr) != nil {
		return netip.Addr{}
	}
	a, err := ifr.Inet4Addr()
	if err != nil {
		return netip.Addr{}
	}
	return netip.AddrFrom4([4]byte(a))
}

// whenForked does something once, as soon as this machine is a fork of the one that called it.
func whenForked(do func()) {
	was := virtaxAddress()
	for range time.Tick(lookEvery) {
		if now := virtaxAddress(); now.IsValid() && now != was {
			if was.IsValid() {
				do()
				return
			}
			was = now
		}
	}
}

// neighbours are all the addresses the machines of this cluster can have.
func (o *overlay) neighbours() (all []netip.Addr) {
	o.mu.Lock()
	defer o.mu.Unlock()
	if !o.at.IsValid() {
		return nil
	}
	network := netip.PrefixFrom(o.at, o.block).Masked()
	for a := network.Addr(); network.Contains(a); a = a.Next() {
		if a != o.at {
			all = append(all, a)
		}
	}
	return all
}

func (o *overlay) greet(at ...netip.Addr) {
	self := o.self.As4()
	hello := append(append([]byte{kindHello}, self[:]...), o.life[:]...)
	for _, a := range at {
		o.udp.WriteToUDPAddrPort(hello, netip.AddrPortFrom(a, port)) // nobody there is no failure
	}
}

// meet takes a hello. One from a machine that is new here is answered, so that both know at once.
func (o *overlay) meet(from, who netip.Addr, life nonce) {
	o.look() // a machine that is greeted may not have noticed yet that it woke up
	o.mu.Lock()
	news := who != o.self && o.at.IsValid() && netip.PrefixFrom(o.at, o.block).Contains(from) && o.outer[who] != from
	if news {
		delete(o.inner, o.outer[who])
		o.outer[who], o.inner[from] = from, who
		if d := o.dir(who); d.life != life { // it lost power, and its packets count from one again
			d.rx, d.rxMark, d.life = 0, nonce{}, life
		}
		if _, before := o.apart[who]; o.asleep != nil && !before {
			o.apart[who] = time.Since(o.slept)
		}
		if time.Since(o.since) < fresh {
			for _, packet := range o.waiting[who] {
				o.send(who, packet)
			}
		}
		delete(o.waiting, who)
	}
	o.mu.Unlock()
	if news {
		o.greet(from)
	}
}

func (o *overlay) stopTalkingTo(peers []string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	clear(o.blocked)
	for _, p := range peers {
		if a, err := netip.ParseAddr(p); err == nil {
			o.blocked[a] = true
		}
	}
}

func (o *overlay) dir(peer netip.Addr) *direction {
	d := o.dirs[peer]
	if d == nil {
		d = &direction{}
		o.dirs[peer] = d
	}
	return d
}

func (o *overlay) out() {
	buf := make([]byte, 65536)
	for {
		n, err := o.tun.Read(buf)
		if err != nil {
			fail("reading the overlay device: " + err.Error())
		}
		if n < 20 || buf[0]>>4 != 4 {
			continue
		}
		to := netip.AddrFrom4([4]byte(buf[16:20]))
		o.mu.Lock()
		if _, met := o.outer[to]; met {
			o.send(to, buf[:n])
		} else if time.Since(o.since) < fresh && len(o.waiting[to]) < keeps {
			o.waiting[to] = append(o.waiting[to], bytes.Clone(buf[:n]))
		}
		o.mu.Unlock()
	}
}

// send is called with the lock held, so that numbers leave in order: a packet the receiver has means that every lower
// number was sent too.
func (o *overlay) send(to netip.Addr, packet []byte) {
	if o.blocked[to] {
		return
	}
	d, m := o.dir(to), newMark()
	d.tx++
	d.marks[d.tx%remembers] = m
	framed := binary.BigEndian.AppendUint64([]byte{kindData}, d.tx)
	framed = append(append(framed, m[:]...), packet...)
	o.udp.WriteToUDPAddrPort(framed, netip.AddrPortFrom(o.outer[to], port))
}

func (o *overlay) in() {
	buf := make([]byte, 65536)
	for {
		n, sender, err := o.udp.ReadFromUDPAddrPort(buf)
		if err != nil {
			continue
		}
		switch from := sender.Addr().Unmap(); {
		case n == 5+len(o.life) && buf[0] == kindHello:
			o.meet(from, netip.AddrFrom4([4]byte(buf[1:5])), nonce(buf[5:n]))
		case n >= header+20 && buf[0] == kindData:
			o.take(from, buf[:n])
		}
	}
}

func (o *overlay) take(from netip.Addr, packet []byte) {
	o.mu.Lock()
	defer o.mu.Unlock()
	peer, known := o.inner[from]
	if !known || o.blocked[peer] || !between(packet[header:], peer, o.self) {
		return
	}
	d := o.dir(peer)
	if number := binary.BigEndian.Uint64(packet[1:]); number > d.rx {
		d.rx = number
		copy(d.rxMark[:], packet[9:header])
	}
	// The write is under the lock as well: a packet is counted before the programs here can act on it.
	o.tun.Write(packet[header:])
}

// between says whether an IPv4 packet is from one overlay address to another. A machine whose map is out of date can
// send to an address that is somebody else's by now, and nobody may take that for a message to themselves.
func between(packet []byte, from, to netip.Addr) bool {
	return len(packet) >= 20 && packet[0]>>4 == 4 &&
		netip.AddrFrom4([4]byte(packet[12:16])) == from && netip.AddrFrom4([4]byte(packet[16:20])) == to
}

// past is what this machine knew when it was frozen. The one who asks says which virtax address the machine has now, and
// it answers once it has noticed that by itself: never before it woke up, and never about an earlier sleep.
func (o *overlay) past(at string) (map[netip.Addr]*direction, error) {
	for end := time.Now().Add(20 * time.Second); time.Now().Before(end); time.Sleep(lookEvery) {
		o.mu.Lock()
		asleep, awake := o.asleep, o.asleep != nil && o.at.String() == at
		o.mu.Unlock()
		if awake {
			return asleep, nil // nobody changes it any more
		}
	}
	return nil, errors.New("this machine does not know that it is a fork at " + at)
}

type received struct {
	Number uint64 `json:"number"`
	Mark   string `json:"mark"`
	Life   string `json:"life"` // the peer's; one that lost power since then cannot vouch for what it had sent
}

type memory struct {
	Life string              `json:"life"`
	From map[string]received `json:"from"` // by peer
}

// seen says, for each peer, the last packet this machine had got from it when it was frozen.
func (o *overlay) seen(at string) (memory, error) {
	past, err := o.past(at)
	r := memory{hex.EncodeToString(o.life[:]), map[string]received{}}
	for peer, d := range past {
		r.From[peer.String()] = received{d.rx, hex.EncodeToString(d.rxMark[:]), hex.EncodeToString(d.life[:])}
	}
	return r, err
}

type sentQuestion struct {
	At      string            `json:"at"`
	Numbers map[string]uint64 `json:"numbers"` // by peer
}

type sentMark struct {
	Mark string `json:"mark"` // "" when this machine had never sent that number, or forgot it
	Last uint64 `json:"last"`
}

// sent says which mark this machine had given to a numbered packet for a peer when it was frozen. If a peer had got the
// number with a mark, and this machine had given it another mark or none, the peer's past holds a message this
// machine's past does not: the two were not frozen at one consistent instant.
func (o *overlay) sent(q sentQuestion) (map[string]sentMark, error) {
	past, err := o.past(q.At)
	r := map[string]sentMark{}
	for p, number := range q.Numbers {
		peer, bad := netip.ParseAddr(p)
		if bad != nil {
			return nil, bad
		}
		m := sentMark{}
		if d := past[peer]; d != nil {
			m.Last = d.tx
			for d.before != nil && number <= d.before.tx { // it was sent before an earlier freeze, and none since
				d = d.before
			}
			if number <= d.tx && number+remembers > d.tx {
				x := d.marks[number%remembers]
				m.Mark = hex.EncodeToString(x[:])
			}
		}
		r[p] = m
	}
	return r, err
}

// alone says for how long this machine was without each peer it knew when it was frozen, in milliseconds by its own
// clock: until they met again or, if they did not, until now.
func (o *overlay) alone() map[string]int64 {
	o.mu.Lock()
	defer o.mu.Unlock()
	r := map[string]int64{}
	for peer := range o.asleep {
		t, met := o.apart[peer]
		if !met {
			t = time.Since(o.slept)
		}
		r[peer.String()] = t.Milliseconds()
	}
	return r
}

func openTun(name string, addr netip.Addr) (*os.File, error) {
	fd, err := unix.Open("/dev/net/tun", unix.O_RDWR|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	ifr, err := unix.NewIfreq(name)
	if err != nil {
		return nil, err
	}
	ifr.SetUint16(unix.IFF_TUN | unix.IFF_NO_PI)
	if err := unix.IoctlIfreq(fd, unix.TUNSETIFF, ifr); err != nil {
		return nil, err
	}
	s, err := unix.Socket(unix.AF_INET, unix.SOCK_DGRAM|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	defer unix.Close(s)
	set := func(req uint, f func(*unix.Ifreq) error) error {
		r, err := unix.NewIfreq(name)
		if err == nil {
			err = f(r)
		}
		if err == nil {
			err = unix.IoctlIfreq(s, req, r)
		}
		return err
	}
	a4 := addr.As4()
	for _, step := range []error{
		set(unix.SIOCSIFMTU, func(r *unix.Ifreq) error { r.SetUint32(mtu); return nil }),
		set(unix.SIOCSIFADDR, func(r *unix.Ifreq) error { return r.SetInet4Addr(a4[:]) }),
		set(unix.SIOCSIFNETMASK, func(r *unix.Ifreq) error { return r.SetInet4Addr([]byte{255, 255, 255, 0}) }),
		set(unix.SIOCSIFFLAGS, func(r *unix.Ifreq) error { r.SetUint16(unix.IFF_UP | unix.IFF_RUNNING); return nil }),
	} {
		if step != nil {
			return nil, step
		}
	}
	if err := unix.SetNonblock(fd, true); err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), "/dev/net/tun"), nil
}
