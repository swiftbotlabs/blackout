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
// again, so forks that wake up side by side find each other by themselves. They do not wake up at the same moment, and a
// server that is without its peers for a second or two elects another leader. So a machine that wakes up from a snapshot
// holds its programs still at once, and a fork does so until all that woke up with it can hear each other.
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

	lookEvery   = 5 * time.Millisecond
	lookCalmly  = 100 * time.Millisecond
	greetFresh  = 50 * time.Millisecond
	greetEvery  = 250 * time.Millisecond
	greetCalmly = time.Second
	// A fork gets its address a moment after it woke up. A machine that still has the one it had was moved, not forked.
	settles = 2 * time.Second
	// For so long after it got its address a machine says hello more often. For so long, and for as long as its programs
	// are held still, it keeps what goes out to a peer it has not met yet. After that a peer that is not there has lost
	// power.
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
	tun   *os.File
	udp   *net.UDPConn
	self  netip.Addr
	block int                  // how many leading bits the addresses of one virtax network share
	here  func() netip.Addr    // this machine's virtax address now, or no address while it has none
	woken func() string        // says something else each time that this machine went on from a snapshot
	hold  func(still bool)     // holds the programs still, or lets them go on
	spent func() time.Duration // the processor time that the programs have had
	life  nonce                // drawn at the start: a fork has its source's, a machine that lost power a new one

	mu      sync.Mutex
	last    bool                      // nobody will freeze this machine again
	at      netip.Addr                // this machine's virtax address
	since   time.Time                 // since when
	looked  time.Time                 // the last look
	used    time.Duration             // what spent said then
	mark    string                    // and what woken said
	woke    time.Time                 // the last look before this machine went on from a snapshot
	before  time.Duration             // what spent said then
	held    bool                      // the programs are held still
	stilled time.Time                 // since when, or since when they were the last time
	outer   map[netip.Addr]netip.Addr // overlay address -> virtax address
	inner   map[netip.Addr]netip.Addr // virtax address -> overlay address
	blocked map[netip.Addr]bool
	waiting map[netip.Addr][][]byte // for peers not met yet
	dirs    map[netip.Addr]*direction
	asleep  map[netip.Addr]*direction // dirs as they were when this machine was frozen, if it is a fork
}

func newOverlay(self string, block int, last bool, hold func(still bool), spent func() time.Duration) (*overlay, error) {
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
	mark, err := snapshots()
	if err != nil {
		return nil, fmt.Errorf("the guest module of virtax: %w", err)
	}
	woken := func() string { s, _ := snapshots(); return s }
	o := &overlay{tun: tun, udp: udp, self: addr, block: block, last: last, here: virtaxAddress, woken: woken, mark: mark, hold: hold, spent: spent, life: newMark(),
		outer: map[netip.Addr]netip.Addr{}, inner: map[netip.Addr]netip.Addr{}, blocked: map[netip.Addr]bool{}, waiting: map[netip.Addr][][]byte{}, dirs: map[netip.Addr]*direction{}}
	go o.out()
	go o.in()
	go o.attend()
	return o, nil
}

// attend looks after the machine's own address, and says hello.
func (o *overlay) attend() {
	var greeted time.Time
	for {
		o.look()
		o.mu.Lock()
		looks, greets := o.pace()
		o.mu.Unlock()
		if time.Since(greeted) >= greets {
			greeted = time.Now()
			o.greet(o.neighbours()...)
		}
		time.Sleep(looks)
	}
}

// pace says how often this machine looks whether it woke up as another one, and how often it says hello. A machine that
// may be frozen has to look often, so that its forks do. But each look is work for the worker too, and there are a hundred
// machines on it when many futures run at once. One that is new says hello to all, and they answer, so
// nobody needs to call out for those that are still to come. The lock is held.
func (o *overlay) pace() (looks, greets time.Duration) {
	switch {
	case time.Since(o.since) < fresh:
		return lookEvery, greetFresh
	case o.held && o.since.After(o.woke): // a fork that waits for the others
		return lookCalmly, greetEvery
	case o.last:
		return lookCalmly, greetCalmly
	}
	return lookEvery, greetEvery
}

// waits says whether a peer that is not there may still come. The lock is held.
func (o *overlay) waits() bool { return o.held || time.Since(o.since) < fresh }

