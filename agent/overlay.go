package main

import (
	"crypto/rand"
	"encoding/binary"
	"encoding/hex"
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
// Every packet carries a number per direction and a mark no other packet has. The sender remembers the marks it used, the receiver
// the last one it got. That is enough to check that a set of frozen machines is one consistent instant; see sent.
const (
	port      = 4200
	header    = 1 + 8 + 16 // kind, number, mark
	mtu       = 1450 - 28 - header
	remembers = 1 << 14
)

// A mark is eight random bytes and the time in nanoseconds. A fork
// starts with its source's random state, so until the kernel reseeds it, it could draw the bytes its source drew after
// the capture. With the time beside them a packet sent again after the fork cannot pass for the first.
type nonce [16]byte

func newMark() (m nonce) {
	rand.Read(m[:8])
	binary.BigEndian.PutUint64(m[8:], uint64(time.Now().UnixNano()))
	return m
}

type direction struct {
	tx     uint64
	nonces map[uint64]nonce
	rx     uint64 // the highest number received
	rxMark nonce
	got    uint64 // packets received
}

type overlay struct {
	tun  *os.File
	udp  *net.UDPConn
	self netip.Addr

	mu      sync.Mutex
	outer   map[netip.Addr]netip.AddrPort
	inner   map[netip.Addr]netip.Addr // virtax address -> overlay address
	blocked map[netip.Addr]bool
	dirs    map[netip.Addr]*direction
}

func newOverlay(self string) (*overlay, error) {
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
	o := &overlay{tun: tun, udp: udp, self: addr, outer: map[netip.Addr]netip.AddrPort{}, inner: map[netip.Addr]netip.Addr{},
		blocked: map[netip.Addr]bool{}, dirs: map[netip.Addr]*direction{}}
	go o.out()
	go o.in()
	return o, nil
}

func (o *overlay) setPeers(peers map[string]string) {
	o.mu.Lock()
	defer o.mu.Unlock()
	clear(o.outer)
	clear(o.inner)
	for in, out := range peers {
		i, err1 := netip.ParseAddr(in)
		v, err2 := netip.ParseAddr(out)
		if err1 != nil || err2 != nil || i == o.self {
			continue
		}
		o.outer[i] = netip.AddrPortFrom(v, port)
		o.inner[v] = i
	}
}

func (o *overlay) block(peers []string) {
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
		d = &direction{nonces: map[uint64]nonce{}}
		o.dirs[peer] = d
	}
	return d
}

func (o *overlay) out() {
	buf := make([]byte, header+65536)
	for {
		n, err := o.tun.Read(buf[header:])
		if err != nil {
			fail("reading the overlay device: " + err.Error())
		}
		if n < 20 || buf[header]>>4 != 4 {
			continue
		}
		to := netip.AddrFrom4([4]byte(buf[header+16 : header+20]))
		o.mu.Lock()
		dst, known := o.outer[to]
		if !known || o.blocked[to] {
			o.mu.Unlock()
			continue
		}
		d := o.dir(to)
		d.tx++
		mark := newMark()
		d.nonces[d.tx] = mark
		delete(d.nonces, d.tx-remembers)
		buf[0] = 1
		binary.BigEndian.PutUint64(buf[1:], d.tx)
		copy(buf[9:], mark[:])
		// Under the lock, so that numbers leave in order: a packet the receiver has means every lower number was sent too.
		o.udp.WriteToUDPAddrPort(buf[:header+n], dst)
		o.mu.Unlock()
	}
}

func (o *overlay) in() {
	buf := make([]byte, 65536)
	for {
		n, from, err := o.udp.ReadFromUDPAddrPort(buf)
		if err != nil || n < header+20 || buf[0] != 1 {
			continue
		}
		o.mu.Lock()
		peer, known := o.inner[from.Addr().Unmap()]
		if !known || o.blocked[peer] || !between(buf[header:n], peer, o.self) {
			o.mu.Unlock()
			continue
		}
		d := o.dir(peer)
		d.got++
		if num := binary.BigEndian.Uint64(buf[1:]); num > d.rx {
			d.rx = num
			copy(d.rxMark[:], buf[9:header])
		}
		// The write is under the lock as well: a packet is counted before the programs here can act on it.
		o.tun.Write(buf[header:n])
		o.mu.Unlock()
	}
}

// between says whether an IPv4 packet is from one overlay address to another. A machine whose map is out of date can
// send to an address that is somebody else's by now, and nobody may take that for a message to themselves.
func between(packet []byte, from, to netip.Addr) bool {
	return len(packet) >= 20 && packet[0]>>4 == 4 &&
		netip.AddrFrom4([4]byte(packet[12:16])) == from && netip.AddrFrom4([4]byte(packet[16:20])) == to
}

type received struct {
	Number uint64 `json:"number"`
	Mark   string `json:"mark"`
	Got    uint64 `json:"got"`
}

// seen says, for each peer, the last packet this machine got from it.
func (o *overlay) seen() map[string]received {
	o.mu.Lock()
	defer o.mu.Unlock()
	r := map[string]received{}
	for p, d := range o.dirs {
		r[p.String()] = received{d.rx, hex.EncodeToString(d.rxMark[:]), d.got}
	}
	return r
}

type sentMark struct {
	Mark string `json:"mark"` // "" when this machine never sent that number, or forgot it
	Last uint64 `json:"last"`
}

// sent says which nonce this machine gave to a numbered packet for a peer. If a peer got number n with a nonce, and
// this machine's past holds another nonce for n or none, the peer's past holds a message this machine's does not: the
// two were not frozen at one consistent instant. A fork that runs on uses n again with a new nonce, so it is told too.
func (o *overlay) sent(q map[string]uint64) map[string]sentMark {
	o.mu.Lock()
	defer o.mu.Unlock()
	r := map[string]sentMark{}
	for p, num := range q {
		a, err := netip.ParseAddr(p)
		if err != nil {
			continue
		}
		d := o.dir(a)
		m := sentMark{Last: d.tx}
		if x, ok := d.nonces[num]; ok {
			m.Mark = hex.EncodeToString(x[:])
		}
		r[p] = m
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
