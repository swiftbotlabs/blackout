package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"sync"
	"time"
)

// A driver knows one database: how to write a record, and how to read all of them back. A record is a short name.
type driver interface {
	// setup makes what the records go into, such as a stream or a table.
	setup(ctx context.Context) error
	// write returns nil only when the database acknowledged the record.
	write(ctx context.Context, record string) error
	// read returns every record and how often it is there, asked for the way that promises the most.
	read(ctx context.Context) (map[string]int, error)
	// copyOf returns every record that one server holds, without asking the others; nil for a server that is not one of
	// those which the database keeps the records on.
	copyOf(ctx context.Context, server int) (map[string]int, error)
}

type loadConfig struct {
	Driver  string    `json:"driver"`
	Names   []string  `json:"names"`   // the servers' names
	Servers []string  `json:"servers"` // where each serves clients, in the same order
	Writers int       `json:"writers"`
	Every   int       `json:"every_ms"` // each writer starts a write this often
	Calls   httpCalls `json:"calls"`    // for the driver http
}

// A driver that can tell which server leads, and which one it writes through, lets a case ask for a follower.
type knowsLeader interface {
	leader(ctx context.Context) (leading, error)
}

type leading struct {
	Leads   string `json:"leads"`
	Through string `json:"through"`
}

// A driver that needs a secret, such as an API key the cluster makes once it runs, is given it before the first call.
type takesSecret interface{ secret(string) }

func newDriver(cfg loadConfig) driver {
	switch cfg.Driver {
	case "nats":
		return &natsDriver{names: cfg.Names, servers: cfg.Servers}
	case "http":
		return newHTTPDriver(cfg.Servers, cfg.Calls)
	case "kafka":
		return &kafkaDriver{names: cfg.Names, servers: cfg.Servers}
	case "virtax":
		return &virtaxDriver{names: cfg.Names, servers: cfg.Servers}
	}
	fail("no such driver: " + cfg.Driver)
	return nil
}

func seconds(s float64) time.Duration { return time.Duration(s * float64(time.Second)) }

func record(writer, n int) string { return fmt.Sprintf("w%02d-%06d", writer, n) }

// late is the writer that is none of the case's: it writes after the cut, to see that the cluster takes writes again.
const late = 99

// The ledger is what the client knows. It is in memory only: the client is forked with its memory in every future, so
// each future is judged by what the client knew at the instant of the cut.
type ledger struct {
	mu      sync.Mutex
	acked   map[string]time.Time
	unknown map[string]bool // started, and no answer or an error: may be there or not
	last    time.Time
	stopped bool
	why     string // the last refusal
}

func newLedger() *ledger { return &ledger{acked: map[string]time.Time{}, unknown: map[string]bool{}} }

func load(path string) {
	var cfg loadConfig
	raw, err := os.ReadFile(path)
	must(err)
	must(json.Unmarshal(raw, &cfg))
	d, l := newDriver(cfg), newLedger()
	serveControl("load", map[string]func(json.RawMessage) (any, error){
		"secret": with(func(is string) (any, error) {
			t, ok := d.(takesSecret)
			if !ok {
				return nil, fmt.Errorf("the driver %s takes no secret", cfg.Driver)
			}
			t.secret(is)
			return "ok", nil
		}),
		"leader": with(func(struct{}) (any, error) {
			k, ok := d.(knowsLeader)
			if !ok {
				return nil, fmt.Errorf("the driver %s cannot tell who leads", cfg.Driver)
			}
			ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			return k.leader(ctx)
		}),
		"state": with(func(struct{}) (any, error) { return l.state(), nil }),
		"stop":  with(func(struct{}) (any, error) { l.stop(); return l.state(), nil }),
		"go on": with(func(struct{}) (any, error) { l.goOn(); go whenForked(l.stop); return "ok", nil }),
		"check": with(func(within struct {
			Seconds, Settle float64
			Hurry           bool
		}) (any, error) {
			return l.check(d, cfg.Names, seconds(within.Seconds), seconds(within.Settle), within.Hurry), nil
		}),
	})
	go whenForked(l.stop) // each future is judged by what was confirmed before the cut
	for !try(5*time.Second, d.setup, l.refused) {
		time.Sleep(200 * time.Millisecond)
	}
	for w := range cfg.Writers {
		go func() {
			n := 1
			for range time.Tick(time.Duration(cfg.Every) * time.Millisecond) {
				r := record(w, n)
				if !l.begin(r) {
					continue // it may go on later
				}
				n++
				ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
				err := d.write(ctx, r)
				cancel()
				l.end(r, err)
			}
		}()
	}
	select {}
}

