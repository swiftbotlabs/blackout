#!/bin/sh
# From a clone to the first table of the README, on your own virtax cluster. One server is enough:
#
#     export VIRTAX_API=203.0.113.10 VIRTAX_API_KEY="$(cat .virtax-state/api-key)"
#     ./quickstart.sh
#
# The table is there after about five minutes, and the file to blame two or three minutes later. What it makes stays in this
# folder: a Python environment in .venv, the program for the machines in build, and Go in .go (1 GB with its caches) if this
# computer has none that is new enough. What you add goes to blackout, as in: ./quickstart.sh --parallel 2
set -eu; cd "$(dirname "$0")"
stop() { echo "quickstart: $*" >&2; exit 2; }

[ -n "${VIRTAX_API:-}" ] && [ -n "${VIRTAX_API_KEY:-}" ] || stop "VIRTAX_API or VIRTAX_API_KEY is not set.
After an install on one server they are the server's address and what .virtax-state/api-key beside its cluster.toml holds."
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || stop "this needs Python 3.11 or later as python3"
grep -qsF "$PWD/.venv" .venv/bin/activate || python3 -m venv --clear .venv || stop "on Debian and Ubuntu, first: sudo apt install python3-venv"
. .venv/bin/activate
python -m pip install -q -e .

if ! (cd agent && go list -m) >/dev/null 2>&1; then
    if [ ! -e .go/whole ]; then
        case "$(uname -sm)" in
            "Linux x86_64")  file=linux-amd64  sum=174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91;;
            "Linux aarch64") file=linux-arm64  sum=6646f0fca41f88090aef3ebbfc2b93a80b33c329f16f8a140302809eea0ebbdb;;
            "Darwin arm64")  file=darwin-arm64 sum=fc3e42ad253316ca380b8c79650e5949a2070035240bcba14020400eef19d2b0;;
            "Darwin x86_64") file=darwin-amd64 sum=830cfc7aa9cac957f03908131bee2a0e0e5d5b22f1596e2b5dcdd8740e1ee597;;
            *) stop "this needs Go 1.26 or later, from https://go.dev/dl";;
        esac
        echo "Go 1.26 or later is not here. Fetching Go 1.27.5 into .go"
        rm -rf .go; mkdir .go
        curl -fsSL "https://go.dev/dl/go1.27.5.$file.tar.gz" -o .go/archive
        [ "$( (sha256sum .go/archive || shasum -a 256 .go/archive) 2>/dev/null | cut -d " " -f 1)" = $sum ] || stop "what came from go.dev is not Go 1.27.5"
        tar xzf .go/archive -C .go --strip-components=1; rm .go/archive; : > .go/whole
    fi
    export PATH="$PWD/.go/bin:$PATH" GOPATH="$PWD/.go/path" GOCACHE="$PWD/.go/cache" GOFLAGS=-modcacherw
fi
./build.sh

rm -f quickstart.json; result=0
blackout run cases/nats-default.toml --parallel 8 --out quickstart.json "$@" || result=$?
[ $result = 1 ] && grep -qs '"verdict": "lost"' quickstart.json || exit $result
cat <<'END'

This is the known answer. NATS with its default setting confirms a write before it has flushed it,
so confirmed writes are gone when all three servers lose power together. Next, after
". .venv/bin/activate":

    blackout show results/nats-one-moment.json               # the run in the README
    blackout run cases/nats-sync-always.toml --parallel 8    # flushes every write: nothing is lost
END
