package main

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"github.com/nats-io/nats.go"
	"github.com/nats-io/nats.go/jetstream"
)

// NATS JetStream: a file stream with up to three replicas. A record is acknowledged by the publish answer, which the
// stream's leader gives once a majority has the record. The servers must be called what the case calls them.
type natsDriver struct {
	names, servers []string
	mu             sync.Mutex
	js             jetstream.JetStream
}

const stream = "LEDGER"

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
	_, err = js.CreateOrUpdateStream(ctx, jetstream.StreamConfig{Name: stream, Subjects: []string{"ledger.>"},
		Replicas: min(3, len(d.servers)), Storage: jetstream.FileStorage})
	return err
}

func (d *natsDriver) write(ctx context.Context, record string) error {
	js, err := d.connect()
	if err != nil {
		return err
	}
	writer, _, _ := strings.Cut(record, "-")
	_, err = js.Publish(ctx, "ledger."+writer, []byte(record), jetstream.WithRetryAttempts(0))
	return err
}

// read asks for the copy of the stream's leader.
func (d *natsDriver) read(ctx context.Context) (map[string]int, error) { return d.from(ctx, "") }

func (d *natsDriver) copyOf(ctx context.Context, server int) (map[string]int, error) {
	return d.from(ctx, d.names[server])
}

func (d *natsDriver) leader(ctx context.Context) (leading, error) {
	js, err := d.connect()
	if err != nil {
		return leading{}, err
	}
	s, err := js.Stream(ctx, stream)
	if err != nil {
		return leading{}, err
	}
	name, err := leads(s)
	return leading{name, js.Conn().ConnectedServerName()}, err
}

func leads(s jetstream.Stream) (string, error) {
	info := s.CachedInfo()
	if info.Cluster == nil || info.Cluster.Leader == "" {
		return "", errors.New("the stream has no leader")
	}
	return info.Cluster.Leader, nil
}

// holds tells whether the stream is kept on this server. For a while after a start NATS may not know the name of one of
// the servers that keep it.
func holds(s jetstream.Stream, server string, servers []string) (bool, error) {
	on := []string{}
	if at := s.CachedInfo().Cluster; at != nil {
		on = append(on, at.Leader)
		for _, r := range at.Replicas {
			on = append(on, r.Name)
		}
	}
	for _, name := range on {
		if !slices.Contains(servers, name) {
			return false, fmt.Errorf("the stream is kept on a server that has no name yet: %q", name)
		}
	}
	return slices.Contains(on, server), nil
}

// from reads the whole stream from the copy of one server, or of the leader when none is named. A consumer with one
// replica reads the copy of the server it is on. NATS picks that server at random, so this asks until it is the right one.
func (d *natsDriver) from(ctx context.Context, server string) (map[string]int, error) {
	js, err := d.connect()
	if err != nil {
		return nil, err
	}
	s, err := js.Stream(ctx, stream)
	if errors.Is(err, jetstream.ErrStreamNotFound) {
		return map[string]int{}, nil // the cluster answered: it has no such stream
	}
	if err != nil {
		return nil, err
	}
	leader, err := leads(s)
	if err != nil {
		return nil, err
	}
	if server == "" {
		server = leader
	} else if there, err := holds(s, server, d.names); err != nil || !there {
		return nil, err
	}
	for {
		c, err := s.CreateConsumer(ctx, jetstream.ConsumerConfig{Replicas: 1, MemoryStorage: true, AckPolicy: jetstream.AckNonePolicy,
			DeliverPolicy: jetstream.DeliverAllPolicy, InactiveThreshold: 30 * time.Second})
		if err != nil {
			return nil, err
		}
		at := c.CachedInfo()
		if at.Cluster != nil && at.Cluster.Leader == server {
			there, err := drain(ctx, c, at.NumPending)
			s.DeleteConsumer(ctx, at.Name)
			return there, err
		}
		s.DeleteConsumer(ctx, at.Name)
		if ctx.Err() != nil {
			return nil, fmt.Errorf("no consumer came to be on %s: %w", server, ctx.Err())
		}
	}
}

func drain(ctx context.Context, c jetstream.Consumer, pending uint64) (map[string]int, error) {
	there := map[string]int{}
	for got := uint64(0); got < pending; {
		b, err := c.Fetch(int(min(5000, pending-got)), jetstream.FetchMaxWait(3*time.Second))
		if err != nil {
			return nil, err
		}
		n := 0
		for m := range b.Messages() {
			there[string(m.Data())]++
			n++
		}
		if err := b.Error(); err != nil {
			return nil, err
		}
		if n == 0 {
			return nil, fmt.Errorf("%d of %d messages came and no more", got, pending)
		}
		got += uint64(n)
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
	}
	return there, nil
}
