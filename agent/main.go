// blackout-agent is the one program blackout puts in every machine. It has five jobs:
//
//	run    bring up the overlay (overlay.go), then keep the database running (server.go)
//	exec   become the database: run starts it through this
//	load   write numbered records, remember which were acknowledged, read them back (load.go)
//	files  say what is in the files on a disk (files.go)
//	ctl    ask a running agent something, over a socket inside the machine
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

// nodeConfig comes in the variable BLACKOUT_NODE, not in a file, so that a server whose power was cut gets it again.
type nodeConfig struct {
	Inner string            `json:"inner"` // this machine's address on the overlay
	Block int               `json:"block"` // how many leading bits the addresses of one virtax network share
	Files map[string]string `json:"files"` // configuration files, by path
	User  string            `json:"user"`  // who the image wants its program to run as
	Lazy  bool              `json:"lazy"`  // the kernel writes nothing to disk by itself
	Last  bool              `json:"last"`  // nobody will freeze this machine
}

func main() {
	if len(os.Args) < 2 {
		fail("usage: blackout-agent run COMMAND... | exec COMMAND... | load CONFIG | files ROOT SINCE | ctl REQUEST")
	}
	switch os.Args[1] {
	case "run":
		run(os.Args[2:])
	case "exec":
		become(os.Args[2:])
	case "ctl":
		ctl(os.Args[2])
	case "load":
		load(os.Args[2])
	case "files":
		since, err := strconv.ParseInt(os.Args[3], 10, 64)
		must(err)
		c, err := changedSince(os.Args[2], since)
		must(err)
		must(json.NewEncoder(os.Stdout).Encode(c))
	default:
		fail("unknown command " + os.Args[1])
	}
}

func run(command []string) {
	// A fork reads its memory in as it touches it, so in the first moment after it woke up everything in it is slow, all
	// at once. This program goes first then: until the overlay works, the servers cannot hear each other.
	threads, err := os.ReadDir("/proc/self/task")
	must(err)
	for _, t := range threads { // threads that these start will have their priority
		id, _ := strconv.Atoi(t.Name())
		must(unix.Setpriority(unix.PRIO_PROCESS, id, -20))
	}
	started := time.Now().UnixNano()
	self, err := os.Executable()
	must(err)
	var cfg nodeConfig
	must(json.Unmarshal([]byte(os.Getenv("BLACKOUT_NODE")), &cfg))
	for path, text := range cfg.Files {
		must(os.MkdirAll(filepath.Dir(path), 0o755))
		must(os.WriteFile(path, []byte(text), 0o644))
	}
	if cfg.Lazy {
		must(flushedOnly())
	}
	who, err := credential(cfg.User)
	must(err)
	pen, err := newPen()
	must(err)
	srv, dsk := &server{command: append([]string{self, "exec"}, command...), as: who, pen: pen}, &disk{}
	go dsk.watch()
	hold := func(still bool) { must(pen.hold(still)); dsk.anew() }
	ov, err := newOverlay(cfg.Inner, cfg.Block, cfg.Last, hold, func() time.Duration { t, err := pen.spent(); must(err); return t })
	must(err)
	serveControl("node", map[string]func(json.RawMessage) (any, error){
		"block":    with(func(peers []string) (any, error) { ov.stopTalkingTo(peers); return "ok", nil }),
		"seen":     with(func(at string) (any, error) { return ov.seen(at) }),
		"sent":     with(func(q sentQuestion) (any, error) { return ov.sent(q) }),
		"together": with(func(a awake) (any, error) { return "ok", ov.together(a, time.Minute) }),
		"go on":    with(func(again bool) (any, error) { return ov.goOn(!again), nil }),
		"server":   with(func(struct{}) (any, error) { now := srv.state(); now.Waited = dsk.waited(); return now, nil }),
		"stall":    with(func(still bool) (any, error) { return "ok", pen.hold(still) }),
		"files":    with(func(struct{}) (any, error) { return changedSince("/", started) }),
		"lazy":     with(func(struct{}) (any, error) { return "ok", writeNothingUnasked("/proc/sys/vm") }),
		"flush":    with(func(these []string) (any, error) { return "ok", flush(these) }),
	})
	srv.keep()
}

// become turns this program into the database, with the priority that any program has.
func become(command []string) {
	runtime.LockOSThread() // a priority is a thread's, and this thread is the one that goes on as the database
	must(unix.Setpriority(unix.PRIO_PROCESS, 0, 0))
	path, err := exec.LookPath(command[0])
	must(err)
	must(syscall.Exec(path, command, os.Environ()))
}

// with reads an operation's argument as what the operation takes.
func with[T any](do func(T) (any, error)) func(json.RawMessage) (any, error) {
	return func(raw json.RawMessage) (any, error) {
		var arg T
		if len(raw) > 0 {
			if err := json.Unmarshal(raw, &arg); err != nil {
				return nil, err
			}
		}
		return do(arg)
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
