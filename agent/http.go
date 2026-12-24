package main

import (
	"bytes"
	"cmp"
	"context"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strings"
	"sync"
	"time"
)

// Any database that speaks HTTP. The case says which calls to make, so that a new database needs no code. Records are
// found in an answer by their names, wherever the answer has them.
type httpDriver struct {
	servers []string
	calls   httpCalls
	refused *regexp.Regexp

	mu   sync.Mutex
	next int // the server to ask, another one after each refusal
	made int // how many of the setup's calls were answered
}

// Each call is one string: a method, a path and a body.
type httpCalls struct {
	Setup []struct {
		Call  string `json:"call"`
		Until string `json:"until"` // made again until the answer has this
	} `json:"setup"`
	Write   string `json:"write"`
	Read    string `json:"read"`
	Copy    string `json:"copy"`
	Refused string `json:"refused"` // an answer that has this is a refusal, whatever its status says
}

func newHTTPDriver(servers []string, calls httpCalls) *httpDriver {
	d := &httpDriver{servers: servers, calls: calls}
	if calls.Refused != "" {
		d.refused = regexp.MustCompile(calls.Refused)
	}
	return d
}

var web = &http.Client{Transport: &http.Transport{MaxIdleConnsPerHost: 64, IdleConnTimeout: 5 * time.Second}}

func (d *httpDriver) call(ctx context.Context, server, call, record string) ([]byte, error) {
	fill := strings.NewReplacer("{record}", record, "{record:base64}", base64.StdEncoding.EncodeToString([]byte(record)),
		"{number}", number(record))
	method, rest, _ := strings.Cut(fill.Replace(call), " ")
	path, body, _ := strings.Cut(rest, " ")
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, method, server+path, strings.NewReader(body))
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := web.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	answer, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode/100 != 2 || d.refused != nil && d.refused.Match(answer) {
		return nil, refusal{resp.StatusCode, fmt.Sprintf("%s: %s", resp.Status, bytes.TrimSpace(answer[:min(300, len(answer))]))}
	}
	return answer, nil
}

// refusal is an answer that says no.
type refusal struct {
	status int
	says   string
}

func (r refusal) Error() string { return r.says }

// number is another name for a record, for databases that want one: w02-000013 is 2000013.
func number(record string) string {
	digits := strings.TrimLeft(strings.NewReplacer("w", "", "-", "").Replace(record), "0")
	return cmp.Or(digits, "0")
}

// any asks one server, and another one next time if that did not work.
func (d *httpDriver) any(ctx context.Context, call, record string) ([]byte, error) {
	d.mu.Lock()
	at := d.next
	d.mu.Unlock()
	answer, err := d.call(ctx, d.servers[at%len(d.servers)], call, record)
	if err != nil {
		d.mu.Lock()
		d.next = at + 1
		d.mu.Unlock()
	}
	return answer, err
}

func (d *httpDriver) setup(ctx context.Context) error {
	for ; d.made < len(d.calls.Setup); d.made++ {
		step := d.calls.Setup[d.made]
		answer, err := d.any(ctx, step.Call, "")
		if no, ok := errors.AsType[refusal](err); ok && no.status == http.StatusConflict && step.Until == "" {
			continue // it is there already: an earlier try made it, and the answer came too late
		}
		if err != nil {
			return err
		}
		if step.Until != "" && !regexp.MustCompile("(?s)"+step.Until).Match(answer) {
			return fmt.Errorf("%s is not so far yet: %s", step.Call, bytes.TrimSpace(answer[:min(300, len(answer))]))
		}
	}
	return nil
}

func (d *httpDriver) write(ctx context.Context, record string) error {
	_, err := d.any(ctx, d.calls.Write, record)
	return err
}

func (d *httpDriver) read(ctx context.Context) (map[string]int, error) {
	answer, err := d.any(ctx, d.calls.Read, "")
	return named(answer), err
}

func (d *httpDriver) copyOf(ctx context.Context, server int) (map[string]int, error) {
	answer, err := d.call(ctx, d.servers[server], d.calls.Copy, "")
	return named(answer), err
}

var (
	plain = regexp.MustCompile(`w\d\d-\d{6}`)
	coded = regexp.MustCompile(`[A-Za-z0-9+/]{14}==`) // ten bytes in base64, which etcd's JSON has its keys in
)

func named(answer []byte) map[string]int {
	there := map[string]int{}
	for _, r := range plain.FindAll(answer, -1) {
		there[string(r)]++
	}
	for _, c := range coded.FindAll(answer, -1) {
		if r, err := base64.StdEncoding.DecodeString(string(c)); err == nil && plain.Match(r) {
			there[string(r)]++
		}
	}
	return there
}
