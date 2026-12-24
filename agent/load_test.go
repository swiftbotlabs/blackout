package main

import (
	"testing"
	"time"
)

func at(s int) time.Time { return time.Unix(int64(1000+s), 0) }

func TestCompare(t *testing.T) {
	acked := map[string]time.Time{"a": at(1), "b": at(2), "c": at(3), "d": at(4)}
	for _, c := range []struct {
		name    string
		there   map[string]int
		unknown map[string]bool
		want    verdict
	}{
		{"all there", map[string]int{"a": 1, "b": 1, "c": 1, "d": 1}, nil, verdict{Verdict: "kept"}},
		{"unknown there is no loss", map[string]int{"a": 1, "b": 1, "c": 1, "d": 1, "e": 1}, map[string]bool{"e": true}, verdict{Verdict: "kept", Extra: 1}},
		{"tail lost", map[string]int{"a": 1, "b": 1}, nil, verdict{Verdict: "lost", Lost: 2, LostSpan: 1, FirstLost: "c"}},
		{"hole", map[string]int{"a": 1, "c": 1, "d": 1}, nil, verdict{Verdict: "lost", Lost: 1, LostSpan: 2, FirstLost: "b", Holes: true}},
		{"everything lost", map[string]int{}, nil, verdict{Verdict: "lost", Lost: 4, LostSpan: 3, FirstLost: "a"}},
		{"twice", map[string]int{"a": 2, "b": 1, "c": 1, "d": 1}, nil, verdict{Verdict: "kept", Twice: 1}},
	} {
		var v verdict
		compare(&v, acked, c.unknown, c.there)
		v.Sample = nil
		if v.Verdict != c.want.Verdict || v.Lost != c.want.Lost || v.LostSpan != c.want.LostSpan || v.FirstLost != c.want.FirstLost ||
			v.Holes != c.want.Holes || v.Extra != c.want.Extra || v.Twice != c.want.Twice {
			t.Errorf("%s: got %+v, want %+v", c.name, v, c.want)
		}
	}
}

// An answer that comes after the ledger was closed must not count as acknowledged.
func TestLateAnswerStaysUnknown(t *testing.T) {
	l := &ledger{acked: map[string]time.Time{}, unknown: map[string]bool{}}
	l.begin("a")
	l.begin("b")
	l.end("a", nil)
	l.stop()
	l.end("b", nil)
	if s := l.state(); s.Acked != 1 || s.Unknown != 1 {
		t.Fatalf("got %+v", s)
	}
	if l.begin("c") {
		t.Fatal("a closed ledger let a write begin")
	}
}
