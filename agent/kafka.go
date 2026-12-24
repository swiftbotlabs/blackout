package main

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	"github.com/twmb/franz-go/pkg/kerr"
	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/pkg/kmsg"
)

// Kafka: a topic with one partition and up to three replicas, of which two have to have a record before it is
// acknowledged (acks=all, min.insync.replicas=2). Broker 1 has to be the case's first server, and so on.
type kafkaDriver struct {
	names, servers []string
	mu             sync.Mutex
	client         *kgo.Client
}

const topic = "ledger"

func (d *kafkaDriver) connect() (*kgo.Client, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if d.client != nil {
		return d.client, nil
	}
	// Each record is sent by itself, and a record that is not confirmed in time is given up: whether it is there is
	// then for the ledger to doubt. So this needs no numbers by which the brokers tell a record that was sent twice.
	client, err := kgo.NewClient(kgo.SeedBrokers(d.servers...), kgo.RecordPartitioner(kgo.ManualPartitioner()),
		kgo.RequiredAcks(kgo.AllISRAcks()), kgo.DisableIdempotentWrite(), kgo.MaxProduceRequestsInflightPerBroker(8), kgo.ProducerLinger(0),
		kgo.DialTimeout(2*time.Second), kgo.MetadataMinAge(200*time.Millisecond),
		kgo.RetryBackoffFn(func(int) time.Duration { return 200 * time.Millisecond }))
	d.client = client
	return client, err
}

func (d *kafkaDriver) setup(ctx context.Context) error {
	client, err := d.connect()
	if err != nil {
		return err
	}
	copies := min(3, len(d.servers))
	t, enough := kmsg.NewCreateTopicsRequestTopic(), kmsg.NewCreateTopicsRequestTopicConfig()
	t.Topic, t.NumPartitions, t.ReplicationFactor = topic, 1, int16(copies)
	enough.Name, enough.Value = "min.insync.replicas", kmsg.StringPtr(fmt.Sprint(copies/2+1))
	t.Configs = append(t.Configs, enough)
	req := kmsg.NewPtrCreateTopicsRequest()
	req.Topics = append(req.Topics, t)
	resp, err := req.RequestWith(ctx, client)
	if err != nil {
		return err
	}
	for _, made := range resp.Topics {
		if err := kerr.ErrorForCode(made.ErrorCode); err != nil && !errors.Is(err, kerr.TopicAlreadyExists) {
			return err
		}
	}
	return nil
}

func (d *kafkaDriver) write(ctx context.Context, record string) error {
	client, err := d.connect()
	if err != nil {
		return err
	}
	return client.ProduceSync(ctx, &kgo.Record{Topic: topic, Value: []byte(record)}).FirstErr()
}

// read asks the partition's leader.
func (d *kafkaDriver) read(ctx context.Context) (map[string]int, error) {
	_, leader, err := d.partition(ctx)
	if err != nil {
		return nil, err
	}
	return d.from(ctx, leader)
}

func (d *kafkaDriver) copyOf(ctx context.Context, server int) (map[string]int, error) {
	return d.from(ctx, int32(server+1))
}

func (d *kafkaDriver) leader(ctx context.Context) (leading, error) {
	_, leader, err := d.partition(ctx)
	if err != nil {
		return leading{}, err
	}
	name := d.names[leader-1]
	return leading{name, name}, nil // a producer always sends to the leader
}

// partition returns the topic's own number and the broker that leads its partition.
func (d *kafkaDriver) partition(ctx context.Context) (id [16]byte, leader int32, err error) {
	client, err := d.connect()
	if err != nil {
		return id, 0, err
	}
	t := kmsg.NewMetadataRequestTopic()
	t.Topic = kmsg.StringPtr(topic)
	req := kmsg.NewPtrMetadataRequest()
	req.Topics = append(req.Topics, t)
	resp, err := req.RequestWith(ctx, client)
	if err != nil {
		return id, 0, err
	}
	if len(resp.Topics) != 1 {
		return id, 0, errors.New("the brokers do not say where the topic is")
	}
	if err := kerr.ErrorForCode(resp.Topics[0].ErrorCode); err != nil {
		return id, 0, err
	}
	if len(resp.Topics[0].Partitions) != 1 {
		return id, 0, errors.New("the brokers do not say where the topic's partition is")
	}
	p := resp.Topics[0].Partitions[0]
	if err := kerr.ErrorForCode(p.ErrorCode); err != nil {
		return id, 0, err
	}
	if p.Leader < 1 || int(p.Leader) > len(d.names) {
		return id, 0, fmt.Errorf("the partition's leader is broker %d", p.Leader)
	}
	return resp.Topics[0].TopicID, p.Leader, nil
}

// from reads what a broker gives to a consumer: all that it knows to be on enough replicas. A follower answers too, out
// of the replica that it has.
func (d *kafkaDriver) from(ctx context.Context, broker int32) (map[string]int, error) {
	id, _, err := d.partition(ctx)
	if errors.Is(err, kerr.UnknownTopicOrPartition) {
		return map[string]int{}, nil // the cluster answered: it has no such topic
	}
	if err != nil {
		return nil, err
	}
	there := map[string]int{}
	for next := int64(0); ; {
		p := kmsg.NewFetchRequestTopicPartition()
		p.FetchOffset, p.PartitionMaxBytes = next, 4<<20
		t := kmsg.NewFetchRequestTopic()
		t.Topic, t.TopicID, t.Partitions = topic, id, append(t.Partitions, p) // older brokers go by the name, newer ones by the number
		req := kmsg.NewPtrFetchRequest()
		req.MaxWaitMillis, req.MaxBytes, req.Topics = 100, 8<<20, append(req.Topics, t)
		resp, err := req.RequestWith(ctx, d.client.Broker(int(broker)))
		if err != nil {
			return nil, err
		}
		if err := kerr.ErrorForCode(resp.ErrorCode); err != nil {
			return nil, err
		}
		if len(resp.Topics) != 1 || len(resp.Topics[0].Partitions) != 1 {
			return nil, fmt.Errorf("broker %d answered for no partition", broker)
		}
		held := &resp.Topics[0].Partitions[0]
		got, after := kgo.ProcessFetchPartition(kgo.ProcessFetchPartitionOpts{Topic: topic, Offset: next}, held, kgo.DefaultDecompressor(), nil)
		if got.Err != nil {
			return nil, got.Err
		}
		for _, r := range got.Records {
			there[string(r.Value)]++
		}
		if after >= held.HighWatermark {
			return there, nil
		}
		if after == next {
			return nil, fmt.Errorf("broker %d gave %d of %d records and no more", broker, next, held.HighWatermark)
		}
		next = after
	}
}
