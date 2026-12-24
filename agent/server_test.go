package main

import (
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
