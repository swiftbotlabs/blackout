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
)

// etcd over its JSON gateway. A read is linearizable, which is etcd's default: the leader asks a majority first. A
// serializable read is what one member holds.
type etcdDriver struct {
	names, servers []string
	mu             sync.Mutex
	next           int
}

var etcdHTTP = &http.Client{Transport: &http.Transport{MaxIdleConnsPerHost: 16, IdleConnTimeout: 5 * time.Second}}

func b64(s string) string { return base64.StdEncoding.EncodeToString([]byte(s)) }

func (d *etcdDriver) call(ctx context.Context, server, path string, in map[string]any, out any) error {
	body, err := json.Marshal(in)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, "POST", server+path, bytes.NewReader(body))
	if err != nil {
		return err
	}
	resp, err := etcdHTTP.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(resp.Body)
	if err != nil {
		return err
	}
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("%s: %s", resp.Status, bytes.TrimSpace(raw))
	}
	return json.Unmarshal(raw, out)
}

// any calls one server, and another one next time if that did not work.
func (d *etcdDriver) any(ctx context.Context, path string, in map[string]any, out any) error {
	d.mu.Lock()
	server := d.servers[d.next%len(d.servers)]
	d.mu.Unlock()
	err := d.call(ctx, server, path, in, out)
	if err != nil {
		d.mu.Lock()
		d.next++
		d.mu.Unlock()
	}
	return err
}

func (d *etcdDriver) put(ctx context.Context, key string) error {
	return d.any(ctx, "/v3/kv/put", map[string]any{"key": b64(key), "value": b64("1")}, &struct{}{})
}

func (d *etcdDriver) setup(ctx context.Context) error { return d.put(ctx, "ready") }
func (d *etcdDriver) write(ctx context.Context, record string) error {
	return d.put(ctx, "ledger/"+record)
}

type etcdRange struct {
	Kvs []struct {
		Key []byte `json:"key"`
	} `json:"kvs"`
}

func (r etcdRange) records() map[string]int {
	there := map[string]int{}
	for _, kv := range r.Kvs {
		there[strings.TrimPrefix(string(kv.Key), "ledger/")]++
	}
	return there
}

func ledgerRange(own bool) map[string]any {
	return map[string]any{"key": b64("ledger/"), "range_end": b64("ledger0"), "keys_only": true, "serializable": own}
}

func (d *etcdDriver) read(ctx context.Context) (map[string]int, error) {
	var r etcdRange
	err := d.any(ctx, "/v3/kv/range", ledgerRange(false), &r)
	return r.records(), err
}

func (d *etcdDriver) copyOf(ctx context.Context, server int) (map[string]int, error) {
	var r etcdRange
	err := d.call(ctx, d.servers[server], "/v3/kv/range", ledgerRange(true), &r)
	return r.records(), err
}

func (d *etcdDriver) leader(ctx context.Context) (string, error) {
	for i, name := range d.names {
		var status struct {
			Leader string `json:"leader"`
			Header struct {
				Member string `json:"member_id"`
			} `json:"header"`
		}
		if err := d.call(ctx, d.servers[i], "/v3/maintenance/status", map[string]any{}, &status); err != nil {
			return "", err
		}
		if status.Leader == status.Header.Member {
			return name, nil
		}
	}
	return "", errors.New("no member says it leads")
}