// try does one thing within a time, and passes on why it did not work.
func try(within time.Duration, do func(context.Context) error, refused func(error)) bool {
	ctx, cancel := context.WithTimeout(context.Background(), within)
	defer cancel()
	err := do(ctx)
	if err != nil {
		refused(err)
	}
	return err == nil
}

func (l *ledger) begin(r string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.stopped {
		return false
	}
	l.unknown[r] = true
	return true
}

func (l *ledger) end(r string, err error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if err != nil {
		l.why = err.Error()
		return
	}
	if l.stopped { // answered after the ledger was closed: stays unknown
		return
	}
	delete(l.unknown, r)
	l.last = time.Now()
	l.acked[r] = l.last
}

func (l *ledger) refused(err error) { l.mu.Lock(); l.why = err.Error(); l.mu.Unlock() }
func (l *ledger) stop()             { l.mu.Lock(); l.stopped = true; l.mu.Unlock() }
func (l *ledger) goOn()             { l.mu.Lock(); l.stopped = false; l.mu.Unlock() }

type ledgerState struct {
	Acked   int    `json:"acked"`
	Unknown int    `json:"unknown"`
	AgoMS   int64  `json:"last_ack_ms_ago"`
	Why     string `json:"last_refusal,omitempty"`
}

func (l *ledger) state() ledgerState {
	l.mu.Lock()
	defer l.mu.Unlock()
	ago := int64(-1)
	if !l.last.IsZero() {
		ago = time.Since(l.last).Milliseconds()
	}
	return ledgerState{len(l.acked), len(l.unknown), ago, l.why}
}

type verdict struct {
	Verdict  string         `json:"verdict"` // kept, lost, or no-answer
	Acked    int            `json:"acked"`
	Lost     int            `json:"lost"`
	LostSpan float64        `json:"lost_span_seconds"` // from the oldest lost acknowledgement to the newest acknowledgement
	Holes    bool           `json:"holes"`             // a lost record older than one that was kept
	Extra    int            `json:"unacknowledged_but_there"`
	Twice    int            `json:"twice"`
	Sample   []string       `json:"sample,omitempty"`
	Answered float64        `json:"answered_after_seconds"`
	Reads    int            `json:"reads"`
	Writes   bool           `json:"takes_writes"`
	Copies   map[string]own `json:"copies,omitempty"`
	Why      string         `json:"why,omitempty"`
}

// own says how the copy of one server compares with what the cluster as a whole answered.
type own struct {
	Lacks int    `json:"lacks"`
	Newer bool   `json:"newer,omitempty"` // and yet it has the last record that was written: it is not behind, it has a hole
	More  int    `json:"more"`
	Why   string `json:"why,omitempty"` // it could not be read
}

func (o own) same() bool { return o == own{} }

