#!/bin/bash
# One virtax cluster on this very server, for run.sh beside it, which says what this changes here. Only for a server that is thrown away
# afterwards.
# Writes the address and the key of the cluster's API to the file $1.
set -euo pipefail
env=${1:?call run.sh instead}; work=$PWD/.cluster; mkdir -p "$work"; cd "$work"
say() { echo; echo "== $(date -u +%T) $*"; }

VERSION=0.1.23
SUM=4e10088dfc33aed08749c3e75c5b221eb388f623511b0565de71e08b9ac391ce  # of virtax-install-linux-x86_64; it checks the rest of the release itself
POOL=${POOL:-14GiB}

say "What this machine has"
kernel=$(uname -r); echo "$(sed -n 's/^PRETTY_NAME="\(.*\)"/\1/p' /etc/os-release), Linux $kernel, $(uname -m), $(nproc) processors, $(free -m | awk '/Mem:/{print $2}') MB of memory"
df -h --output=avail,target . | tail -n 1
[ "$(df --output=avail -BG . | tail -n 1 | tr -dc 0-9)" -ge 20 ] || { echo "there is too little room on the disk"; exit 1; }
[ "$(awk '/^MemTotal/{print int($2 / 1024)}' /proc/meminfo)" -ge "${LEAST_MB:-7000}" ] || { echo "there is too little memory: 8 GB are needed"; exit 1; }
[ "$(uname -m)" = x86_64 ] || { echo "this script is for x86-64"; exit 1; }
[ "$(printf '6.17\n%s\n' "$kernel" | sort -V | head -n 1)" = 6.17 ] || { echo "virtax needs Linux 6.17 or later"; exit 1; }
[ -c /dev/kvm ] || { echo "there is no /dev/kvm: no machine can run here"; exit 1; }

say "Packages for the host module, and an SSH server"
sudo systemctl stop docker.socket docker 2>/dev/null || true   # its firewall drops what machines send to each other
sudo iptables -P FORWARD ACCEPT
export DEBIAN_FRONTEND=noninteractive
sudo apt-get -o Acquire::Retries=5 update -qq
sudo -E apt-get -o Acquire::Retries=5 install -y -qq --no-install-recommends dkms "linux-headers-$kernel" openssh-server python3-venv > apt.log 2>&1 || { tail -n 30 apt.log; exit 1; }

say "This user reaches this machine by SSH, as virtax-install wants it"
card=$(ip -4 -o route show default | awk '{print $5; exit}'); at=$(ip -4 -o addr show dev "$card" scope global | awk '{sub("/.*", "", $4); print $4; exit}'); user=$(id -un)
sudo systemctl start ssh 2>/dev/null || sudo systemctl start sshd; install -d -m 700 ~/.ssh
[ -f ~/.ssh/id_ed25519 ] || ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub >> ~/.ssh/authorized_keys; chmod 600 ~/.ssh/authorized_keys; chmod go-w ~
for _ in $(seq 20); do ssh-keyscan "$at" >> ~/.ssh/known_hosts 2>/dev/null && [ -s ~/.ssh/known_hosts ] && break; sleep 1; done
ssh -o BatchMode=yes "$user@$at" 'sudo -n true && echo "ssh and sudo work"'

say "virtax $VERSION"
curl -fsSL --retry 5 "https://storage.googleapis.com/virtax-releases/releases/$VERSION/virtax-install-linux-x86_64" -o virtax-install
echo "$SUM  virtax-install" | sha256sum -c; chmod +x virtax-install; export VIRTAX_VERSION=$VERSION
rm -f cluster.toml; ./virtax-install init --example single-node
sed -i "s/ubuntu@192\.0\.2\.10/$user@$at/; s/192\.0\.2\.10/$at/g; s/^outside = .*/outside = \"$card\"/; s/^version = .*/version = \"$VERSION\"/; s/^size = .*/size = \"$POOL\"/" cluster.toml
grep -vE '^\s*(#|$)' cluster.toml
grep -q "^version = \"$VERSION\"" cluster.toml && grep -q "^outside = \"$card\"" cluster.toml && grep -q "$user@$at" cluster.toml || { echo "the example cluster file is not what this script expects"; exit 1; }
./virtax-install up cluster.toml --dry-run
./virtax-install up cluster.toml
lsmod | grep '^virtax' || { echo "virtax's host module is not loaded"; exit 1; }
(umask 077; printf 'VIRTAX_API=%s\nVIRTAX_API_KEY=%s\n' "$at" "$(cat .virtax-state/api-key)" > "$env")
say "The cluster is up"
