#!/bin/bash
# cut.sh NAME AFTER DGRAPH: the runs k3 to k7 and f1 to f3 of whole-machines.txt (k2 was made with the version before, which did not try the start
# without the folder w; the six earlier runs were made with other versions: no orderly restarts,
# less quiet before the snapshot, and in j2 and j4 the option --raft snapshot-after-duration=30s). It needs base.img, a cloud image of Ubuntu 26.04, an ssh key and load.py beside it.
# A fresh virtual machine (Ubuntu 26.04) with a data disk (ext4 as mkfs and mount make it), with one Dgraph zero and one alpha, both with --survive filesystem.
# Everything else at its defaults. 28,000 mutations in two parts, each confirmed, both servers stopped in good order after each part. Then nothing is written any more. AFTER seconds after the alpha has taken its snapshot and deleted a log file, the machine is killed
# (SIGKILL; cache=none, so its disk has only what it had written). Then it boots again. Does the alpha start?
set -uo pipefail; cd $HOME/lab; n=$1 after=$2 bin=${3:-$HOME/lab/dgraph-25.5.2}; [ -s $bin ] || exit 2; mkdir -p run/$n; cd run/$n; port=$((24000+RANDOM%4000)); K=$HOME/lab/key
S=(-i $K -o IdentitiesOnly=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=3); g(){ timeout ${TO:-60} ssh "${S[@]}" -p $port ubuntu@127.0.0.1 "$@"; }
qemu-img create -q -f qcow2 -b $HOME/lab/base.img -F qcow2 disk.qcow2 6G; qemu-img create -q -f qcow2 data.qcow2 16G; printf '#cloud-config\nssh_authorized_keys: ["%s"]\n' "$(cat $K.pub)" > u; printf "instance-id: $n\nlocal-hostname: fresh\n" > m; cloud-localds seed.img u m
up(){ systemd-run --user --scope -q --unit=dg-$n-$1 -p MemoryMax=2900M -p MemorySwapMax=0 sudo -n setpriv --reuid $(id -u) --regid $(id -g) --groups $(id -g),$(getent group kvm|cut -d: -f3) --inh-caps=-all --bounding-set=-all \
  qemu-system-x86_64 -name dg-$n -machine q35,accel=kvm -cpu host -smp 3 -m 2400 -nodefaults -display none -monitor none -serial file:console$1 -pidfile $PWD/pid$1 -drive if=virtio,file=disk.qcow2,cache=none,discard=unmap -drive if=virtio,file=data.qcow2,cache=none,discard=unmap -drive if=virtio,file=seed.img,format=raw,readonly=on -device virtio-rng-pci \
  -netdev user,id=n,ipv6=off,hostfwd=tcp:127.0.0.1:$port-:22 -device virtio-net-pci,netdev=n > qemu$1.log 2>&1 < /dev/null & disown; for i in $(seq 60); do TO=5 g true 2>/dev/null && return; sleep 1; done; echo "no ssh"; exit 2; }
trap 'kill -9 $(cat pid1 pid2 2>/dev/null) 2>/dev/null; rm -f disk.qcow2 data.qcow2 seed.img' EXIT
cat > dg.sh <<'G'
# dg.sh NUMBER: zero and alpha as a user would start them; says whether the alpha is healthy
mkdir -p z a; (cd z; nohup ../dgraph zero --survive filesystem --my=127.0.0.1:5080 --telemetry "reports=false;sentry=false" > ../zero$1.log 2>&1 < /dev/null &); sleep 2
(cd a; nohup ../dgraph alpha --survive filesystem --my=127.0.0.1:7080 --zero=127.0.0.1:5080 --telemetry "reports=false;sentry=false" --cache size-mb=128 -v 2 > ../alpha$1.log 2>&1 < /dev/null &)
for s in $(seq 45); do curl -s -m 2 localhost:8080/health | grep -q '"healthy"' && { echo yes; exit; }; pgrep -f "dgraph alpha" >/dev/null || break; sleep 1; done; echo NO
G
M="d=/dev/\$(lsblk -dn -o NAME,SIZE | awk '\$2==\"16G\"{print \$1}')"; up 1; g "$M; sudo mkfs.ext4 -q \$d; mkdir -p db; sudo mount \$d db; sudo chown ubuntu db; findmnt -no FSTYPE,OPTIONS db" > mount1; scp -q "${S[@]}" -P $port $bin ubuntu@127.0.0.1:db/dgraph; scp -q "${S[@]}" -P $port ../../load.py dg.sh ubuntu@127.0.0.1:db/; echo "$(g 'cd db; chmod +x dgraph; sync; ./dgraph version 2>/dev/null | grep "Dgraph version"') | $n, killed $after s after the deletion"
echo "alpha is healthy: $(g 'cd db; bash dg.sh 1')"; g "curl -s localhost:8080/alter -d 'n: int @index(int) .' > /dev/null"
stop="for w in alpha zero; do p=\$(pgrep -f \"^../dgraph \$w\"); kill \$p; while kill -0 \$p 2>/dev/null; do sleep 0.1; done; done" # an orderly stop
TO=200 g "cd db; python3 load.py 127.0.0.1:8080 14000 > n1; $stop; bash dg.sh 1b" > /dev/null; TO=200 g "cd db; python3 load.py 127.0.0.1:8080 14000 14000 > n2; $stop; bash dg.sh 1c" > /dev/null; g 'cd db; echo "$(($(cat n1)+$(cat n2))) of 28000 mutations confirmed, the last at $(date -u +%T -r n2)"; mv alpha1.log alpha1a.log; mv alpha1c.log alpha1.log' # the alpha takes its first snapshot one minute after a start
TO=200 g 'cd db; while [ -e a/w/00001.wal ]; do sleep 0.05; done; ls a/w | tr "\n" " "; grep -E "Creating snapshot" alpha1.log | tail -1 | cut -c1-110'; sleep $after; kill -9 $(cat pid1); sleep 1
up 2; g "$M; sudo mount \$d db"; echo "log files after the power cut: $(g 'cd db; ls a/w | tr "\n" " "'); alpha starts again: $(g 'cd db; bash dg.sh 2')"; g 'cd db; curl -s -m 20 localhost:8080/query -H "Content-Type: application/dql" -d "{q(func: has(n)){count(uid)}}" | cut -c1-60; echo; grep -E "Init Raft Storage|^panic|Assert failed|configuration voters" alpha2.log | cut -c1-160'; g 'cat db/alpha2.log' > alpha2.log
if grep -q "^panic\|Assert failed" alpha2.log; then
 g 'pkill -x dgraph; sleep 2'; echo "once more: $(g 'cd db; bash dg.sh 3'); $(g 'grep -m1 "^panic\|Assert failed" db/alpha3.log')"; g 'pkill -x dgraph; sleep 2; cd db; mkdir old; cp -r z a old/; rm -rf a/w'
 echo "with the folder w of the alpha removed by hand: $(TO=90 g 'cd db; bash dg.sh 4')"; g 'cd db; sleep 3; curl -s -m 20 localhost:8080/query -H "Content-Type: application/dql" -d "{q(func: has(n)){count(uid)}}" | cut -c1-200; echo; grep -E "Init Raft Storage|^panic|Fatal" alpha4.log | head -5'; g 'cat db/alpha4.log' > alpha4.log
fi; g 'cat db/alpha1.log' > alpha1.log
