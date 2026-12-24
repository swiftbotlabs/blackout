package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestRecordsAreFoundInPlainTextAndInBase64(t *testing.T) {
	for _, r := range []string{record(0, 7), record(63, 999999), record(late, 1)} {
		coded := base64.StdEncoding.EncodeToString([]byte(r))
		got := named([]byte(`{"kvs": [{"key": "` + coded + `"}, {"key": "cmVhZHk="}], "names": ["` + r + `", "` + r + `"]}`))
		if len(got) != 1 || got[r] != 3 {
			t.Errorf("%s: got %v", r, got)
		}
	}
}

func TestNumbersAreJSON(t *testing.T) {
	for r, want := range map[string]string{record(2, 13): "2000013", record(0, 7): "7", record(0, 0): "0"} {
		if got := number(r); got != want {
			t.Errorf("%s: got %s, want %s", r, got, want)
		}
	}
}

// Two servers: the first refuses with a status and then with words, the second takes it.
func TestARefusalGoesToAnotherServerNextTime(t *testing.T) {
	var asked []string
	var servers []string
	for i, answer := range []string{`{"error": "no"}`, `{}`} {
		s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			body, _ := io.ReadAll(r.Body)
			asked = append(asked, r.Method+" "+r.URL.String()+" "+string(body))
			if i == 0 && len(asked) == 1 {
				w.WriteHeader(http.StatusServiceUnavailable)
			}
			io.WriteString(w, answer)
		}))
		defer s.Close()
		servers = append(servers, s.URL)
	}
	d := newHTTPDriver(append(servers[:1:1], servers...), httpCalls{Write: `PUT /p/{record}?wait=true {"id": {number}, "k": "{record:base64}"}`, Refused: `"error"`})
	for n, want := range []bool{false, false, true, true} {
		if err := d.write(context.Background(), record(3, 5)); (err == nil) != want {
			t.Fatalf("write %d: %v", n, err)
		}
	}
	if want := `PUT /p/w03-000005?wait=true {"id": 3000005, "k": "dzAzLTAwMDAwNQ=="}`; len(asked) != 4 || asked[3] != want {
		t.Fatalf("asked %q", asked)
	}
}

// The first try makes the collection, but its answer never comes. The second one hears that it is there already.
func TestSomethingMadeByATryWithoutAnAnswerIsMade(t *testing.T) {
	asked := 0
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if asked++; asked == 1 {
			panic(http.ErrAbortHandler)
		}
		w.WriteHeader(http.StatusConflict)
	}))
	defer s.Close()
	var calls httpCalls
	if err := json.Unmarshal([]byte(`{"setup": [{"call": "PUT /collections/ledger {}"}]}`), &calls); err != nil {
		t.Fatal(err)
	}
	d := newHTTPDriver([]string{s.URL}, calls)
	for n, want := range []bool{false, true, true} {
		if err := d.setup(context.Background()); (err == nil) != want {
			t.Fatalf("try %d: %v", n, err)
		}
	}
	if asked != 2 {
		t.Fatalf("asked %d times", asked)
	}
}
