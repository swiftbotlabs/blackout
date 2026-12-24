package main

import (
	"io"
	"os"
	"os/exec"
	"os/signal"
	"sync"
	"syscall"
	"time"
)

// server keeps the database running, as systemd or Kubernetes would: when it ends, it is started again a second later.
// How often it ended, and its last words, are what a person needs when a server does not come back after a cut.
type server struct {
	command []string

	mu     sync.Mutex
	ended  int
	how    string
	words  []byte // the end of what the run that is on, or the one before it, wrote
	before []byte
}

const lastWords = 1500

type serverState struct {
	Ended int    `json:"ended"`         // how often it ended by itself
	How   string `json:"how,omitempty"` // how it ended the last time
	Words string `json:"last_words,omitempty"`
}

func (s *server) keep() {
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	for {
		cmd := exec.Command(s.command[0], s.command[1:]...)
		out := io.MultiWriter(os.Stdout, s)
		cmd.Stdout, cmd.Stderr = out, out
		ended := make(chan error, 1)
		err := cmd.Start()
		if err != nil {
			ended <- err
		} else {
			go func() { ended <- cmd.Wait() }()
		}
		select {
		case sig := <-stop:
			if err == nil {
				cmd.Process.Signal(sig)
				<-ended
			}
			return
		case err := <-ended:
			s.over(err)
		}
		time.Sleep(time.Second)
	}
}

func (s *server) over(err error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.ended++
	s.how = "exit status 0"
	if err != nil {
		s.how = err.Error()
	}
	s.before, s.words = s.words, nil
}

func (s *server) Write(b []byte) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.words = append(s.words, b...)
	if n := len(s.words) - lastWords; n > 0 {
		s.words = append([]byte(nil), s.words[n:]...)
	}
	return len(b), nil
}

func (s *server) state() serverState {
	s.mu.Lock()
	defer s.mu.Unlock()
	return serverState{s.ended, s.how, string(s.before)}
}
