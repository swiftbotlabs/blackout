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

// A driver writes one numbered record to the database and reads all of them back.
type driver interface {
	setup(ctx context.Context) error
	// write returns nil only when the database acknowledged the record.
	write(ctx context.Context, writer, n int) error
	// readAll returns every record the cluster says it holds, in the database's strongest read.
	readAll(ctx context.Context) (map[string]int, error)
	where() string
}

type loadConfig struct {
	Driver  string   `json:"driver"`
	Servers []string `json:"servers"`
	Writers int      `json:"writers"`
	Every   int      `json:"every_ms"` // each writer starts a write this often
}

func key(writer, n int) string { return fmt.Sprintf("w%d-%07d", writer, n) }

// The ledger is what the client knows. It is in memory only: the client is forked with its memory in every universe,
// so each universe is judged by what the client knew at the instant of the cut.
type ledger struct {
	mu      sync.Mutex
	acked   map[string]time.Time
	unknown map[string]bool // started, and no answer or an error: may be there or not
	last    time.Time
	stopped bool
	why     string // the last refusal
}

func load(path string) {
	var cfg loadConfig
	raw, err := os.ReadFile(path)
	must(err)
	must(json.Unmarshal(raw, &cfg))
	var d driver
	switch cfg.Driver {
	case "nats":
		d = &natsDriver{servers: cfg.Servers}
	case "etcd":
		d = &etcdDriver{servers: cfg.Servers}
	default:
		fail("no such driver: " + cfg.Driver)
	}
	l := &ledger{acked: map[string]time.Time{}, unknown: map[string]bool{}}
	serveControl("load", map[string]func(json.RawMessage) (any, error){
		"state": func(json.RawMessage) (any, error) { return l.state(), nil },
		"stop":  func(json.RawMessage) (any, error) { l.stop(); return l.state(), nil },
		"check": func(arg json.RawMessage) (any, error) {
			var within struct{ Seconds, Settle int }
			if err := json.Unmarshal(arg, &within); err != nil {
				return nil, err
			}
			return l.check(d, time.Duration(within.Seconds)*time.Second, time.Duration(within.Settle)*time.Second), nil
		},
	})
	for {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		err := d.setup(ctx)
		cancel()
		if err == nil {
			break
		}
		l.refused(err)
		time.Sleep(200 * time.Millisecond)
	}
	for w := range cfg.Writers {
		go func() {
			tick := time.NewTicker(time.Duration(cfg.Every) * time.Millisecond)
			for n := 1; ; n++ {
				<-tick.C
				if !l.begin(key(w, n)) {
					return
				}
				ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
				err := d.write(ctx, w, n)
				cancel()
				l.end(key(w, n), err)
			}
		}()
	}
	select {}
}

func (l *ledger) begin(k string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.stopped {
		return false
	}
	l.unknown[k] = true
	return true
}

func (l *ledger) end(k string, err error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if err != nil {
		l.why = err.Error()
		return
	}
	if l.stopped { // answered after the ledger was closed: stays unknown
		return
	}
	delete(l.unknown, k)
	l.last = time.Now()
	l.acked[k] = l.last
}

func (l *ledger) refused(err error) { l.mu.Lock(); l.why = err.Error(); l.mu.Unlock() }
func (l *ledger) stop()             { l.mu.Lock(); l.stopped = true; l.mu.Unlock() }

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
	Verdict   string   `json:"verdict"` // kept, lost, or no-answer
	Acked     int      `json:"acked"`
	Lost      int      `json:"lost"`
	LostSpan  float64  `json:"lost_span_seconds"` // from the oldest lost acknowledgement to the newest acknowledgement
	Holes     bool     `json:"holes"`             // a lost record older than one that was kept
	Extra     int      `json:"unacknowledged_but_there"`
	Twice     int      `json:"twice"`
	FirstLost string   `json:"first_lost,omitempty"`
	Seconds   float64  `json:"answered_after_seconds"`
	Reads     int      `json:"reads"`
	Where     string   `json:"where,omitempty"`
	Why       string   `json:"why,omitempty"`
	Sample    []string `json:"sample,omitempty"`
}

// check waits until the cluster answers a full read, then compares it with the ledger. A record is only called lost
// when it is missing from every read of a settling time: a server that is still catching up is not a loss.
func (l *ledger) check(d driver, within, settle time.Duration) verdict {
	l.stop()
	start := time.Now()
	v := verdict{Verdict: "no-answer"}
	l.mu.Lock()
	acked, unknown := l.acked, l.unknown
	l.mu.Unlock()
	v.Acked = len(acked)
	var firstAnswer time.Time
	for time.Since(start) < within {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		there, err := d.readAll(ctx)
		cancel()
		if err != nil {
			v.Why = err.Error()
			time.Sleep(250 * time.Millisecond)
			continue
		}
		v.Reads++
		if firstAnswer.IsZero() {
			firstAnswer = time.Now()
			v.Seconds = firstAnswer.Sub(start).Seconds()
		}
		compare(&v, acked, unknown, there)
		v.Where, v.Why = d.where(), ""
		if v.Lost == 0 || time.Since(firstAnswer) > settle {
			break
		}
		time.Sleep(500 * time.Millisecond)
	}
	return v
}

func compare(v *verdict, acked map[string]time.Time, unknown map[string]bool, there map[string]int) {
	var lost []string
	var oldestLost, newest, newestKept time.Time
	for k, at := range acked {
		if at.After(newest) {
			newest = at
		}
		if there[k] == 0 {
			lost = append(lost, k)
			if oldestLost.IsZero() || at.Before(oldestLost) {
				oldestLost, v.FirstLost = at, k
			}
		} else if at.After(newestKept) {
			newestKept = at
		}
	}
	v.Lost, v.Extra, v.Twice, v.Verdict, v.Holes, v.LostSpan = len(lost), 0, 0, "kept", false, 0
	for k, times := range there {
		if unknown[k] {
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
