package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net/http"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"google.golang.org/protobuf/encoding/protowire"
)

// Virtax's own control nodes: a record is a network of that name, made through the API that vx uses. The API is gRPC,
// and three calls with a field or two each need no generated code.
type virtaxDriver struct {
	names, servers []string
	mu             sync.Mutex
	next           int    // the server that every call goes to, until one fails
	key            string // an operator's API key
	marks          atomic.Int64
}

var h2c = func() *http.Client {
	var only http.Protocols
	only.SetUnencryptedHTTP2(true)
	return &http.Client{Transport: &http.Transport{Protocols: &only,
		HTTP2: &http.HTTP2Config{SendPingTimeout: 2 * time.Second, PingTimeout: 2 * time.Second}}}
}()

func (d *virtaxDriver) secret(key string) { d.mu.Lock(); d.key = key; d.mu.Unlock() }

// ask makes one gRPC call to one control node.
func (d *virtaxDriver) ask(ctx context.Context, server, method string, in []byte) (*http.Response, error) {
	d.mu.Lock()
	key := d.key
	d.mu.Unlock()
	if key == "" {
		return nil, errors.New("there is no API key yet")
	}
	frame := append(binary.BigEndian.AppendUint32([]byte{0}, uint32(len(in))), in...)
	req, err := http.NewRequestWithContext(ctx, "POST", server+"/virtax.control."+method, bytes.NewReader(frame))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/grpc")
	req.Header.Set("TE", "trailers")
	req.Header.Set("Authorization", "Bearer "+key)
	return h2c.Do(req)
}

// message reads the next message of an answer.
func message(from io.Reader) ([]byte, error) {
	var head [5]byte
	if _, err := io.ReadFull(from, head[:]); err != nil {
		return nil, err
	}
	if head[0] != 0 {
		return nil, errors.New("the answer is compressed, and this did not ask for that")
	}
	held := make([]byte, binary.BigEndian.Uint32(head[1:]))
	_, err := io.ReadFull(from, held)
	return held, err
}

// call makes a call that is answered once.
func (d *virtaxDriver) call(ctx context.Context, server, method string, in []byte) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	resp, err := d.ask(ctx, server, method, in)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	out, cut := message(resp.Body)
	if _, err := io.Copy(io.Discard, resp.Body); err != nil {
		return nil, err
	}
	// The status is a trailer, or a header when the answer is nothing but a status.
	status, why := resp.Trailer.Get("Grpc-Status"), resp.Trailer.Get("Grpc-Message")
	if status == "" {
		status, why = resp.Header.Get("Grpc-Status"), resp.Header.Get("Grpc-Message")
	}
	if status != "0" {
		return nil, fmt.Errorf("status %s: %s", status, why)
	}
	return out, cut
}

// leader asks for the stream of leaders, which begins with the one there is.
func (d *virtaxDriver) leader(ctx context.Context) (leading, error) {
	server := d.one()
	resp, err := d.ask(ctx, server, "cluster.Cluster/Leadership", nil)
	if err != nil {
		return leading{}, err
	}
	defer resp.Body.Close()
	answer, err := message(resp.Body)
	if err != nil {
		return leading{}, err
	}
	// Its field 1 is a Control, whose field 1 is its name.
	var name string
	err = fields(answer, 1, func(control []byte) error {
		return fields(control, 1, func(is []byte) error { name = string(is); return nil })
	})
	return leading{name, d.names[slices.Index(d.servers, server)]}, err
}

func (d *virtaxDriver) one() string {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.servers[d.next%len(d.servers)]
}

func (d *virtaxDriver) another() { d.mu.Lock(); d.next++; d.mu.Unlock() }

// make makes a network. CreateRequest holds a Described as field 1, and that holds the name as field 1.
func (d *virtaxDriver) make(ctx context.Context, server, name string) error {
	described := protowire.AppendString(protowire.AppendTag(nil, 1, protowire.BytesType), name)
	_, err := d.call(ctx, server, "network.Network/Create", protowire.AppendBytes(protowire.AppendTag(nil, 1, protowire.BytesType), described))
	return err
}

func (d *virtaxDriver) setup(ctx context.Context) error { return d.write(ctx, mark+"0") }

func (d *virtaxDriver) write(ctx context.Context, record string) error {
	err := d.make(ctx, d.one(), record)
	if err != nil {
		d.another()
	}
	return err
}

// The networks whose names begin like this are no records.
const mark = "mark-"

// read first makes a network through the node it then asks. The node has applied that change when it answers, and so
// every change agreed before it: a list alone could come from a node that is behind.
func (d *virtaxDriver) read(ctx context.Context) (map[string]int, error) {
	server := d.one()
	if err := d.make(ctx, server, fmt.Sprint(mark, time.Now().UnixNano(), "-", d.marks.Add(1))); err != nil {
		d.another()
		return nil, err
	}
	return d.list(ctx, server)
}

func (d *virtaxDriver) copyOf(ctx context.Context, server int) (map[string]int, error) {
	return d.list(ctx, d.servers[server])
}

func (d *virtaxDriver) list(ctx context.Context, server string) (map[string]int, error) {
	raw, err := d.call(ctx, server, "network.Network/List", nil)
	if err != nil {
		return nil, err
	}
	return networks(raw)
}

// networks reads the names out of a ListAnswer: its field 1 is each Network, whose field 2 is its name.
func networks(answer []byte) (map[string]int, error) {
	there := map[string]int{}
	err := fields(answer, 1, func(network []byte) error {
		return fields(network, 2, func(name []byte) error {
			if !bytes.HasPrefix(name, []byte(mark)) {
				there[string(name)]++
			}
			return nil
		})
	})
	return there, err
}

// fields passes on every field of a message that has this number and a length.
func fields(message []byte, want protowire.Number, each func([]byte) error) error {
	for len(message) > 0 {
		number, kind, n := protowire.ConsumeTag(message)
		if n < 0 {
			return protowire.ParseError(n)
		}
		message = message[n:]
		if number == want && kind == protowire.BytesType {
			held, n := protowire.ConsumeBytes(message)
			if n < 0 {
				return protowire.ParseError(n)
			}
			if err := each(held); err != nil {
				return err
			}
		}
		if n = protowire.ConsumeFieldValue(number, kind, message); n < 0 {
			return protowire.ParseError(n)
		}
		message = message[n:]
	}
	return nil
}
