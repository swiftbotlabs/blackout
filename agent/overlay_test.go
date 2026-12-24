package main

import (
	"encoding/binary"
	"encoding/hex"
	"net"
	"net/netip"
	"slices"
	"testing"
	"time"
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

func peer(a string) netip.Addr { return netip.MustParseAddr(a) }

// An overlay without devices: what goes out goes nowhere.
func bare(t *testing.T, self, here string) *overlay {
	udp, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { udp.Close() })
	o := &overlay{udp: udp, self: peer(self), block: 28, woken: func() string { return "" }, hold: func(bool) {}, spent: func() time.Duration { return 0 }, outer: map[netip.Addr]netip.Addr{},
		inner: map[netip.Addr]netip.Addr{}, blocked: map[netip.Addr]bool{}, waiting: map[netip.Addr][][]byte{}, dirs: map[netip.Addr]*direction{}}
	o.moveTo(here)
	return o
}

// moveTo gives the machine another virtax address, or none, and lets it look.
func (o *overlay) moveTo(here string) {
	a, _ := netip.ParseAddr(here)
	o.here = func() netip.Addr { return a }
	o.look()
}

// wake lets the machine go on from a snapshot, as virtax's guest module tells it, and lets it look.
func (o *overlay) wake() {
	mark := o.mark + "again"
	o.woken = func() string { return mark }
	o.look()
}

// The check of the cut: a machine vouches only for what it had sent when it was frozen, with the mark it had then.
func TestAForkAnswersForItsPast(t *testing.T) {
	o, n2 := bare(t, "10.200.0.1", "10.96.0.1"), peer("10.200.0.2")
	d := o.dir(n2)
	d.tx, d.marks[7], d.rx, d.rxMark = 7, nonce{1, 2, 3}, 5, nonce{9}
	o.look()
	if o.asleep != nil {
		t.Fatal("a machine that kept its address took itself for a fork")
	}
	o.moveTo("")
	if o.asleep != nil {
		t.Fatal("a machine without an address took itself for a fork")
	}
	o.moveTo("10.97.0.1")
	if o.asleep == nil {
		t.Fatal("a fork did not notice that it is one")
	}
	// The fork runs on, and counts on from there.
	if d = o.dir(n2); d.tx != 7 || d.rx != 5 {
		t.Fatalf("goes on from %d and %d", d.tx, d.rx)
	}
	d.tx, d.marks[7], d.marks[8], d.rx, d.rxMark = 8, nonce{4}, nonce{5}, 6, nonce{6}

	seen, err := o.seen("10.97.0.1")
	if got := seen.From["10.200.0.2"]; err != nil || got.Number != 5 || got.Mark[:2] != "09" {
		t.Errorf("had received %+v, %v", got, err)
	}
	sent, err := o.sent(sentQuestion{"10.97.0.1", map[string]uint64{"10.200.0.2": 7}})
	if mark := sent["10.200.0.2"]; err != nil || mark != "01020300000000000000000000000000" {
		t.Errorf("had sent %q, %v", mark, err)
	}
	if sent, _ = o.sent(sentQuestion{"10.97.0.1", map[string]uint64{"10.200.0.2": 8}}); sent["10.200.0.2"] != "" {
		t.Error("a number it had not sent has a mark")
	}
}

func TestAMarkIsForgottenOnceItsPlaceIsTaken(t *testing.T) {
	o, n2 := bare(t, "10.200.0.1", "10.96.0.1"), peer("10.200.0.2")
	d := o.dir(n2)
	d.tx = remembers + 7
	d.marks[7], d.marks[8] = nonce{1}, nonce{2}
	o.moveTo("10.97.0.1")
	for number, want := range map[uint64]string{7: "", 8: "02", remembers + 7: "01", remembers + 8: ""} {
		sent, _ := o.sent(sentQuestion{"10.97.0.1", map[string]uint64{"10.200.0.2": number}})
		if got := sent["10.200.0.2"]; got[:min(2, len(got))] != want {
			t.Errorf("number %d has the mark %q, want %q", number, got, want)
		}
	}
}

// Who is where: only what the machines of this very network say counts, and a fork forgets where its source's peers are.
func TestMeet(t *testing.T) {
	o, n2, n3 := bare(t, "10.200.0.1", "10.96.0.1"), peer("10.200.0.2"), peer("10.200.0.3")
	o.meet(peer("10.96.0.2"), n2, nonce{1})
	o.meet(peer("10.96.0.40"), n3, nonce{1})                // outside the block
	o.meet(peer("10.96.0.5"), peer("10.200.0.1"), nonce{1}) // says it is this machine
	if len(o.outer) != 1 || o.outer[n2] != peer("10.96.0.2") || o.inner[peer("10.96.0.2")] != n2 {
		t.Fatalf("knows %v", o.outer)
	}
	o.stopTalkingTo([]string{"10.200.0.2"})
	o.moveTo("10.97.0.1")
	if len(o.outer)+len(o.inner)+len(o.blocked) != 0 {
		t.Fatalf("a fork still knows %v and %v", o.outer, o.blocked)
	}
	o.meet(peer("10.96.0.2"), n2, nonce{1}) // a hello that lay in the socket when the machine was frozen
	if len(o.outer) != 0 {
		t.Fatal("a fork took a hello of its source's peer")
	}
	o.meet(peer("10.97.0.2"), n2, nonce{1})
	if o.outer[n2] != peer("10.97.0.2") {
		t.Fatalf("knows %v", o.outer)
	}
}

