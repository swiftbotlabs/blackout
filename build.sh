#!/bin/sh
# Builds the program that goes into the machines, and runs both test suites.
set -eu; cd "$(dirname "$0")"
(cd agent && go vet . && go test . && CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o ../build/blackout-agent .)
python3 -m unittest discover -s tests
