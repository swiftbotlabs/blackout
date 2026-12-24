package main

import (
	"context"
	"errors"
	"maps"
	"testing"
	"time"
)

type reply = func() (map[string]int, error)

// played is a database whose answers are given one by one; the last one is repeated.
type played struct {
	reads  []reply
	copies [2][]reply
	drops  bool // it acknowledges a write and does not keep it
	added  []string
}

func (p *played) setup(context.Context) error { return nil }

func (p *played) write(_ context.Context, r string) error {
	if !p.drops {
		p.added = append(p.added, r)
	}
	return nil
}

func (p *played) next(of *[]reply) (map[string]int, error) {
	there, err := (*of)[0]()
	if len(*of) > 1 {
		*of = (*of)[1:]
	}
	there = maps.Clone(there)
	if len(there) > 0 {
		for _, r := range p.added {
			there[r]++
		}
	}
	return there, err
}

func (p *played) read(context.Context) (map[string]int, error) { return p.next(&p.reads) }
func (p *played) copyOf(_ context.Context, i int) (map[string]int, error) {
	return p.next(&p.copies[i])
}

// Verdicts that would be wrong if check trusted one answer, or compared with an answer that never came.
func TestCheckIsNotFooled(t *testing.T) {
	says := func(records ...string) reply {
		m := map[string]int{}
		for _, r := range records {
			m[r] = 1
		}
		return func() (map[string]int, error) { return m, nil }
	}
	ab, a, none := says("a", "b"), says("a"), says()
	silent := func() (map[string]int, error) { return map[string]int{}, errors.New("no leader") } // as the http driver does
	start := time.Now()
	late := func() (map[string]int, error) { // answers after 1.5 of 2 seconds, and has all of it one second later
		switch at := time.Since(start); {
		case at < 1500*time.Millisecond:
			return silent()
		case at < 2500*time.Millisecond:
			return a()
		}
		return ab()
	}
	both := func(one ...reply) [2][]reply { return [2][]reply{one, one} }
	for _, c := range []struct {
		name   string
		db     played
		want   string
		writes bool
		n2     own
	}{
		{"all is well", played{reads: []reply{ab}, copies: both(ab)}, "kept", true, own{}},
		{"a record is gone", played{reads: []reply{a}, copies: both(a)}, "lost", true, own{}},
		{"a record goes after the first answer", played{reads: []reply{ab, a}, copies: both(a)}, "lost", true, own{}},
		{"a server that is behind answers once for the cluster", played{reads: []reply{ab, ab, a, ab}, copies: [2][]reply{{ab}, {a, a, ab}}}, "kept", true, own{}},
		{"an empty server while the cluster is silent", played{reads: []reply{ab, silent, ab}, copies: [2][]reply{{ab}, {none}}}, "kept", true, own{Lacks: 3}},
		{"the first answer comes late", played{reads: []reply{late}, copies: both(ab)}, "kept", true, own{}},
		{"one answer without a record, then silence", played{reads: []reply{a, silent}, copies: both(ab)}, "no-answer", false, own{}},
		{"silence after a good answer", played{reads: []reply{ab, silent}, copies: both(ab)}, "no-answer", true, own{}},
		{"a new write is acknowledged and dropped", played{reads: []reply{ab}, copies: both(ab), drops: true}, "kept", false, own{}},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			l := newLedger()
			for _, r := range []string{"a", "b"} {
				l.begin(r)
				l.end(r, nil)
			}
			if v := l.check(&c.db, []string{"n1", "n2"}, 2*time.Second, 1500*time.Millisecond, false); v.Verdict != c.want || v.Writes != c.writes || v.Copies["n2"] != c.n2 {
				t.Errorf("got %+v", v)
			}
		})
	}
}

func TestInAHurryOnlyALossEndsTheWait(t *testing.T) {
	both := func() map[string]int { return map[string]int{"a": 1, "b": 1} }
	for _, c := range []struct {
		name string
		db   fake
		long bool
		n2   own
	}{
		{"one server holds what the cluster lost", fake{copies: []map[string]int{{"a": 1}, both()}, leaves: -1}, false, own{More: 1}},
		{"nothing lost, but one server gets nothing new", fake{copies: []map[string]int{both(), both()}, leaves: 1}, true, own{Lacks: 1}},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			l := newLedger()
			for r := range both() {
				l.begin(r)
				l.end(r, nil)
			}
			start := time.Now()
			v := l.check(&c.db, []string{"n1", "n2"}, 5*time.Second, 200*time.Millisecond, true)
			if long := time.Since(start) > 5*time.Second; long != c.long || v.Copies["n2"] != c.n2 {
				t.Errorf("after %s got %+v", time.Since(start), v)
			}
		})
	}
}