// Forks wake up one after another, and none of them goes on without the others.
func TestAForkWaitsForThoseThatWokeUpWithIt(t *testing.T) {
	o, n2 := bare(t, "10.200.0.1", "10.96.0.1"), peer("10.200.0.2")
	o.meet(peer("10.96.0.2"), n2, nonce{1})
	still, spent := false, 5*time.Second
	o.hold = func(s bool) { still = s }
	o.spent = func() time.Duration { return spent }
	o.look()
	spent += 20 * time.Millisecond
	o.wake()
	if !still {
		t.Fatal("it runs on until it has its address")
	}
	spent += 3 * time.Millisecond // it does not stand still at once
	time.Sleep(20 * time.Millisecond)
	o.moveTo("10.97.0.1")
	all, done := awake{"10.97.0.1", []string{"10.200.0.2"}}, make(chan error, 1)
	if err := o.together(all, 0); err == nil || err.Error() != "no word from 10.200.0.2" {
		t.Errorf("without its peer: %v", err)
	}
	go func() { done <- o.together(all, time.Minute) }()
	select {
	case err := <-done:
		t.Fatalf("did not wait: %v", err)
	case <-time.After(20 * time.Millisecond):
	}
	o.meet(peer("10.97.0.2"), n2, nonce{1})
	if err := <-done; err != nil || !still {
		t.Error(err, still)
	}
	if went := o.goOn(true); still || went.Alone != 23 || went.Held < 40 {
		t.Errorf("held is %v, it had %d ms alone and was held for %d", still, went.Alone, went.Held)
	}
}

// Virtax can also move a machine to another worker while it runs. It keeps its address then, and nobody else woke up.
func TestAMachineThatWasMovedGoesOnByItself(t *testing.T) {
	o := bare(t, "10.200.0.1", "10.96.0.1")
	var held []bool
	var spent time.Duration
	o.hold = func(still bool) { held = append(held, still) }
	o.spent = func() time.Duration { return spent }
	o.wake()
	o.look()
	o.since, o.woke = o.since.Add(-2*settles), o.woke.Add(-settles)
	o.look()
	spent = time.Second
	o.look()
	if !slices.Equal(held, []bool{true, false}) || o.asleep != nil {
		t.Fatalf("held still: %v", held)
	}
	o.moveTo("10.97.0.1") // a fork, whose address was as late as that
	if !slices.Equal(held, []bool{true, false, true}) || o.goOn(true).Alone != 1000 {
		t.Errorf("held still: %v", held)
	}
}

func TestAMachineThatIsNotFrozenAgainRests(t *testing.T) {
	o := bare(t, "10.200.0.1", "10.96.0.1")
	says := func(when string, looks, greets time.Duration) {
		t.Helper()
		if l, g := o.pace(); l != looks || g != greets {
			t.Errorf("%s: it looks every %v and says hello every %v", when, l, g)
		}
	}
	later := func() { o.since, o.woke = o.since.Add(-fresh), o.woke.Add(-fresh) }
	says("while it is new", lookEvery, greetFresh)
	later()
	says("while it may be frozen", lookEvery, greetEvery)
	o.wake()
	says("while it has no address after it woke up", lookEvery, greetEvery)
	o.moveTo("10.97.0.1")
	says("while it is new as a fork", lookEvery, greetFresh)
	later()
	says("while it waits for the others", lookCalmly, greetEvery)
	o.goOn(false)
	says("when it goes on and may be frozen", lookEvery, greetEvery)
	o.goOn(true)
	says("when it is told that it goes on, and was not held still", lookEvery, greetEvery)
	o.still(true)
	o.goOn(true)
	says("when it goes on for the last time", lookCalmly, greetCalmly)
}

// A peer that lost power counts its packets from one again, and one that woke up as a fork goes on counting.
func TestAPeerThatLostPowerCountsAgain(t *testing.T) {
	o, n2 := bare(t, "10.200.0.1", "10.96.0.1"), peer("10.200.0.2")
	hears := func(from string, number uint64) uint64 {
		framed := binary.BigEndian.AppendUint64([]byte{kindData}, number)
		o.take(peer(from), append(append(framed, make([]byte, len(nonce{}))...), packet("10.200.0.2", "10.200.0.1")...))
		return o.dir(n2).rx
	}
	o.meet(peer("10.96.0.2"), n2, nonce{1})
	if got := hears("10.96.0.2", 900); got != 900 {
		t.Fatalf("heard %d", got)
	}
	o.moveTo("10.97.0.1")
	o.meet(peer("10.97.0.2"), n2, nonce{1})
	if got := hears("10.97.0.2", 3); got != 900 {
		t.Errorf("a fork of the peer began again at %d", got)
	}
	o.moveTo("10.98.0.1")
	o.meet(peer("10.98.0.2"), n2, nonce{2})
	if got := hears("10.98.0.2", 3); got != 3 {
		t.Errorf("a peer that lost power goes on at %d", got)
	}
	if seen, err := o.seen("10.98.0.1"); err != nil || seen.From["10.200.0.2"].Number != 900 {
		t.Errorf("what it had heard before is now %v, %v", seen, err)
	}
}