// check asks four things of the cluster, in this order: that it answers, that every acknowledged record is there, that
// it takes a new record, and that every server by itself comes to hold what the cluster does.
//
// A record is called lost only when it is missing from every answer of a settling time, and a server is called apart only
// when it is so for as long as the cluster had to answer: catching up is not a fault. What counts is what the cluster
// holds in the end, not what its first answer had, and a read that fails shows nothing at all. In a hurry the servers get
// no time to agree once a record is lost.
func (l *ledger) check(d driver, names []string, within, settle time.Duration, hurry bool) verdict {
	l.stop()
	l.mu.Lock()
	acked, unknown := l.acked, l.unknown
	l.mu.Unlock()
	v := verdict{Verdict: "no-answer", Acked: len(acked)}

	var there map[string]int
	lost := false // some were missing for a settling time, and no answer had them since
	// look reads until every acknowledged record is there or some are lost, and says whether it came that far.
	look := func(within time.Duration) bool {
		var first time.Time
		for start := time.Now(); ; {
			if try(10*time.Second, func(ctx context.Context) (err error) { there, err = d.read(ctx); return }, func(err error) { v.Why = err.Error() }) {
				if first.IsZero() {
					first = time.Now()
				}
				if v.Reads++; v.Reads == 1 {
					v.Answered = first.Sub(start).Seconds()
				}
				compare(&v, acked, unknown, there)
				lost = v.Lost > 0 && (lost || time.Since(first) > settle)
				if lost || v.Lost == 0 {
					v.Why = ""
					return true
				}
			} else if waited := time.Since(start); first.IsZero() && waited > within || waited > within+settle {
				v.Verdict = "no-answer"
				return false
			}
			time.Sleep(500 * time.Millisecond)
		}
	}
	if !look(within) {
		return v
	}

	var added, refused string
	for start, n := time.Now(), 1; !v.Writes && time.Since(start) < within; n++ {
		added = record(late, n)
		v.Writes = try(5*time.Second, func(ctx context.Context) error { return d.write(ctx, added) }, func(err error) { refused = err.Error() })
		if !v.Writes {
			time.Sleep(250 * time.Millisecond)
		}
	}

	v.Copies = map[string]own{}
	settled := map[string]bool{} // servers that need no other look
	for start, wrote := time.Now(), v.Writes; ; time.Sleep(500 * time.Millisecond) {
		// The cluster's answer is read again each time: what was in doubt at the cut may be settled only now.
		answered := look(settle)
		if wrote && answered {
			v.Writes = there[added] > 0
			refused = "it acknowledged the new record " + added + " and does not have it"
		}
		all := answered && v.Writes == wrote
		for i, name := range names {
			if settled[name] || !answered { // without an answer there is nothing to compare a server with
				continue
			}
			var mine map[string]int
			var o own
			if try(10*time.Second, func(ctx context.Context) (err error) { mine, err = d.copyOf(ctx, i); return },
				func(err error) { o.Why = err.Error() }) {
				if mine == nil {
					delete(v.Copies, name)
					settled[name] = true
					continue
				}
				o = apart(mine, there)
				o.Newer = o.Lacks > 0 && mine[added] > 0
			}
			v.Copies[name] = o
			settled[name] = o.same() && v.Writes == wrote
			all = all && o.same()
		}
		if all || hurry && lost || time.Since(start) > within {
			if answered && !v.Writes {
				v.Why = refused
			}
			return v
		}
	}
}

func apart(mine, there map[string]int) (o own) {
	for r := range there {
		if mine[r] == 0 {
			o.Lacks++
		}
	}
	for r := range mine {
		if there[r] == 0 {
			o.More++
		}
	}
	return o
}

func compare(v *verdict, acked map[string]time.Time, unknown map[string]bool, there map[string]int) {
	var lost []string
	var oldestLost, newest, newestKept time.Time
	for r, at := range acked {
		if at.After(newest) {
			newest = at
		}
		if there[r] == 0 {
			lost = append(lost, r)
			if oldestLost.IsZero() || at.Before(oldestLost) {
				oldestLost = at
			}
		} else if at.After(newestKept) {
			newestKept = at
		}
	}
	v.Lost, v.Extra, v.Twice, v.Verdict, v.Holes, v.LostSpan, v.Sample = len(lost), 0, 0, "kept", false, 0, nil
	for r, times := range there {
		if unknown[r] {
			v.Extra++
		}
		if times > 1 {
			v.Twice++
		}
	}
	if len(lost) > 0 {
		sort.Strings(lost)
		v.Verdict, v.LostSpan = "lost", newest.Sub(oldestLost).Seconds()
		v.Holes = newestKept.After(oldestLost)
		v.Sample = lost[:min(3, len(lost))]
	}
}
