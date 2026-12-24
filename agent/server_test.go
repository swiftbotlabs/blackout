package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestServerIsStartedAgainAndItsLastWordsKept(t *testing.T) {
	s := &server{command: []string{"/bin/sh", "-c", "echo the log is broken; exit 3"}}
	go s.keep()
	for end := time.Now().Add(5 * time.Second); s.state().Ended < 2; time.Sleep(20 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatalf("not started again: %+v", s.state())
		}
	}
	if got := s.state(); got.How != "exit status 3" || !strings.Contains(got.Before, "the log is broken") {
		t.Fatalf("got %+v", got)
	}
}

func TestOnlyTheEndOfWhatAServerSaysIsKept(t *testing.T) {
	s := &server{}
	for range 1000 {
		s.Write([]byte("some words "))
	}
	s.Write([]byte("the end"))
	s.over(nil)
	if got := s.state(); len(got.Before) != lastWords || !strings.HasSuffix(got.Before, "the end") {
		t.Fatalf("kept %d bytes, ending %q", len(got.Before), got.Before[len(got.Before)-10:])
	}
}

func TestTheUserAnImageNames(t *testing.T) {
	for user, want := range map[string]string{"": "root as is", "root": "0:0", "1500:1501": "1500:1501", "1500": "1500:0", "root:7": "0:7", "nobody-here": "an error"} {
		c, err := credential(user)
		got := "root as is"
		if err != nil {
			got = "an error"
		} else if c != nil {
			got = fmt.Sprint(c.Uid, ":", c.Gid)
		}
		if got != want {
			t.Errorf("%q: got %s, want %s", user, got, want)
		}
	}
}

// Only root can make a pen, so this runs where the tests do as root.
func TestAPenHoldsAllThatAServerStarted(t *testing.T) {
	pen, err := newPen()
	if err != nil {
		t.Skip("no control group: ", err)
	}
	said := filepath.Join(t.TempDir(), "said")
	go (&server{command: []string{"/bin/sh", "-c", "(while echo x >> " + said + "; do sleep 0.01; done) & wait"}, pen: pen}).keep()
	grows := func() bool {
		before, _ := os.ReadFile(said)
		time.Sleep(200 * time.Millisecond)
		after, _ := os.ReadFile(said)
		return len(after) > len(before)
	}
	for _, still := range []bool{false, true, true, false} {
		if err := pen.hold(still); err != nil {
			t.Fatal(err)
		}
		time.Sleep(100 * time.Millisecond)
		before, err := pen.spent()
		if grows() == still {
			t.Errorf("held still is %v, and a process that the server started does not do so", still)
		}
		if after, _ := pen.spent(); err != nil || (after > before) == still {
			t.Errorf("held still is %v, and the processor time went from %v to %v: %v", still, before, after, err)
		}
	}
}