// Two cuts, as blackout checks them: what n1 had got from n2, against what n2 says that it had sent.
func TestTheCheckOfASecondCut(t *testing.T) {
	n1, n2 := bare(t, "10.200.0.1", "10.96.0.1"), bare(t, "10.200.0.2", "10.96.0.2")
	n1.life, n2.life = nonce{1}, nonce{2}
	meet := func(a, b *overlay) { a.meet(b.at, b.self, b.life); b.meet(a.at, a.self, a.life) }
	sends := func(from, to *overlay) { // one packet that arrives
		from.mu.Lock()
		from.send(to.self, packet(from.self.String(), to.self.String()))
		d := from.dir(to.self)
		framed := binary.BigEndian.AppendUint64([]byte{kindData}, d.tx)
		framed = append(append(framed, d.marks[d.tx%remembers][:]...), packet(from.self.String(), to.self.String())...)
		from.mu.Unlock()
		to.take(from.at, framed)
	}
	fork := func(network string, all ...*overlay) {
		for _, o := range all {
			o.moveTo(network + o.self.String()[len("10.200.0"):])
		}
	}
	judge := func(want string) {
		t.Helper()
		seen, _ := n1.seen(n1.at.String())
		got := seen.From["10.200.0.2"]
		sent, _ := n2.sent(sentQuestion{n2.at.String(), map[string]uint64{"10.200.0.1": got.Number}})
		is := "one instant"
		if got.Life != hex.EncodeToString(n2.life[:]) {
			is = "nobody can say"
		} else if sent["10.200.0.1"] != got.Mark {
			is = "not one instant"
		}
		if is != want {
			t.Errorf("%s, want %s: got number %d with %s, the sender says %q", is, want, got.Number, got.Mark, sent["10.200.0.1"])
		}
	}
	meet(n1, n2)
	for range 5 {
		sends(n2, n1)
	}
	fork("10.97.0", n1, n2)
	judge("one instant")
	meet(n1, n2)
	fork("10.98.0", n1, n2) // and not one packet between the two cuts
	judge("one instant")
	meet(n1, n2)
	sends(n2, n1)
	fork("10.99.0", n1, n2)
	judge("one instant")

	meet(n1, n2)
	fork("10.100.0", n2)
	n2.meet(n1.at, n1.self, n1.life) // carelessly: n2 is captured first, and n1 hears more from the one that runs on
	d := n1.dir(n2.self)
	d.rx, d.rxMark = d.rx+1, newMark()
	fork("10.100.0", n1)
	judge("not one instant")

	n2 = bare(t, "10.200.0.2", "10.101.0.2") // it lost power, and the power goes again before n1 has met it
	n2.life = nonce{3}
	fork("10.101.0", n1)
	fork("10.102.0", n1, n2)
	judge("nobody can say")
}

func TestNeighbours(t *testing.T) {
	o := bare(t, "10.200.0.1", "")
	if len(o.neighbours()) != 0 {
		t.Error("a machine without an address has neighbours")
	}
	o.moveTo("10.96.0.18")
	all := o.neighbours()
	if len(all) != 15 || all[0] != peer("10.96.0.16") || all[14] != peer("10.96.0.31") {
		t.Errorf("got %v", all)
	}
}

// What goes out before a machine met its peer again is kept as long as the peer may still come, and no longer.
func TestPacketsWaitForAPeer(t *testing.T) {
	o, n2 := bare(t, "10.200.0.1", "10.96.0.1"), peer("10.200.0.2")
	o.waiting[n2] = [][]byte{packet("10.200.0.1", "10.200.0.2"), packet("10.200.0.1", "10.200.0.2")}
	o.meet(peer("10.96.0.2"), n2, nonce{1})
	if o.dir(n2).tx != 2 || len(o.waiting[n2]) != 0 {
		t.Errorf("sent %d, %d still wait", o.dir(n2).tx, len(o.waiting[n2]))
	}
	wakes := func(network string) {
		o.moveTo(network + ".1")
		o.waiting[n2] = [][]byte{packet("10.200.0.1", "10.200.0.2")}
		o.since = o.since.Add(-fresh)
	}
	wakes("10.97.0")
	o.meet(peer("10.97.0.2"), n2, nonce{1})
	if o.dir(n2).tx != 3 || len(o.waiting[n2]) != 0 {
		t.Error("a packet did not wait for a fork that woke up late")
	}
	wakes("10.98.0")
	o.goOn(true)
	o.meet(peer("10.98.0.2"), n2, nonce{1})
	if o.dir(n2).tx != 3 || len(o.waiting[n2]) != 0 {
		t.Error("a packet waited for a server that had lost power")
	}
}
