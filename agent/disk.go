package main

import (
	"fmt"
	"os"
	"strings"
	"sync"
	"time"

	"golang.org/x/sys/unix"
)

// disk watches the disk under the database, and does not touch it. Virtax fails no write that it has no room for: the
// write waits, and the database with it. What a database does on such a disk says nothing about the database, so the
// longest wait is part of every result.
type disk struct {
	mu      sync.Mutex
	done    string        // how many writes were done at the last look
	since   time.Time     // since when writes have been on their way and none was done
	longest time.Duration // the longest time that lasted
}

func (d *disk) watch() {
	var root unix.Stat_t
	must(unix.Stat("/", &root))
	at := fmt.Sprintf("/sys/dev/block/%d:%d/", unix.Major(root.Dev), unix.Minor(root.Dev))
	for range time.Tick(100 * time.Millisecond) {
		stat, _ := os.ReadFile(at + "stat")
		way, _ := os.ReadFile(at + "inflight") // reads, then writes
		if s, w := strings.Fields(string(stat)), strings.Fields(string(way)); len(s) > 4 && len(w) == 2 {
			d.look(s[4], w[1] != "0")
		}
	}
}

func (d *disk) look(done string, waits bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if !waits || done != d.done {
		d.done, d.since = done, time.Now()
	}
	d.longest = max(d.longest, time.Since(d.since))
}

// anew forgets what was before: the machine woke up as a fork, and how long it slept is no wait.
func (d *disk) anew() { d.mu.Lock(); d.longest, d.since = 0, time.Now(); d.mu.Unlock() }

func (d *disk) waited() int64 { d.mu.Lock(); defer d.mu.Unlock(); return d.longest.Milliseconds() }