// look sees whether this machine went on from a snapshot, and holds its programs still if so. Then it compares the
// machine's virtax address with the one it had. Another one means that it is a fork: it puts aside what it knew, and
// forgets where its peers were, because that is where its source's peers are.
func (o *overlay) look() {
	o.mu.Lock()
	defer o.mu.Unlock()
	if mark := o.woken(); mark != o.mark {
		o.mark, o.woke, o.before = mark, o.looked, o.used
		o.still(true)
	}
	o.looked, o.used = time.Now(), o.spent()
	now := o.here()
	if now == o.at || !now.IsValid() {
		if o.held && now == o.at && o.since.Before(o.woke) && time.Since(o.woke) > settles {
			o.still(false)
		}
		return
	}
	fork := o.at.IsValid()
	o.at, o.since = now, time.Now()
	clear(o.outer)
	clear(o.inner)
	clear(o.waiting)
	if fork {
		o.still(true) // it is already, unless the address took long to come
		o.asleep, o.dirs = o.dirs, map[netip.Addr]*direction{}
		for peer, d := range o.asleep { // not a copy: a fork reads its memory in as it touches it, and is in a hurry now
			o.dirs[peer] = &direction{tx: d.tx, rx: d.rx, rxMark: d.rxMark, life: d.life, before: d}
		}
		clear(o.blocked)
	}
}

// still is called with the lock held.
func (o *overlay) still(still bool) {
	if still == o.held {
		return
	}
	if still {
		o.stilled = time.Now()
	}
	o.held = still
	o.hold(still)
}

// snapshots is what virtax's guest module says of the snapshots this machine went on from: how many, and why.
func snapshots() (string, error) {
	s, err := os.ReadFile("/sys/kernel/virtax/restored")
	return string(s), err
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
		if o.waits() {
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
		} else if o.waits() && len(o.waiting[to]) < keeps {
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

// sent says which mark this machine had given to a numbered packet for a peer when it was frozen, or "" when it had
// never sent that number, or forgot it. If a peer had got the number with a mark, and this machine had given it another
// mark or none, the peer's past holds a message this machine's past does not: the two were not frozen at one consistent
// instant.
func (o *overlay) sent(q sentQuestion) (map[string]string, error) {
	past, err := o.past(q.At)
	marks := map[string]string{}
	for p, number := range q.Numbers {
		peer, bad := netip.ParseAddr(p)
		if bad != nil {
			return nil, bad
		}
		marks[p] = ""
		d := past[peer]
		for d != nil && d.before != nil && number <= d.before.tx { // it was sent before an earlier freeze, and none since
			d = d.before
		}
		if d != nil && number <= d.tx && number+remembers > d.tx {
			marks[p] = hex.EncodeToString(d.marks[number%remembers][:])
		}
	}
	return marks, err
}

type awake struct {
	At    string   `json:"at"`    // the virtax address this machine has as a fork
	Peers []string `json:"peers"` // the overlay addresses of those that woke up with it
}

// together waits until this fork has heard from all that woke up with it.
func (o *overlay) together(a awake, patience time.Duration) error {
	if _, err := o.past(a.At); err != nil {
		return err
	}
	for end := time.Now().Add(patience); ; time.Sleep(4 * lookEvery) {
		silent := ""
		o.mu.Lock()
		for _, p := range a.Peers {
			if peer, err := netip.ParseAddr(p); err != nil || !o.outer[peer].IsValid() {
				silent = p
			}
		}
		o.mu.Unlock()
		if silent == "" {
			return nil
		}
		if time.Now().After(end) {
			return errors.New("no word from " + silent)
		}
	}
}

// went says how a fork's programs came to go on, in milliseconds.
type went struct {
	Alone int64 `json:"alone_ms"` // the processor time they had had since the freeze when they stood still, at most
	Held  int64 `json:"held_ms"`  // for how long they were held still, by the machine's own clock
}

// goOn lets the programs of a fork go on, for the last time or until the fork is frozen itself.
func (o *overlay) goOn(last bool) went {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.last = last && o.held // of a machine that woke up as no other one, any program in it could say so
	w := went{(o.spent() - o.before).Milliseconds(), time.Since(o.stilled).Milliseconds()}
	o.still(false)
	return w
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
