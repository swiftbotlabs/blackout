package main

import (
	"bytes"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

func TestOnlyFilesThatChangedAreRead(t *testing.T) {
	root := t.TempDir()
	write := func(name string, held []byte) {
		must(os.MkdirAll(filepath.Dir(filepath.Join(root, name)), 0o755))
		must(os.WriteFile(filepath.Join(root, name), held, 0o644))
	}
	write("old", []byte("from the image"))
	write("touched", []byte("from the image"))
	time.Sleep(20 * time.Millisecond) // the kernel's clock for files goes in steps
	since := time.Now().UnixNano()
	time.Sleep(20 * time.Millisecond)
	long := bytes.Repeat([]byte("x"), piece+1)
	write("data/log", long)
	write("data/empty", nil)
	write("data/room", make([]byte, 3*piece))
	must(os.WriteFile(filepath.Join(root, "touched"), []byte("since"), 0o644))
	must(os.Chtimes(filepath.Join(root, "touched"), time.Unix(0, 0), time.Unix(0, 0))) // as an archive does
	must(os.Symlink("log", filepath.Join(root, "data/link")))

	c, err := changedSince(root, since)
	if err != nil || c.Since != since || len(c.Files) != 4 {
		t.Fatal(c, err)
	}
	if over, err := json.Marshal(c.Over); err != nil || string(over) != "[]" {
		t.Error("nothing was too large:", string(over), err)
	}
	one := append(append([]byte{}, sumOf(long[:piece])...), sumOf(append([]byte("x"), make([]byte, piece-1)...))...)
	if f := c.Files["/data/log"]; f.Size != piece+1 || !bytes.Equal(f.Sums, one) {
		t.Error("the log:", f)
	}
	if f := c.Files["/data/room"]; f.Size != 3*piece || !bytes.Equal(f.Sums, make([]byte, 24)) {
		t.Error("a file of zeros:", f)
	}
	if f, err := json.Marshal(c.Files["/data/empty"]); err != nil || string(f) != `{"size":0,"sums":""}` {
		t.Error("an empty file:", string(f), err)
	}
	if f := c.Files["/touched"]; f.Size != 5 {
		t.Error("a file whose time was set back:", f)
	}
}

func TestAFileThatIsTooLargeIsNamed(t *testing.T) {
	root := t.TempDir()
	must(os.WriteFile(filepath.Join(root, "large"), nil, 0o644))
	must(os.Truncate(filepath.Join(root, "large"), mostRead+1)) // it takes no room
	must(os.WriteFile(filepath.Join(root, "small"), []byte("abc"), 0o644))
	c, err := changedSince(root, 0)
	if err != nil || len(c.Files) != 1 || c.Files["/small"].Size != 3 || len(c.Over) != 1 || c.Over[0] != "/large" {
		t.Error(c, err)
	}
}

func TestZerosAtTheEndOfAFileMakeNoDifference(t *testing.T) {
	at := filepath.Join(t.TempDir(), "log")
	must(os.WriteFile(at, []byte("abc"), 0o644))
	short, err := readFile(at)
	must(err)
	must(os.Truncate(at, 100))
	long, err := readFile(at)
	must(err)
	if short.Size != 3 || long.Size != 100 || !bytes.Equal(short.Sums, long.Sums) {
		t.Error(short, long)
	}
}

func TestAFlushGoesOverFilesThatAreGone(t *testing.T) {
	root := t.TempDir()
	at := filepath.Join(root, "log")
	must(os.WriteFile(at, []byte("abc"), 0o644))
	if err := flush([]string{at, filepath.Join(root, "removed"), filepath.Join(root, "no/such/folder")}); err != nil {
		t.Error(err)
	}
	if err := flush([]string{filepath.Join(at, "x")}); err == nil {
		t.Error("a file is no folder")
	}
}

func TestAFlushDoesNotWaitForAPipe(t *testing.T) {
	root := t.TempDir()
	pipe, socket := filepath.Join(root, "pipe"), filepath.Join(root, "socket")
	must(unix.Mkfifo(pipe, 0o600))
	listens, err := net.Listen("unix", socket)
	must(err)
	defer listens.Close()
	done := make(chan error, 1)
	go func() { done <- flush([]string{pipe, socket}) }()
	select {
	case err := <-done:
		if err != nil {
			t.Error(err)
		}
	case <-time.After(5 * time.Second):
		t.Error("it waits for somebody to write into the pipe")
	}
}
