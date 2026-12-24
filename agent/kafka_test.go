package main

import (
	"context"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kfake"
)

// The driver against a Kafka that is only a model: three brokers in this process.
func TestKafka(t *testing.T) {
	c, err := kfake.NewCluster(kfake.NumBrokers(3))
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	d := &kafkaDriver{names: []string{"n1", "n2", "n3"}, servers: c.ListenAddrs()}
	if there, err := d.from(ctx, 1); err != nil || len(there) != 0 {
		t.Fatal("a topic that is not there:", there, err)
	}
	for range 2 { // the first answer can come too late, and then the topic is there already
		if err := d.setup(ctx); err != nil {
			t.Fatal(err)
		}
	}
	if err := c.MoveTopicPartition(topic, 0, 2); err != nil { // the model counts its brokers from 0, a case from 1
		t.Fatal(err)
	}
	for n := range 3 {
		if err := d.write(ctx, record(0, n)); err != nil {
			t.Fatal(err)
		}
	}
	there, err := d.read(ctx)
	if err != nil || len(there) != 3 || there[record(0, 2)] != 1 {
		t.Fatal(there, err)
	}
	if l, err := d.leader(ctx); err != nil || l != (leading{"n2", "n2"}) {
		t.Fatal(l, err)
	}
}
