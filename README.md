# blackout

**Freeze a running database cluster at one instant. Then cut the power to every combination of its servers, from that same instant, and see which cuts lose data.**

@@RESULT@@

K keeps running, X loses power. All eight lines start from the same frozen moment of the same running cluster, on [virtax](https://github.com/boxd-sh/virtax).

## Why

A replicated database promises that a write it confirmed survives a crash. Whether it does depends on which servers go down together, and at which moment. Tests usually kill servers at random and hope to hit the bad moment. If they hit it, the moment is gone, and nobody can ask what a different cut would have done.

A virtax point holds a machine's memory and its disk from one instant. That gives each server two futures:

- **K**: a fork of the point. The server goes on with its memory, as if nothing happened.
- **X**: a new machine that boots from a copy of the point's disk. Whatever was only in memory is gone, as after a power cut.

Three servers have eight combinations. blackout lives through all of them.

## What it found

Bold means that confirmed writes were gone, or that the cluster did not become well again. Every row links to the file with everything its futures did, and [a test](tests/test_results.py) checks the numbers here against it.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| NATS 2.12.15 with JetStream, as it comes | 24, of 3 moments | **All three servers at once: 2,184 of 4,860, 591 of 5,567 and 1,185 of 6,161 writes gone**, the last 27, 8 and 17 seconds. Any one or two: nothing | [file](results/nats-default.json) |
| The same with `sync_interval: always` | 24, of 3 moments | Nothing lost, all well again | [file](results/nats-sync-always.json) |
| InfluxDB 3.12.4 Core, one server | 12, of 3 moments | **Every power cut: 1,384 of 2,432, 1,255 of 2,755 and 1,337 of 3,045 writes gone**, the last 33 to 36 seconds. After it the server ends itself at every new write, which is [a known fault](https://github.com/influxdata/influxdb/issues/26970) | [file](results/influxdb3.json) |
| Three control nodes of virtax 0.1.19 | 48, of 6 moments | Nothing lost, all well again | [file](results/virtax-control.json) |

@@CASES@@

### In virtax itself

On the way we found three faults in virtax 0.1.19. Each report has the steps to repeat it:

- [#1982](https://github.com/boxd-sh/virtax/issues/1982): a machine ends at once and nothing says why when its image names a working folder that is in no layer, as the image of etcd does.
- [#1991](https://github.com/boxd-sh/virtax/issues/1991): two writes that wait for room in the pool wake each other without a pause, until the storage server uses every CPU. The report has a small repair, with which virtax's own storage tests still pass, and a test that fails without it.
- [#1992](https://github.com/boxd-sh/virtax/issues/1992): a machine whose writes wait for room in the pool does not stop, not even with `--force`.

## Run it

You need a virtax cluster (one server is enough), Python 3.11 or later and Go 1.26 or later.

```sh
git clone @@REPO@@ && cd blackout
python3 -m venv .venv && . .venv/bin/activate
pip install -e . && ./build.sh
export VIRTAX_API=... VIRTAX_API_KEY=...
blackout run cases/nats-default.toml
```

The quickest one is `cases/influxdb3.toml`: one server, two futures, about four minutes.

| Option | What it does |
|---|---|
| `--only XXK,XXX` | only these futures; `XXK@2` is that future of the second moment |
| `--moments 5` | freezes the same running cluster five times, and lives through every future of each moment |
| `--times 3` | lives through each future more than once: the same cut can end in more than one way |
| `--parallel 4` | more futures alive at the same time. They share the workers, so leave it at 1 for a fault that hangs on time-outs |
| `--disks-back 5` | a server that loses power also finds its disk as it was 5 seconds before (**B** instead of X), see [below](#when-a-virtax-worker-fails) |
| `--no-writeback` | the kernels of the servers write nothing to disk by themselves. Linux does so after half a minute, and saves by luck what a database forgot to flush. With this, one power cut shows every missing flush |
| `--add /path/in/image=FILE` | tests another build of the database without another image |
| `--then 3` | the power goes a second time, 3 seconds after it came back, see [below](#the-power-goes-twice) |
| `--careless 1500` | freezes the machines one after another on purpose: the check has to object |
| `--hold`, `--again` | keeps the frozen moments, and goes back to them, see [below](#go-back-to-a-moment) |
| `--keep` | leaves the futures running, to look inside with `vx machine exec` |

It exits with 0 when every future is well, 1 when something was lost or did not recover, and 2 when it could not judge every future or a frozen moment was not one instant. A stopped run removes what it made. After a crash, `blackout clean` lists what runs left in the cluster and asks before it removes it.

The two cases that test virtax itself need its control plane as a file, from a host where virtax is installed: `--add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control`.

### The power goes twice

A cluster is weakest while it recovers: a server that came back is still catching up, and only the others hold what it lacks. `--then 3` freezes each future with a power cut once more, 3 seconds after the power came back and with the client writing on. Then it lives through every cut from there. For three servers that makes 56 futures. `XKK-KXX` is the one in which n1 loses power, and n2 and n3 lose it when n1 is back.

### Go back to a moment

A failure that showed up once is not gone. `--hold` leaves the frozen moments in the cluster when the run ends, and `--again` goes back to them as often as you like, with the same memory and the same disks:

```sh
blackout run cases/nats-default.toml --moments 5 --hold --out found.json
blackout run cases/nats-default.toml --again found.json --only XXX@3 --times 10
```

With `--add`, the servers that lost power come back with another build: the fix, on the very disk that the old build left behind.

## Test your own cluster

Copy a file from [`cases/`](cases). It names an image, a command and the configuration files, and it can copy files from its own folder into the servers. Read a case from somebody else before you run it: it decides what runs in your cluster. If the database speaks HTTP, the case says how to write and read, and no code is needed:

```toml
write = 'POST /v3/kv/put {"key": "{record:base64}", "value": "MQ=="}'
read = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true}'
copy = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true, "serializable": true}'
```

`read` asks in the way that promises the most, `copy` asks one server what it holds by itself. A database with a protocol of its own needs a driver of four functions, as in [`agent/nats.go`](agent/nats.go): `setup`, `write`, `read` and `copyOf`.

## How it works

**One instant for the whole cluster.** The servers and the client that writes to them are separate machines. Capturing them one by one gives a picture that never existed: one machine remembers a message that the machine it came from has not sent yet. blackout pauses every machine, then captures every machine, then lets go. A paused machine sends nothing, so nobody can hold a message its sender's past does not contain. Messages on their way are lost, and TCP sends them again.

**It checks that, for every moment.** Every packet between machines carries a number, and a mark that no other packet has. Before the first future of a moment begins, blackout wakes up a fork of every machine. It asks each for the last packet it had received from each other machine, and asks that one whether its past holds this number with this mark. If not, the run says NOT ONE INSTANT and exits with 2. This matters. With `--careless 1500` the machines are captured one after another, 1.5 seconds apart. A NATS cluster that loses nothing in any future then [seems to lose 101 of 5,185 confirmed writes](results/nats-careless.json) in every future with one or two power cuts. The check objects: in 4 of 12 directions a machine held a packet that its sender had not sent.

**Connections survive the fork.** Virtax gives every fork a new address, which would end every TCP connection the frozen programs hold. blackout puts a small overlay in each machine ([`agent/overlay.go`](agent/overlay.go), a TUN device over UDP). The programs keep the addresses they had, and only the map from overlay address to virtax address changes. The machines draw that map themselves: each says hello to its whole network, and a fork does so the moment it sees that it has a new address. On NATS we counted: all 26 sockets of the connections inside the cluster were still the same ones 8 seconds after the fork.

**The client is part of the frozen moment.** It keeps the list of confirmed writes in memory and is forked with it, so each future is judged by exactly what the client knew at the cut. A write without an answer counts as unknown, never as lost.

**Then the cluster has to be well again.** Servers that kept running go on together at once. Those that lost power come back when they have booted. After that, in this order:

1. The cluster answers a read within 60 seconds.
2. Every confirmed write is there. One that is missing counts as lost only after 10 seconds of full reads without it.
3. The cluster takes a new write.
4. Every server, asked by itself, comes to hold what the cluster holds. This finds a server that looks well and is not.

| virtax gives | blackout uses it for |
|---|---|
| point (memory and disk of one instant) | both futures of a server, from one capture, and a moment to go back to |
| pause, then capture while paused | one instant for the whole cluster |
| copy-on-write memory and disks | many futures of a cluster on a small server |
| a fork can be captured like any machine | a second power cut, while the cluster recovers from the first |
| networks, with `egress` off | no future can reach another, or anything else |
| `exec` and `fs` inside machines | adding the agent to an image that has no shell |

### When a virtax worker fails

A flush inside a machine returns once the worker has the write, and [a worker that loses power without warning can lose what it had not pushed to the pool](https://docs.virtax.dev/internals/storage). The pool always holds a complete earlier state of the disk. `--disks-back 5` gives each server that loses power its disk from 5 seconds before the freeze, so it shows what a cluster on virtax goes through when workers fail, and how many may fail at once.

## Limits

- **What a power cut means here:** memory is gone, and the disk holds what the machine had given it. A drive that loses writes it had confirmed is only modelled by `--disks-back`.
- One moment is one moment. Another one can end in another way, so use `--moments` and `--times`.
- When virtax runs out of room for disks, writes wait and the database waits with them. A future that goes wrong while a disk did nothing for more than 5 seconds counts as not judged, because that was not the database's fault.
- Servers that kept running lose sight of each other while their forks wake up: @@APART@@ A database that elects a new leader faster than that will do so. Every run prints the longest such time. Forks wake up faster when little else goes on, so blackout starts the machines of one future at a time.
- A fork's wall clock jumps to the present. A database that trusts the clock sees the pause.
- The runs above were made on one worker inside a virtual machine. They say nothing about the speed of virtax or of the databases.

## Made during the hackathon

Everything in this repository was written for the virtax holiday hackathon, from 24 December 2026. It builds on the virtax Python SDK, the NATS Go client, `golang.org/x/sys` and `google.golang.org/protobuf`.

Related work: [Jepsen](https://jepsen.io) with [LazyFS](https://github.com/dsrhaslab/lazyfs) loses unflushed writes under a running database, one schedule at a time. [Its report on NATS 2.12.1](https://jepsen.io/analyses/nats-2.12.1) described in December 2025 what the first table shows, which is why we chose NATS: the answer is known, so a tool like this has to find it. The consistent cut goes back to [Chandy and Lamport, 1985](https://lamport.azurewebsites.net/pubs/chandy.pdf).

## Licence

Apache-2.0
