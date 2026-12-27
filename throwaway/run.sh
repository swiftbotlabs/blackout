#!/bin/bash
# See blackout run, with one command, on a server that you throw away afterwards:
#
#     throwaway/run.sh --throwaway
#
# It needs Ubuntu 26.04 (or another system with Linux 6.17 or later) on x86-64 with KVM, 4 processors, 8 GB of memory, 25 GB free on
# the disk, and a user with sudo that asks for no password. It turns the server into a virtax cluster of its own: it installs
# packages and virtax 0.1.23, loads virtax's kernel module, stops Docker, opens the firewall's FORWARD chain, and lets the user log in to
# the same server by SSH. It doesn't undo any of that. So it does nothing without --throwaway.
#
# Then it freezes three NATS servers, each in a virtual machine of its own, and cuts their power in all eight combinations: once with NATS as it
# comes, which loses confirmed writes, and once with NATS told to flush each write, which must lose none. check.py decides from
# what was recorded whether that is how it went. It ends with 0 only then. Everything is kept in the folder throwaway-results.
set -euo pipefail; cd "$(dirname "$0")/.."
[ "${1:-}" = --throwaway ] || { sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2; }
[ "$(id -u)" != 0 ] && sudo -n true || { echo "run this as a user with sudo that asks for no password, not as root"; exit 2; }
out=$PWD/throwaway-results; [ ! -e "$out" ] || { echo "$out is there already: move it away first"; exit 2; }
mkdir "$out"; started=$SECONDS
step() { # NAME COMMAND...: what it prints goes to the screen and into a file; the first step that fails ends everything
    local name=$1; shift; echo; echo "#### $name, $(((SECONDS - started) / 60)) minutes after the start"
    if ! "$@" 2>&1 | tee "$out/$name.txt"; then
        { free -m; df -h /; sudo dmesg | tail -n 200; sudo journalctl -b --no-pager | grep -i virtax | tail -n 1000; } > "$out/what-the-system-said.txt" 2>&1 || true
        echo; echo "FAILED at $name after $(((SECONDS - started) / 60)) minutes. What was seen is in $out"; exit 1
    fi
}
memory=$(awk '/^MemTotal/{print int($2 / 1024)}' /proc/meminfo)
at_once=8; [ "$memory" -ge 12000 ] || at_once=3                # how many of the eight futures run at the same time
export PIP_CONSTRAINT=$PWD/throwaway/constraints.txt PIP_DISABLE_PIP_VERSION_CHECK=1

step 1-cluster throwaway/cluster.sh "$PWD/.cluster/env"
set -a; . .cluster/env; set +a
step 2-as-it-comes ./quickstart.sh --parallel "$at_once"
. .venv/bin/activate
step 3-flushing-each-write blackout run cases/nats-sync-always.toml --parallel "$at_once" --out always.json
mv quickstart.json always.json "$out"
step 4-verdict python throwaway/check.py "$out/quickstart.json" "$out/always.json"
echo; echo "All of it took $(((SECONDS - started) / 60)) minutes. The logs and the raw results are in $out"
