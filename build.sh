#!/bin/sh
# Builds the program that goes into the machines, and runs both test suites. The machines run Linux on x86-64 unless
# GOARCH says otherwise, whatever this computer is; the program's own tests need Linux.
set -eu; cd "$(dirname "$0")"
(cd agent && export CGO_ENABLED=0 GOOS=linux GOARCH="${GOARCH:-amd64}" && go vet . && go build -trimpath -ldflags="-s -w" -o ../build/blackout-agent .)
[ "$(uname -s)" != Linux ] || (cd agent && GOARCH= go test .)
python3 -m unittest discover -s tests
