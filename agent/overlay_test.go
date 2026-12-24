package main

import (
	"net/netip"
	"testing"
)

func packet(from, to string) []byte {
	p := make([]byte, 28)
	p[0] = 0x45
	f, t := netip.MustParseAddr(from).As4(), netip.MustParseAddr(to).As4()
	copy(p[12:], f[:])
	copy(p[16:], t[:])
	return p
}

func TestBetween(t *testing.T) {
	n1, n2, n3 := netip.MustParseAddr("10.200.0.1"), netip.MustParseAddr("10.200.0.2"), netip.MustParseAddr("10.200.0.3")
	if !between(packet("10.200.0.1", "10.200.0.2"), n1, n2) {
		t.Error("a right packet was refused")
	}
	if between(packet("10.200.0.1", "10.200.0.3"), n1, n2) {
		t.Error("a packet for another machine was taken")
	}
	if between(packet("10.200.0.3", "10.200.0.2"), n1, n2) {
		t.Error("a packet under another machine's name was taken")
	}
	if between(packet("10.200.0.1", "10.200.0.2")[:12], n1, n2) || between(nil, n3, n2) {
		t.Error("a stump was taken")
	}
}

// The check of the cut: a number is vouched for only with the nonce it was sent with.
func TestSentKnowsItsNonces(t *testing.T) {
	peer := netip.MustParseAddr("10.200.0.2")
	o := &overlay{dirs: map[netip.Addr]*direction{}}
	d := o.dir(peer)
	d.tx, d.nonces[7] = 7, nonce{1, 2, 3}
	if got := o.sent(map[string]uint64{"10.200.0.2": 7})["10.200.0.2"]; got.Mark != "01020300000000000000000000000000" || got.Last != 7 {
		t.Errorf("got %+v", got)
	}
	if got := o.sent(map[string]uint64{"10.200.0.2": 8})["10.200.0.2"]; got.Mark != "" {
		t.Errorf("a number never sent has the mark %q", got.Mark)
	}
}
