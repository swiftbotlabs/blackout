# blackout

**Freeze a running database cluster at one instant. Then cut the power to every combination of its servers, from that same instant, and see which cuts lose data.**

```console
$ blackout run cases/nats-default.toml
nats-default  (3 servers, docker.io/library/nats:2.12.15-alpine)
  frozen after 4898 acknowledged writes
  KKK  no power cut                kept all 4898
  XKK  power cut at n1             kept all 4898
  KXK  power cut at n2             kept all 4898
  KKX  power cut at n3             kept all 4898
  XXK  power cut at n1 and n2      kept all 4898
  XKX  power cut at n1 and n3      kept all 4898
  KXX  power cut at n2 and n3      kept all 4898
  XXX  power cut at n1, n2 and n3  LOST 2164 of 4898 acknowledged writes, back to 27.0 s before the cut
  one instant: in 12 directions between machines, all that had been received had been sent
  servers that kept running were without each other for at most 4.3 s
  smallest cuts that lose data: n1, n2 and n3
```

K keeps running, X loses power. All eight lines start from the same frozen moment of the same running cluster, on [virtax](https://github.com/boxd-sh/virtax). The client that writes is frozen together with the three servers. That makes four machines, and 12 directions for the check. ([Everything this run recorded](results/nats-one-moment.json), and [the film of it](https://youtu.be/kI9xS_S07lQ).)

## Why

A replicated database promises that a write it confirmed survives a crash. Whether it does depends on which servers go down together, and at which moment. Tests usually kill servers at random and hope to hit the bad moment. If they hit it, the moment is gone, and nobody can ask what a different cut would have done.

A virtax point holds a machine's memory and its disk from one instant. That gives each server two futures:

- **K**: a fork of the point. The server goes on with its memory.
- **X**: a new machine that boots from a copy of the point's disk. Whatever was only in memory is gone. Virtax's documentation says that such a copy ["holds what was on it at that instant, as after a power cut"](https://docs.virtax.dev/concepts/disks).

Three servers have eight combinations. blackout lives through all of them.

## What it found

Bold means that confirmed writes were gone, or that the cluster did not become well again. Every row links to the file with everything its futures did, and [a test](tests/test_results.py) checks the numbers here against it. [The command behind each file](results/README.md) is there too. The client writes about 80 records a second.

NATS with its default setting, and InfluxDB 3 Core with its data in files, confirm a write before it is flushed, and that shows. The databases that flush first lost no confirmed write, as long as their disks kept what they had been given. One of them, Consul, does not start again all the same: one small file of it is never flushed.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| NATS 2.12.15 with JetStream, as it comes: it [flushes every two minutes](https://docs.nats.io/reference/config/jetstream) | 8 at each of 3 moments | **All three servers at once: 2,184 of 4,860, 591 of 5,567 and 1,185 of 6,161 writes gone**, the last 27, 8 and 17 seconds. A minute later n3 still held 60 or 72 records that the two others lacked. Any one or two, at these moments: nothing | [file](results/nats-default.json) |
| The same with `--no-writeback` (see below) | 2 at one moment | **All three at once: all 4,916 writes gone** | [file](results/nats-no-writeback.json) |
| NATS as it comes, with n3 cut off from the others for 15 seconds before each freeze | 8 at each of 2 moments, 3 times each | **Two servers are enough, n1 and n2: 400 or 412 of 5,256 writes gone at one moment, 68 or 2,123 of 6,998 at the other.** How many depends on whose disk wins: at the second moment that of n1 was 1 second old, and that of n2 31 seconds. Any other one or two, at these moments: nothing | [file](results/nats-one-behind.json) |
| NATS with `sync_interval: always` | 8 at each of 3 moments | Nothing lost, all well again | [file](results/nats-sync-always.json) |
| The same with `--no-writeback` | 8 at one moment | Nothing lost, all well again | [file](results/nats-sync-always-no-writeback.json) |
| InfluxDB 3.12.4 Core, one server | 2 at each of 3 moments, twice | **Every power cut: 1,384 of 2,432, 1,255 of 2,755 and 1,337 of 3,045 writes gone**, the last 33 to 36 seconds. After it the server ends itself at every new write, which is [a known fault](https://github.com/influxdata/influxdb/issues/26970) | [file](results/influxdb3.json) |
| The same with `--no-writeback` | 2 at each of 2 moments | **Every power cut: the server does not start again, because the file of its catalog is empty** | [file](results/influxdb3-no-writeback.json) |
| etcd 3.6.6, with `--no-writeback` | 8 at each of 3 moments | Nothing lost, all well again | [file](results/etcd.json) |
| etcd 3.6.6 on two virtax workers with one shared pool, with `--no-writeback` and all eight futures alive at once | 8 at one moment | Nothing lost, all well again | [file](results/etcd-two-workers.json) |
| etcd 3.6.6 with `--unsafe-no-fsync`: its flush turned off, a fault planted on purpose | 8 at one moment, 3 times each | **A server that loses power is broken every time: it ends itself at each start. When two or three lose power, the cluster does not answer any more** | [file](results/etcd-no-fsync.json) |
| etcd 3.6.6 with `--disks-back 5`: a server that loses power also finds [its disk 5 seconds back in time](#when-a-virtax-worker-fails) | 8 at one moment | **All three at once: 171 of 2,644 writes gone. n2 alone: it ends itself at each start.** Any two, and n1 or n3 alone: nothing | [file](results/etcd-disks-back.json) |
| rqlite 10.10.2, with `--no-writeback` | 8 at each of 2 moments | Nothing lost, all well again | [file](results/rqlite.json) |
| Consul 2.1.1, frozen 3 seconds after its first writes | 8 at one moment | **A server that loses power does not start again. When two or three lose power, the cluster does not answer any more** | [file](results/consul-first-seconds.json) |
| Consul 2.1.1, frozen after a minute | 8 at each of 2 moments | Nothing lost, all well again | [file](results/consul.json) |
| The same with `--no-writeback` | 8 at each of 2 moments | **A server that loses power does not start again. When two or three lose power, the cluster does not answer any more** | [file](results/consul-no-writeback.json) |
| Consul's main branch, built from source, frozen 3 seconds after its first writes, on two virtax workers | 8 at one moment | **A server that loses power does not start again. When two or three lose power, the cluster does not answer any more** | [file](results/consul-orig.json) |
| The same with [one line repaired](results/consul-node-id.diff) | 8 at one moment | Nothing lost, all well again | [file](results/consul-mine.json) |
| SurrealDB 4.1.5, one server, with `--no-writeback` | 2 at each of 3 moments | Nothing lost, all well again | [file](results/surrealdb.json) |
| Qdrant 1.21.0, one server, with `--no-writeback` | 2 at each of 3 moments | Nothing lost, all well again | [file](results/qdrant-one.json) |

How much is lost depends on the moment. Linux writes out what a program did not flush after about half a minute, and right after that little is at risk: [another run of NATS](results/nats-just-written-out.json) froze at such a moment and lost 20 of 4,881 writes. So blackout can freeze one cluster at several moments. And with `--no-writeback` the servers' kernels write nothing out by themselves. Then everything that was never flushed is gone after a cut, whenever it comes, and a database that still loses nothing does flush.

Consul shows what that is good for. It flushes its data. But a file called `node-id` it writes only once, at its first start, and never flushes. If the power goes before Linux has written the file out, it is there and empty, and Consul ends itself at each start: `NodeID in /consul/data/node-id is invalid: uuid string is wrong length`. In real life that concerns a server whose power goes in about the first half minute of its life. A minute after the start nobody would see it, and `--no-writeback` still does. It is not our doing either: [the same happens](results/consul-plain.txt) on an ordinary virtual machine, without virtax and without blackout. Somebody [reported the empty file in 2017](https://github.com/hashicorp/consul/issues/3489), after a forced restart, and the report is still open. [One changed line](results/consul-node-id.diff) repairs it. A Consul built with it came back well 3 of 3 times on that ordinary machine, and in all eight futures of a cluster.

### In virtax itself

Virtax keeps the state of a cluster on its control nodes, in a log that more than half of them must have. blackout tests three of them like any other database.

Virtax has [a power-cut test of its own](https://github.com/boxd-sh/virtax/tree/main/cluster/examples/powercut). It replays the disk writes of one node's store up to any point, leaves out pages that were not flushed yet, and can play a disk that lies about a flush. That is finer than what blackout does to a disk. blackout asks what the cluster does then: which nodes go down together, and what those that stay up still remember.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| virtax 0.1.19, with `--no-writeback` | 8 at each of 4 moments | Nothing lost, all well again | [file](results/virtax-control.json) |
| The same, with n1 cut off from the others for 40 seconds before the freeze, and `--then 2`: two seconds after the power is back it goes again | 11 at one moment | Nothing lost, all well again | [file](results/virtax-control-behind.json) |
| virtax 0.1.19 on two workers, with its leader held still for 8 seconds before the freeze: the others have elected a new one by then, and the old one still thinks that it leads | 8 at one moment, 2 times each | Nothing lost, all well again | [file](results/virtax-control-two-leaders.json) |
| virtax 0.1.18, frozen while the leader waits for an answer of n1 | 3 at each of 2 moments, 3 times each | **Power cut at n1, the node that the leader waits for: 6 of 6 times it comes back, looks well and gets no more changes.** It stays behind by 81 or 26 records. Power cut at n2 or n3: nothing | [file](results/virtax-control-stalled-0.1.18.json) |
| virtax 0.1.19, frozen while the leader waits for an answer of one of the others | 3 at each of 2 moments, 3 times each | Nothing lost, all well again | [file](results/virtax-control-stalled-0.1.19.json) |
| virtax 0.1.18 once more: frozen like that, the moment kept with `--hold`, and gone back to with `--again` | 8 at one moment | **Power cut at n1: it stays behind by 65 records. At n1 and n3 together: the cluster takes no more changes.** Any other: nothing | [file](results/virtax-control-held-0.1.18.json) |
| The same with virtax 0.1.19 | 8 at one moment | Nothing lost, all well again | [file](results/virtax-control-held-0.1.19.json) |

The fault of 0.1.18 is [#1903](https://github.com/boxd-sh/virtax/issues/1903), which another entry found and 0.1.19 repairs. When a node loses power while the leader waits for its answer, the leader goes on waiting, on a connection that the node does not know any more. The node gets no more changes until the leader changes. A test of one node's store cannot see that, because it is the leader's memory that is wrong. [`cases/virtax-control-stalled.toml`](cases/virtax-control-stalled.toml) holds one node still for half a second before the freeze, so that the leader waits for it at that instant.

Whether the cluster takes changes again after n1 and n3 lost power together is a matter of timing. It did not [three more times](results/virtax-control-held-0.1.18-again.json), when the two servers started some seconds after their machines. It did [three other times](results/virtax-control-held-0.1.18-at-once.json), when they started together with them.

On the way we found five faults in virtax 0.1.19. Each report has the steps to repeat it:

- [#1982](https://github.com/boxd-sh/virtax/issues/1982): a machine ends at once and nothing says why when its image names a working folder that is in no layer, as the image of etcd does.
- [#1991](https://github.com/boxd-sh/virtax/issues/1991): two writes that wait for room in the pool wake each other without a pause. Two of them cost 134 to 230% of a CPU, eight 374%. The report has a small repair, with which virtax's own storage tests still pass, and a test that fails without it.
- [#1992](https://github.com/boxd-sh/virtax/issues/1992): a machine whose writes wait for room in the pool does not stop, not even with `--force`.
- [#1998](https://github.com/boxd-sh/virtax/issues/1998): in the Python SDK's `AsyncClient`, `end()` raises an error when the command is already over, and its output and exit code are lost.
- [#2004](https://github.com/boxd-sh/virtax/issues/2004): when most of the control nodes go down while changes are coming in, the leader that is left gives no answer to any change until a majority is back. The documentation says that it refuses them. The report has a small repair, with which the other tests of virtax's cluster still pass, and a test that fails without it.

## How it works

**One instant for the whole cluster.** The servers and the client that writes to them are separate machines. Capturing them one by one gives a picture that never existed: one machine remembers a message that the machine it came from has not sent yet. blackout pauses every machine, then captures every machine, then lets go. A paused machine sends nothing, so nobody can hold a message its sender's past does not contain. Messages on their way are lost, and TCP sends them again.

Pausing them all took 19 to 98 milliseconds in the runs above, and once 260. It does not have to be faster. One instant means that no machine holds a packet its sender had not sent yet. Programs that know of each other only through the network cannot tell the difference.

**It checks that, for every moment.** Every packet between machines carries a number, and a mark that no other packet has. Before the first future of a moment begins, blackout wakes up a fork of every machine. For each pair it takes the last packet that the receiver had got before the freeze, and asks the sender's fork whether it had already sent it. If not, the run says NOT ONE INSTANT and exits with 2.

This matters. With `--careless 1500` the machines are captured one after another, 1.5 seconds apart. NATS with `sync_interval: always`, which loses nothing in any future above, then [seems to lose 101 of 5,185 confirmed writes](results/nats-careless.json) in every future with one or two power cuts, and does not answer any more in the one without a cut. The check objects: in 4 of 12 directions a machine held a packet that its sender had not sent.

**Connections survive the fork.** In a virtax cluster [no two machines have the same address](https://docs.virtax.dev/concepts/networks#addresses). Forks that live side by side need new ones, and that would end every TCP connection the frozen programs hold. blackout puts a small overlay in each machine ([`agent/overlay.go`](agent/overlay.go), a TUN device over UDP), which also numbers the packets for the check. The programs keep the addresses they had, and only the map from overlay address to virtax address changes. The machines draw that map themselves: each says hello to its whole network, and a fork does so the moment it sees that it has a new address. [A live test](tests/live_connections.py) asks the kernels: with NATS [all 26 sockets](results/nats-connections.txt) of its connections were open in the forks ten seconds later, with traffic in both directions. None had been reset, and no new one opened.

**On several workers** virtax decides where each server lives. A fork starts on the worker that froze it, because its memory is there already, and so the servers of one future wake up close together. A server that lost power boots from a copy of its disk in the shared pool, on any worker.

**The client is part of the frozen moment.** It keeps the list of confirmed writes in memory and is forked with it, so each future is judged by exactly what the client knew at the cut. A write without an answer counts as unknown, never as lost.

**Then the cluster has to be well again.** Servers that kept running go on together at once. Those that lost power come back when they have booted. After that, in this order:

1. The cluster answers a read within 60 seconds.
2. Every confirmed write is there. One that is missing counts as lost only after 10 seconds of full reads without it.
3. The cluster takes a new write.
4. Every server, asked by itself, comes to hold what the cluster holds within 60 seconds. This finds a server that looks well and is not.

| virtax gives | blackout uses it for |
|---|---|
| point (memory and disk of one instant) | both futures of a server, from one capture, and a moment to go back to |
| pause, then capture while paused | one instant for the whole cluster |
| copy-on-write memory and disks | many futures of a cluster on a small server |
| a fork can be captured like any machine | a second power cut, while the cluster recovers from the first |
| networks, with `egress` off | no future can reach another, or anything else |
| `exec` and `fs` inside machines | adding the agent to an image that has no shell |

Three things virtax does not do yet would help a tool like this: capture several machines at one instant, let forks of one machine live side by side with the address of their source, and start a fork paused, so that all forks of one moment can go on together. blackout does the first two itself. For the third it can only keep the time short, see [Limits](#limits).

### Where things are

| File | What it does |
|---|---|
| [`blackout/run.py`](blackout/run.py) | one run from the first boot to the verdict |
| [`blackout/lab.py`](blackout/lab.py) | everything blackout asks of virtax: machines, points, forks, networks, and whether a moment is one instant |
| [`blackout/report.py`](blackout/report.py) | what the answers mean, as a table and an exit code |
| [`agent/overlay.go`](agent/overlay.go) | the network that outlives a fork, with the number and the mark of every packet |
| [`agent/load.go`](agent/load.go) | the client: writes, remembers what was confirmed, reads it back |
| [`agent/server.go`](agent/server.go) | keeps the database running, holds it still, says how it ended |
| [`tests/test_run.py`](tests/test_run.py) | whole runs against a model of a cluster that loses what it did not flush, without virtax |

### When a virtax worker fails

A flush inside a machine returns once the worker has the write, and [a worker that loses power without warning can lose what it had not pushed to the pool](https://docs.virtax.dev/internals/storage). The pool always holds a complete earlier state of the disk. `--disks-back 5` gives each server that loses power its disk from 5 seconds before the freeze, so it shows what a cluster on virtax goes through when workers fail, and how many may fail at once.

etcd is an example. When all three servers found their disks 5 seconds back in time, 171 confirmed writes were gone. When only n2 did, its log ended earlier than the leader remembered, and it ended itself at every start: `tocommit(2653) is out of range [lastIndex(2482)]. Was the raft log corrupted, truncated, or lost?` So after a worker has lost its power without warning, an etcd server that ran on it should not simply be started again. It should be removed from its cluster and join it as a new one.

## Run it

You need a virtax cluster ([one server](https://docs.virtax.dev/setup/install/one-server) is enough), Python 3.11 or later and Go 1.26 or later.

```sh
git clone https://github.com/swiftbotlabs/blackout && cd blackout
python3 -m venv .venv && . .venv/bin/activate
pip install -e . && ./build.sh
export VIRTAX_API=... VIRTAX_API_KEY=...
blackout run cases/nats-default.toml
```

`build.sh` also runs all tests. They need no virtax: [whole runs](tests/test_run.py) go against a model of it.

The quickest one is `cases/influxdb3.toml`: one server, two futures, about four minutes. Runs are small, because forks share the memory and the disks of their point: three control nodes of virtax and their client, one future at a time, took about 1 GB of the server's memory.

| Option | What it does |
|---|---|
| `--only XXK,XXX` | only these futures; `XXK@2` is that future of the second moment |
| `--moments 5` | freezes the same running cluster five times, and lives through every future of each moment |
| `--times 3` | lives through each future more than once: the same cut can end in more than one way |
| `--parallel 4` | more futures alive at the same time. They share the workers, so leave it at 1 when the fault depends on time-outs |
| `--disks-back 5` | a server that loses power also finds its disk as it was 5 seconds before (**B** instead of X), see [below](#when-a-virtax-worker-fails) |
| `--no-writeback` | the servers' kernels write nothing to disk by themselves. Linux does that after half a minute, which can hide that a flush is missing |
| `--add /path/in/image=FILE` | tests another build of the database without another image |
| `--then 3` | the power goes a second time, 3 seconds after it came back, see [below](#the-power-goes-twice) |
| `--careless 1500` | freezes the machines one after another on purpose: the check has to object |
| `--hold`, `--again` | keeps the frozen moments, and goes back to them, see [below](#go-back-to-a-moment) |
| `--keep` | leaves the futures running, to look inside with `vx machine exec` |

It exits with 0 when every future is well, 1 when something was lost or did not recover, and 2 when it could not judge every future or a frozen moment was not one instant. A stopped run removes what it made. After a crash, `blackout clean` lists what runs left in the cluster and asks before it removes it.

The cases that test virtax itself need its control plane as a file: `--add /usr/local/bin/virtax-control=FILE`. Take the one from a host where virtax is installed, or a build of your own, to see what a change does before it is released.

### The power goes twice

A cluster is weakest while it recovers: a server that came back is still catching up, and only the others hold what it lacks. `--then 3` freezes each future with a power cut once more, 3 seconds after the power came back and with the client writing on. Then it lives through every cut from there. For three servers that makes 56 futures. `XKK-KXX` is the one in which n1 loses power, and n2 and n3 lose it when n1 is back.

### Go back to a moment

A failure that showed up once is not gone. `--hold` leaves the frozen moments in the cluster when the run ends, and `--again` goes back to them as often as you like, with the same memory and the same disks:

```sh
blackout run cases/nats-default.toml --moments 5 --hold --out found.json
blackout run cases/nats-default.toml --again found.json --only XXX@3 --times 10
```

With `--add`, the servers that lost power come back with another build: the fix, on the very disk that the old build left behind. Servers that kept running keep the old build in their memory, so a fault that sits there shows again.

## Test your own cluster

Copy a file from [`cases/`](cases). It names an image, a command and the configuration files, and it can copy files from its own folder into the servers. Read a case from somebody else before you run it: it decides what runs in your cluster. If the database speaks HTTP, the case says how to write and read, and no code is needed:

```toml
write = 'POST /v3/kv/put {"key": "{record:base64}", "value": "MQ=="}'
read = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true}'
copy = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true, "serializable": true}'
```

`read` asks in the way that promises the most, `copy` asks one server what it holds by itself. A database with a protocol of its own needs a driver of four functions, as in [`agent/nats.go`](agent/nats.go): `setup`, `write`, `read` and `copyOf`.

## Limits

- **What a power cut means here:** memory is gone, and the disk keeps every write that the server's kernel had handed to it, flushed or not. So blackout finds what a database left in the kernel's cache. It does not find writes that a drive tears or reorders. `--disks-back` puts the whole disk back to an earlier state.
- **Servers that kept running are silent for each other until their forks are awake.** That took 0.1 to 2 seconds with one future at a time, once 2.9, and up to 6.7 seconds with several at the same time. A database that elects a new leader sooner than that will do so, and a fault that ends with a new leader is then hidden. Every run prints the longest such time. Forks wake up faster when little else goes on, so blackout starts the machines of one future at a time.
- One moment is one moment. Another one can end in another way, so use `--moments` and `--times`.
- When virtax runs out of room for disks, writes wait and the database waits with them. A future that goes wrong while a disk did nothing for more than 5 seconds counts as not judged, because that was not the database's fault.
- A fork's wall clock jumps to the present. A database that trusts the clock sees the pause.
- The runs above were made on workers that are virtual machines themselves: on one of them, unless the row says two. They say nothing about the speed of virtax or of the databases.

## What is new

Everything in this repository was written for the virtax holiday hackathon, from 24 December 2026. It builds on the virtax Python SDK, the NATS Go client, `golang.org/x/sys` and `google.golang.org/protobuf`.

Others have been near this:

- [PACE](https://www.usenix.org/conference/osdi16/technical-sessions/presentation/alagappan) (OSDI 2016) asked eight systems nearly the same question: does the data survive when the replicas crash together? It records what a cluster writes, and works out the disk states that a crash can leave. That covers more states of the disks. In blackout the servers that did not crash go on too, with their memory.
- [Jepsen](https://jepsen.io) with [LazyFS](https://github.com/dsrhaslab/lazyfs) kills a database's process and drops what it had not flushed, one schedule at a time. [Its report on NATS 2.12.1](https://jepsen.io/analyses/nats-2.12.1) described in December 2025 what the first row of the table shows, which is why we began with NATS: the answer is known, so a tool like this has to find it. It also shows that losing one server can be enough when another is slow at the wrong time.
- [Antithesis](https://antithesis.com/blog/multiverse_debugging/) goes back to a moment and lets it go on in another way, with all servers as containers in one virtual machine of its own making. In blackout every server is a machine with its own kernel and its own disk. So one server can lose what its kernel had not written out, while the others go on from the same instant with their memory.
- Freezing machines so that no message is known before it is sent goes back to [Chandy and Lamport, 1985](https://lamport.azurewebsites.net/pubs/chandy.pdf).

## Licence

Apache-2.0
