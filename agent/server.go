package main

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"strings"
	"sync"
	"syscall"
	"time"

	"golang.org/x/sys/unix"
)

// server keeps the database running, as systemd or Kubernetes would: when it ends, it is started again a second later.
// How often it ended, and its last words, are what a person needs when a server does not come back after a cut.
type server struct {
	command []string
	as      *syscall.Credential // nil for root, as this program is
	pen     *pen                // where it runs; nil in tests, and then nothing can hold it still

	mu     sync.Mutex
	ended  int
	how    string
	words  []byte // the end of what it wrote since it was last started
	before []byte // and of what it wrote before it last ended
}

const lastWords = 8000

type serverState struct {
	Ended  int    `json:"ended"`                // how often it ended by itself
	How    string `json:"how,omitempty"`        // how it ended the last time
	Before string `json:"last_words,omitempty"` // what it said before that
	Now    string `json:"says,omitempty"`       // what it says since
	Waited int64  `json:"disk_waited_ms"`       // the longest time its disk had writes on their way and did none
}

func (s *server) keep() {
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT)
	for {
		cmd := exec.Command(s.command[0], s.command[1:]...)
		out := io.MultiWriter(os.Stdout, s)
		cmd.Stdout, cmd.Stderr = out, out
		cmd.SysProcAttr = &syscall.SysProcAttr{Credential: s.as}
		if s.pen != nil {
			cmd.SysProcAttr.UseCgroupFD, cmd.SysProcAttr.CgroupFD = true, s.pen.dir
		}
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

// credential reads the user an image names: NAME, NAME:GROUP, or numbers in place of either. The overlay needs root, so
// this program runs as root whatever the image says, and only the database runs as the image wants.
func credential(user string) (*syscall.Credential, error) {
	name, group, hasGroup := strings.Cut(user, ":")
	if name == "" {
		return nil, nil
	}
	uid, gid := name, "0"
	if line := entry("/etc/passwd", name); line != nil {
		uid, gid = line[2], line[3]
	}
	if hasGroup {
		gid = group
		if line := entry("/etc/group", group); line != nil {
			gid = line[2]
		}
	}
	var c syscall.Credential
	if _, err := fmt.Sscan(uid+" "+gid, &c.Uid, &c.Gid); err != nil {
		return nil, fmt.Errorf("the image runs as %q, who is nobody in it", user)
	}
	return &c, nil
}

// entry finds a name's line in a file like /etc/passwd.
func entry(file, name string) []string {
	text, _ := os.ReadFile(file)
	for line := range strings.Lines(string(text)) {
		if part := strings.Split(strings.TrimSpace(line), ":"); len(part) > 3 && part[0] == name {
			return part
		}
	}
	return nil
}

// A pen is a control group that the database lives in, with every process it starts. The kernel holds all of them still
// at once, and lets them go on where they were. Their machine still answers for them, so their peers wait instead of
// giving up: what a slow disk does.
type pen struct{ dir int }

func newPen() (*pen, error) {
	fs, err := unix.Fsopen("cgroup2", unix.FSOPEN_CLOEXEC)
	if err != nil {
		return nil, err
	}
	defer unix.Close(fs)
	if err := unix.FsconfigCreate(fs); err != nil {
		return nil, err
	}
	// The mount is given no place in the file system, so that the database's disk is as it would be without it.
	root, err := unix.Fsmount(fs, unix.FSMOUNT_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	defer unix.Close(root)
	if err := unix.Mkdirat(root, "blackout", 0o755); err != nil && !errors.Is(err, unix.EEXIST) {
		return nil, err
	}
	dir, err := unix.Openat(root, "blackout", unix.O_DIRECTORY|unix.O_CLOEXEC, 0)
	return &pen{dir}, err
}

func (p *pen) hold(still bool) error {
	f, err := unix.Openat(p.dir, "cgroup.freeze", unix.O_WRONLY|unix.O_CLOEXEC, 0)
	if err != nil {
		return err
	}
	defer unix.Close(f)
	_, err = unix.Write(f, map[bool][]byte{true: []byte("1"), false: []byte("0")}[still])
	return err
}

// spent is the processor time that all in the pen have had.
func (p *pen) spent() (time.Duration, error) {
	f, err := unix.Openat(p.dir, "cpu.stat", unix.O_RDONLY|unix.O_CLOEXEC, 0)
	if err != nil {
		return 0, err
	}
	defer unix.Close(f)
	text, us := make([]byte, 64), int64(0) // the first line holds the sum
	n, err := unix.Read(f, text)
	if err == nil {
		_, err = fmt.Sscanf(string(text[:n]), "usage_usec %d", &us)
	}
	return time.Duration(us) * time.Microsecond, err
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
	return serverState{Ended: s.ended, How: s.how, Before: string(s.before), Now: string(s.words)}
}
