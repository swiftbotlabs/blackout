package main

import (
	"context"
	"encoding/base64"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestRecordsAreFoundInPlainTextAndInBase64(t *testing.T) {
	coded := base64.StdEncoding.EncodeToString([]byte(record(1, 2)))
	got := named([]byte(`{"kvs": [{"key": "` + coded + `"}, {"key": "cmVhZHk="}], "names": ["` + record(0, 7) + `", "` + record(0, 7) + `"]}`))
	if len(got) != 2 || got[record(1, 2)] != 1 || got[record(0, 7)] != 2 {
		t.Fatalf("got %v", got)
	}
}

// Two servers: the first refuses with a status and then with words, the second takes it.
func TestNumbersAreJSON(t *testing.T) {
	for r, want := range map[string]string{record(2, 13): "20000013", record(0, 7): "7", record(0, 0): "0"} {
		if got := number(r); got != want {
			t.Errorf("%s: got %s, want %s", r, got, want)
		}
	}
}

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
	if want := `PUT /p/w3-0000005?wait=true {"id": 30000005, "k": "dzMtMDAwMDAwNQ=="}`; len(asked) != 4 || asked[3] != want {
		t.Fatalf("asked %q", asked)
	}
}
