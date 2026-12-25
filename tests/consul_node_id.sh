#!/bin/bash
# sudo tests/consul_node_id.sh CONSUL [SECONDS]: what is on a new Consul server's disk when the power goes SECONDS (10) after its start?
#
# Consul runs on an ext4 file system that lives in a file. Linux writes to that file only what has been flushed or written out,
# so a copy of the file is the disk as a power cut would leave it. The copy is mounted, and the same Consul starts on it.
# It needs root (for the mounts), mkfs.ext4 and curl, and no virtax. Exit 0: Consul starts again. Exit 1: it does not.
# Any other exit: the test did not run.
set -euo pipefail
consul=$(realpath "$1") after=${2:-10} pid= dir=$(mktemp -d); mkdir "$dir/disk"
run() { "$consul" agent -server -bootstrap-expect=1 -data-dir="$dir/disk/data" -bind=127.0.0.1 -log-level=error >"$dir/log" 2>&1 & pid=$!; }
end() { [ -z "$pid" ] || { kill -9 "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; }; umount "$dir/disk" 2>/dev/null || true; }
trap 'end; rm -rf "$dir"' EXIT
node_id() { stat -c '%s bytes' "$dir/disk/data/node-id" 2>/dev/null || echo "not there"; }

"$consul" version | head -n 2 | tr '\n' ' '; echo
truncate -s 1G "$dir/image"; mkfs.ext4 -q "$dir/image"; mount -o loop "$dir/image" "$dir/disk" || exit 2
run; sleep "$after"; kill -STOP "$pid"
echo "node-id $after s after the first start: $(node_id)"
cp --sparse=always "$dir/image" "$dir/cut"
end; mount -o loop "$dir/cut" "$dir/disk" || exit 2
echo "node-id after the power cut:       $(node_id)"
run
for _ in $(seq 30); do
    kill -0 "$pid" 2>/dev/null || { echo "Consul does not start again: $(grep -m1 -i "node id" "$dir/log" || tail -n 1 "$dir/log")"; exit 1; }
    [ -z "$(curl -fsS -m 2 127.0.0.1:8500/v1/status/leader 2>/dev/null | tr -d '"')" ] || { echo "Consul starts again, and leads"; exit 0; }
    sleep 1
done
echo "Consul runs, but has no leader after 30 s"; exit 1
