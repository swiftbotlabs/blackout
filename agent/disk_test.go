package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestOnlyADiskThatDoesNothingWaits(t *testing.T) {
	d := &disk{}
	waited := func(want bool, what string) {
		t.Helper()
		if got := d.waited(); (got >= 30) != want {
			t.Errorf("%s: %d ms", what, got)
		}
	}
	step := func(done string, waits bool) { d.look(done, waits); time.Sleep(10 * time.Millisecond) }
	for _, done := range []string{"1", "2", "3", "4", "5"} {
		step(done, true)
	}
	waited(false, "writes that are done one after another")
	for range 5 {
		step("5", false)
	}
	waited(false, "nothing to write")
	for range 5 {
		step("5", true)
	}
	waited(true, "a write that is on its way and not done")
	step("6", false)
	waited(true, "the longest wait stays, also when it is over")
	d.anew()
	d.look("6", true)
	waited(false, "a fork begins anew")
}

func TestWritesNothingUnasked(t *testing.T) {
	at := t.TempDir()
	if err := writeNothingUnasked(at); err != nil {
		t.Fatal(err)
	}
	for name, want := range map[string]string{"dirty_writeback_centisecs": "0", "dirty_background_ratio": "80", "dirty_ratio": "90"} {
		if got, err := os.ReadFile(filepath.Join(at, name)); err != nil || string(got) != want {
			t.Errorf("%s is %q, %v", name, got, err)
		}
	}
	if writeNothingUnasked(filepath.Join(at, "nowhere")) == nil {
		t.Error("a kernel that cannot be told went unnoticed")
	}
}
