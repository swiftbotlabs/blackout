package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

// NATS JetStream: a file stream with three replicas. A record is acknowledged by the stream leader's publish answer.
type natsDriver struct {
	servers []string
	mu      sync.Mutex
	js      jetstream.JetStream
	leader  string
}

func (d *natsDriver) connect() (jetstream.JetStream, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.js != nil {
		return d.js, nil
	}
	nc, err := nats.Connect(strings.Join(d.servers, ","), nats.MaxReconnects(-1), nats.ReconnectWait(200*time.Millisecond),
		nats.Timeout(2*time.Second), nats.PingInterval(2*time.Second), nats.MaxPingsOutstanding(2))
	if err != nil {
		return nil, err
	}
	d.js, err = jetstream.New(nc)
	return d.js, err
}

func (d *natsDriver) setup(ctx context.Context) error {
	js, err := d.connect()
	if err != nil {
		return err
	}
	_, err = js.CreateOrUpdateStream(ctx, jetstream.StreamConfig{Name: "LEDGER", Subjects: []string{"ledger.>"},
		Replicas: min(3, len(d.servers)), Storage: jetstream.FileStorage})
	return err
}

func (d *natsDriver) write(ctx context.Context, w, n int) error {
	js, err := d.connect()
	if err != nil {
		return err
	}
	_, err = js.Publish(ctx, fmt.Sprintf("ledger.%d", w), []byte(key(w, n)), jetstream.WithRetryAttempts(0))
	return err
}

func (d *natsDriver) readAll(ctx context.Context) (map[string]int, error) {
	js, err := d.connect()
	if err != nil {
		return nil, err
	}
	there := map[string]int{}
	s, err := js.Stream(ctx, "LEDGER")
	if errors.Is(err, jetstream.ErrStreamNotFound) {
		d.leader = "the stream itself is gone"
		return there, nil
	}
	if err != nil {
		return nil, err
	}
	info := s.CachedInfo()
	if info.Cluster == nil || info.Cluster.Leader == "" {
		return nil, errors.New("the stream has no leader")
	}
	d.leader = info.Cluster.Leader
	if info.State.Msgs == 0 {
		return there, nil
	}
	c, err := s.OrderedConsumer(ctx, jetstream.OrderedConsumerConfig{DeliverPolicy: jetstream.DeliverAllPolicy})
	if err != nil {
		return nil, err
	}
	for {
		b, err := c.Fetch(5000, jetstream.FetchMaxWait(2*time.Second))
		if err != nil {
			return nil, err
		}
		for m := range b.Messages() {
			there[string(m.Data())]++
			md, err := m.Metadata()
			if err != nil {
				return nil, err
			}
			if md.Sequence.Stream >= info.State.LastSeq {
				return there, nil
			}
		}
		if err := b.Error(); err != nil {
			return nil, err
		}
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
	}
}

func (d *natsDriver) where() string { return d.leader }

// etcd over its JSON gateway. A read is linearizable, which is etcd's default: a leader confirms it with a majority.
type etcdDriver struct {
	servers []string
	mu      sync.Mutex
	next    int
	member  string
}

var etcdHTTP = &http.Client{Transport: &http.Transport{MaxIdleConnsPerHost: 16, IdleConnTimeout: 5 * time.Second}}

func (d *etcdDriver) call(ctx context.Context, path string, in, out any) error {
	d.mu.Lock()
	server := d.servers[d.next%len(d.servers)]
	d.mu.Unlock()
	body, _ := json.Marshal(in)
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "POST", server+path, bytes.NewReader(body))
	if err != nil {
		return err
	}
	resp, err := etcdHTTP.Do(req)
	if err == nil {
		defer resp.Body.Close()
		var raw []byte
		raw, err = io.ReadAll(resp.Body)
		if err == nil && resp.StatusCode != 200 {
			err = fmt.Errorf("%s: %s", resp.Status, bytes.TrimSpace(raw))
		}
		if err == nil {
			return json.Unmarshal(raw, out)
		}
	}
	d.mu.Lock() // another server next time
	d.next++
	d.mu.Unlock()
	return err
}

func b64(s string) string { return base64.StdEncoding.EncodeToString([]byte(s)) }

func (d *etcdDriver) setup(ctx context.Context) error {
	var out any
	return d.call(ctx, "/v3/kv/put", map[string]string{"key": b64("ready"), "value": b64("1")}, &out)
}

func (d *etcdDriver) write(ctx context.Context, w, n int) error {
	var out any
	return d.call(ctx, "/v3/kv/put", map[string]string{"key": b64("ledger/" + key(w, n)), "value": b64("1")}, &out)
}

func (d *etcdDriver) readAll(ctx context.Context) (map[string]int, error) {
	var out struct {
		Header struct {
			MemberID string `json:"member_id"`
		} `json:"header"`
		Kvs []struct {
			Key []byte `json:"key"`
		} `json:"kvs"`
	}
	err := d.call(ctx, "/v3/kv/range", map[string]any{"key": b64("ledger/"), "range_end": b64("ledger0"), "keys_only": true}, &out)
	if err != nil {
		return nil, err
	}
	there := map[string]int{}
	for _, kv := range out.Kvs {
		there[strings.TrimPrefix(string(kv.Key), "ledger/")]++
	}
	d.member = out.Header.MemberID
	return there, nil
}

func (d *etcdDriver) where() string { return "member " + d.member }
