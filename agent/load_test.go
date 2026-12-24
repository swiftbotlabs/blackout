package main

import (
	"context"
	"errors"
	"maps"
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
		{"tail lost", map[string]int{"a": 1, "b": 1}, nil, verdict{Verdict: "lost", Lost: 2, LostSpan: 1}},
		{"hole", map[string]int{"a": 1, "c": 1, "d": 1}, nil, verdict{Verdict: "lost", Lost: 1, LostSpan: 2, Holes: true}},
		{"everything lost", map[string]int{}, nil, verdict{Verdict: "lost", Lost: 4, LostSpan: 3}},
		{"twice", map[string]int{"a": 2, "b": 1, "c": 1, "d": 1}, nil, verdict{Verdict: "kept", Twice: 1}},
	} {
		var v verdict
		compare(&v, acked, c.unknown, c.there)
		if v.Verdict != c.want.Verdict || v.Lost != c.want.Lost || v.LostSpan != c.want.LostSpan ||
			v.Holes != c.want.Holes || v.Extra != c.want.Extra || v.Twice != c.want.Twice {
			t.Errorf("%s: got %+v, want %+v", c.name, v, c.want)
		}
	}
}

// An answer that comes after the ledger was closed must not count as acknowledged.
func TestLateAnswerStaysUnknown(t *testing.T) {
	l := newLedger()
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

// A database of two servers in memory, with the faults that check has to notice.
type fake struct {
	copies    []map[string]int
	silent    int  // reads that fail before the first answer
	readOnly  bool // takes no writes
	leaves    int  // a server that new records do not reach, or -1
	lateReads int  // reads that lack the record "b" before it is there
}

func (f *fake) setup(context.Context) error { return nil }

func (f *fake) write(_ context.Context, r string) error {
	if f.readOnly {
		return errors.New("read only")
	}
	for i, c := range f.copies {
		if i != f.leaves {
			c[r]++
		}
	}
	return nil
}

func (f *fake) read(context.Context) (map[string]int, error) {
	if f.silent > 0 {
		f.silent--
		return nil, errors.New("no leader")
	}
	there := maps.Clone(f.copies[0])
	if f.lateReads > 0 {
		f.lateReads--
		delete(there, "b")
	}
	return there, nil
}

func (f *fake) copyOf(_ context.Context, i int) (map[string]int, error) {
	if i == len(f.copies) { // a server that has none of the records
		return nil, nil
	}
	return maps.Clone(f.copies[i]), nil
}

func TestCheck(t *testing.T) {
	both := func() map[string]int { return map[string]int{"a": 1, "b": 1} }
	one := func() map[string]int { return map[string]int{"a": 1} }
	same, never := own{}, -1
	for _, c := range []struct {
		name   string
		db     fake
		want   string
		lost   int
		writes bool
		n2     own
	}{
		{"well", fake{copies: []map[string]int{both(), both()}, leaves: never}, "kept", 0, true, same},
		{"slow to answer", fake{copies: []map[string]int{both(), both()}, leaves: never, silent: 2}, "kept", 0, true, same},
		{"slow to have it all", fake{copies: []map[string]int{both(), both()}, leaves: never, lateReads: 1}, "kept", 0, true, same},
		{"lost", fake{copies: []map[string]int{one(), one()}, leaves: never}, "lost", 1, true, same},
		{"lost, and yet on a server", fake{copies: []map[string]int{one(), both()}, leaves: never}, "lost", 1, true, own{More: 1}},
		{"takes no writes", fake{copies: []map[string]int{both(), both()}, leaves: never, readOnly: true}, "kept", 0, false, same},
		{"looks well, but one server gets nothing new", fake{copies: []map[string]int{both(), both()}, leaves: 1}, "kept", 0, true, own{Lacks: 1}},
		{"looks well, but one server lacks something old", fake{copies: []map[string]int{both(), one()}, leaves: never}, "kept", 0, true, own{Lacks: 1, Newer: true}},
		{"never answers", fake{copies: []map[string]int{both(), both()}, leaves: never, silent: 1 << 30}, "no-answer", 0, false, same},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			l := newLedger()
			for _, r := range []string{"a", "b"} {
				l.begin(r)
				l.end(r, nil)
			}
			v := l.check(&c.db, []string{"n1", "n2", "n3"}, 2*time.Second, 600*time.Millisecond, false)
			if v.Verdict != c.want || v.Lost != c.lost || v.Writes != c.writes || v.Copies["n2"] != c.n2 {
				t.Errorf("got %+v", v)
			}
			if own, there := v.Copies["n3"]; there {
				t.Errorf("a server without records has a copy: %+v", own)
			}
		})
	}
}
