"""python tests/live_flush.py CUTS MACHINES WORKER "ssh ubuntu@10.0.0.21" [wait]: is a write that was flushed still there after its worker lost its power?

MACHINES machines on WORKER write 1, 2, 3 ... each into a block of its own of a second disk that has no file system, flush it
(fdatasync, which raises when it fails) and tell the number only then. The worker loses its power (sysrq b, over ssh). When the
machines run again, their disks are compared with what they had told. Prints one line of JSON for each machine and cut: the last
number told, those told that are not on the disk, and how long before the last one each of these was told.

With "wait", it goes on after cut N only when there is a file scanned-N, so that pool_search.py can look before anything else is
written. It needs a virtax cluster with two workers, whose control node and pool are not on WORKER."""
import json, os, re, shlex, subprocess, sys, threading, time

import virtax
CUTS, MACHINES, WORKER = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
SSH = [*shlex.split(sys.argv[4]), "-o", "BatchMode=yes", "-o", "ConnectTimeout=3"]
WRITE = """
import os, sys, itertools
tag, blocks = bytes.fromhex(sys.argv[1]), 1 << 18
file = os.open("/dev/vdb", os.O_RDWR)
for n in itertools.count(1):
    os.pwrite(file, (tag + n.to_bytes(8, "big") + bytes(8)) * 128, n * 4096)
    os.fdatasync(file)
    os.write(1, b"%d\\n" % n)
"""
READ = """
import os, sys
tag, last = bytes.fromhex(sys.argv[1]), int(sys.argv[2])
os.sync(); open("/proc/sys/vm/drop_caches", "w").write("3"); file = os.open("/dev/vdb", os.O_RDONLY)
print(*[n for n in range(1, last + 1) if os.pread(file, 4096, n * 4096) != (tag + n.to_bytes(8, "big") + bytes(8)) * 128])
"""
def told(client, machine, tag, into):
    try:
        with client.inside.exec(machine, ["python", "-c", WRITE, tag.hex()]) as command:
            rest = b""
            for said in command:
                if isinstance(said, virtax.Output):
                    now = time.monotonic(); *lines, rest = (rest + said.bytes).split(b"\n")
                    into += [(int(n), now) for n in lines]
                elif isinstance(said, virtax.Errors): print("the writer says:", said.bytes[:300], file=sys.stderr, flush=True)
    except virtax.VirtaxError as e: into.append((0, time.monotonic()))
def ask(client, machine, *argv):
    with client.inside.exec(machine, ["python", "-c", *argv]) as command:
        return b"".join(s.bytes for s in command if isinstance(s, (virtax.Output, virtax.Errors))).decode().strip()
with virtax.Client() as client:
    image = client.disk.from_image("docker.io/library/python:3.14-alpine", wait=True)
    ms = [client.machine.create(virtax.FromOci(disk=client.disk.copy(image, wait=True).id), on=WORKER, wait=True, memory=256 * virtax.MiB, user="root", devices=[virtax.BlockDevice(disk=client.disk.create(1 << 30, wait=True).id, name="data")], command=["sleep"], args=["86400"], labels={"flush": "last"}).machine for _ in range(MACHINES)]
    print("ready", file=sys.stderr, flush=True)
    for cut in range(1, CUTS + 1):
        tags = [os.urandom(16) for _ in ms]; heard = [[] for _ in ms]
        threads = [threading.Thread(target=told, args=(client, m, t, h), daemon=True) for m, t, h in zip(ms, tags, heard)]
        for t in threads: t.start()
        time.sleep(12 + cut % 3)
        boot = subprocess.run([*SSH, "cat /proc/sys/kernel/random/boot_id"], capture_output=True, text=True).stdout
        try: subprocess.run([*SSH, "echo b | sudo tee /proc/sysrq-trigger"], capture_output=True, timeout=4)
        except subprocess.TimeoutExpired: pass
        said = [[(n, t) for n, t in list(h) if n] for h in heard]
        for _ in range(120):
            now = subprocess.run([*SSH, "systemctl is-active -q virtax-worker virtax-storage && cat /proc/sys/kernel/random/boot_id"], capture_output=True, text=True).stdout
            if now and now != boot: break
            time.sleep(1)
        for k, (m, tag, s) in enumerate(zip(ms, tags, said)):
            row = {"cut": cut, "machine": k, "tag": tag.hex(), "told": s[-1][0] if s else 0}
            for i in range(60):
                try: got = ask(client, m, READ, tag.hex(), str(row["told"]))
                except virtax.VirtaxError as e: got = f"? {e}"
                if re.fullmatch(r"[\d ]*", got): break
                time.sleep(1)
            if re.fullmatch(r"[\d ]*", got):
                gone = [int(n) for n in got.split()]; when = dict(s)
                row |= {"gone": gone[:50], "gone_count": len(gone), "gone_told_before_last_ms": [round((s[-1][1] - when[n]) * 1000, 1) for n in gone[:50]]}
            else: row["error"] = got[-300:]
            print(json.dumps(row), flush=True)
        print(f"cut {cut} done", file=sys.stderr, flush=True)
        if "wait" in sys.argv[5:] and cut < CUTS: # wait until the pool has been searched
            while not os.path.exists(f"scanned-{cut}"): time.sleep(1)
    for m in ms: client.machine.stop(m, force=True)
    for m in ms: client.machine.stop(m, force=True, wait=True); client.machine.remove(m, disks="all")
