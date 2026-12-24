// blackout-agent is the one program blackout puts in every machine. It has three jobs:
//
//	run   bring up the overlay (overlay.go), then run the database as a child
//	load  write numbered records, remember which were acknowledged, read them back (load.go)
//	ctl   ask a running agent something, over a socket inside the machine
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"
)

// nodeConfig comes in the variable BLACKOUT_NODE, not in a file, so that a server whose power was cut gets it again.
type nodeConfig struct {
	Inner string            `json:"inner"` // this machine's address on the overlay
	Files map[string]string `json:"files"` // configuration files, by path
}

func main() {
	if len(os.Args) < 2 {
		fail("usage: blackout-agent run -- COMMAND... | load CONFIG | ctl REQUEST")
	}
	switch os.Args[1] {
	case "run":
		run(os.Args[3:])
	case "ctl":
		ctl(os.Args[2])
	case "load":
		load(os.Args[2])
	default:
		fail("unknown command " + os.Args[1])
	}
}

func run(command []string) {
	var cfg nodeConfig
	must(json.Unmarshal([]byte(os.Getenv("BLACKOUT_NODE")), &cfg))
	for path, text := range cfg.Files {
		must(os.MkdirAll(filepath.Dir(path), 0o755))
		must(os.WriteFile(path, []byte(text), 0o644))
	}
	// Nobody is reachable until the controller says who is where.
	ov, err := newOverlay(cfg.Inner)
	must(err)
	serveControl("overlay", map[string]func(json.RawMessage) (any, error){
		"peers": func(arg json.RawMessage) (any, error) {
			var p map[string]string
			if err := json.Unmarshal(arg, &p); err != nil {
				return nil, err
			}
			ov.setPeers(p)
			return "ok", nil
		},
		"block": func(arg json.RawMessage) (any, error) {
			var p []string
			if err := json.Unmarshal(arg, &p); err != nil {
				return nil, err
			}
			ov.block(p)
			return "ok", nil
		},
		"seen": func(json.RawMessage) (any, error) { return ov.seen(), nil },
		"sent": func(arg json.RawMessage) (any, error) {
			var q map[string]uint64
			if err := json.Unmarshal(arg, &q); err != nil {
				return nil, err
			}
			return ov.sent(q), nil
		},
	})
	cmd := exec.Command(command[0], command[1:]...)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	must(cmd.Start())
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	go func() { cmd.Process.Signal(<-stop) }()
	if err := cmd.Wait(); err != nil {
		fail(err.Error())
	}
}

type request struct {
	To  string          `json:"to"`
	Do  string          `json:"do"`
	Arg json.RawMessage `json:"arg,omitempty"`
}

type answer struct {
	OK    any    `json:"ok,omitempty"`
	Error string `json:"error,omitempty"`
}

// serveControl listens on an abstract socket: it lives in memory, so a fork still has it and a power cut leaves no file.
func serveControl(name string, ops map[string]func(json.RawMessage) (any, error)) {
	l, err := net.Listen("unix", "@blackout-"+name)
	must(err)
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			go func() {
				defer c.Close()
				var r request
				var a answer
				if err := json.NewDecoder(bufio.NewReader(c)).Decode(&r); err != nil {
					a.Error = err.Error()
				} else if op := ops[r.Do]; op == nil {
					a.Error = "no such operation: " + r.Do
				} else if v, err := op(r.Arg); err != nil {
					a.Error = err.Error()
				} else {
					a.OK = v
				}
				json.NewEncoder(c).Encode(a)
			}()
		}
	}()
}

// ctl passes one request on and prints the answer. It waits for the socket, since a machine that just booted has none yet.
func ctl(line string) {
	var r request
	must(json.Unmarshal([]byte(line), &r))
	var c net.Conn
	var err error
	for end := time.Now().Add(20 * time.Second); ; time.Sleep(50 * time.Millisecond) {
		if c, err = net.Dial("unix", "@blackout-"+r.To); err == nil {
			break
		}
		if time.Now().After(end) {
			fail("the agent does not answer: " + err.Error())
		}
	}
	must(json.NewEncoder(c).Encode(r))
	var a answer
	must(json.NewDecoder(c).Decode(&a))
	if a.Error != "" {
		fail(a.Error)
	}
	must(json.NewEncoder(os.Stdout).Encode(a.OK))
}

func must(err error) {
	if err != nil {
		fail(err.Error())
	}
}

func fail(why string) {
	fmt.Fprintln(os.Stderr, "blackout-agent:", why)
	os.Exit(1)
}
