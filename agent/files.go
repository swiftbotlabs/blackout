package main

import (
	"bytes"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"

	"golang.org/x/sys/unix"
)

// What a server had written, and its disk did not have when the power went, is found by reading its files twice: in a
// fork of the server, where the kernel still holds in memory what was written, and on a copy of its disk. Both are from
// the same instant. Each side says what is in its files, and blackout compares.

const (
	piece     = 4096    // of a file; the kernel keeps and writes files in pieces of this size
	mostRead  = 1 << 30 // of all files together
	mostFiles = 20000
)

type file struct {
	Size int64  `json:"size"`
	Sums []byte `json:"sums"` // eight bytes for each piece, all zero for one that holds nothing but zeros
}

type changed struct {
	Since int64           `json:"since"` // nanoseconds
	Files map[string]file `json:"files"` // by their path under the root
	Over  []string        `json:"over"`  // files that were too much to read
}

// changedSince reads the files of one file system that changed since then. It goes by the time in the inode, which no
// program can set to an earlier one.
func changedSince(root string, since int64) (changed, error) {
	c, read := changed{Since: since, Files: map[string]file{}, Over: []string{}}, int64(0) // not nil, which JSON has another word for
	var top unix.Stat_t
	if err := unix.Stat(root, &top); err != nil {
		return c, err
	}
	return c, filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		var is unix.Stat_t
		if err == nil {
			err = unix.Lstat(path, &is)
		}
		switch {
		case errors.Is(err, fs.ErrNotExist): // it went away meanwhile
			return nil
		case err != nil:
			return err
		case is.Dev != top.Dev: // another file system, such as /proc
			if d.IsDir() {
				return fs.SkipDir
			}
			return nil
		case is.Mode&unix.S_IFMT != unix.S_IFREG || is.Ctim.Nano() < since:
			return nil
		case len(c.Files)+len(c.Over) == mostFiles:
			return fmt.Errorf("more than %d files changed", mostFiles)
		}
		name, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		if read+is.Size > mostRead {
			c.Over = append(c.Over, "/"+name)
			return nil
		}
		f, err := readFile(path)
		if err != nil {
			return err
		}
		read += f.Size
		c.Files["/"+name] = f
		return nil
	})
}

// flush hands to the disk what the kernel holds of these files, as far as they are there; or of all files when none are
// named.
func flush(these []string) error {
	if these == nil {
		unix.Sync()
		return nil
	}
	for _, name := range these {
		for _, path := range []string{name, filepath.Dir(name)} { // its folder knows that it is there, or that it was removed
			// The names come from one server. On another there can be a pipe, which would wait here for somebody to write.
			f, err := os.OpenFile(path, os.O_RDONLY|unix.O_NONBLOCK, 0)
			if errors.Is(err, fs.ErrNotExist) || errors.Is(err, unix.ENXIO) { // ENXIO: a socket
				continue
			} else if err != nil {
				return err
			}
			if err := errors.Join(f.Sync(), f.Close()); err != nil && !errors.Is(err, unix.EINVAL) { // EINVAL: a pipe has no disk
				return err
			}
		}
	}
	return nil
}

func readFile(path string) (file, error) {
	in, err := os.Open(path)
	if err != nil {
		return file{}, err
	}
	defer in.Close()
	f, buf := file{Sums: []byte{}}, make([]byte, piece)
	for {
		n, err := io.ReadFull(in, buf)
		if n > 0 {
			f.Size += int64(n)
			clear(buf[n:]) // so that zeros at the end of a file make no difference
			f.Sums = append(f.Sums, sumOf(buf)...)
		}
		if err == io.EOF || err == io.ErrUnexpectedEOF {
			return f, nil
		} else if err != nil {
			return f, err
		}
	}
}

var zeros [piece]byte

func sumOf(b []byte) []byte {
	if bytes.Equal(b, zeros[:]) {
		return zeros[:8]
	}
	sum := sha256.Sum256(b)
	return sum[:8]
}
