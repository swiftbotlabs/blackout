# blackout

**Freeze a database cluster once, then cut the power in every possible way.**

```console
$ blackout run cases/nats-default.toml
nats-default  (3 servers, docker.io/library/nats:2.12.15-alpine)
  frozen after 4876 acknowledged writes
  KKK  no power cut                kept all 4876
  XKK  power cut at n1             kept all 4876
  KXK  power cut at n2             kept all 4876
  KKX  power cut at n3             kept all 4876
  XXK  power cut at n1 and n2      kept all 4876
  XKX  power cut at n1 and n3      kept all 4876
  KXX  power cut at n2 and n3      kept all 4876
  XXX  power cut at n1, n2 and n3  LOST 2128 of 4876 acknowledged writes, back to 26.5 s before the cut
  one instant: in 12 directions between machines, all that had been received had been sent
  servers that kept running were held still until all were awake, for at most 4.3 s, and had had at most 197 ms of processor time before that
  smallest cuts that lose data: n1, n2 and n3
  written and not flushed yet when the power went at n1, n2 and n3:
    267 to 283 KB of 611 KB  /data/jetstream/$SYS/_js_/S-R3F-eKIytU7y/msgs/1.blk
    109 to 113 KB of 244 KB  /data/jetstream/$G/streams/LEDGER/msgs/1.blk
    all 52 bytes  /data/jetstream/$SYS/_js_/_meta_/msgs/index.db
    30 bytes in 1 more file
  the same cut again, with all of that flushed first: kept all 4876. A flush was missing
  with only this file flushed first: kept all, 3 of 3 times
    /data/jetstream/$SYS/_js_/S-R3F-eKIytU7y/msgs/1.blk
```

K keeps running, X loses power. All eight lines start from the same frozen moment of the same running cluster, on [virtax](https://github.com/boxd-sh/virtax). The client that writes is frozen together with the three servers, and it judges every future by the writes that had been confirmed to it. When writes are gone, blackout finds out why. Here it cut the power at the same instant again, each time with other files flushed first, and the one that matters is the Raft log of the stream: with only that file flushed, nothing was lost. ([Everything this run recorded](results/nats-one-moment.json), and [the film of it](https://youtu.be/ARB2GOJSwJQ).)

**What it has found in virtax 0.1.19:** seven faults reported, six confirmed by the maintainer, and five released in 0.1.20, he says. Our own steps on 0.1.20 show four of them repaired; a forced stop of [#1992](https://github.com/boxd-sh/virtax/issues/1992) still does not end. The heaviest: after a worker loses power it trusts its own half-written disks more than the pool, and an etcd cluster on it [lost 497 confirmed writes](#when-a-virtax-worker-fails) ([#2009](https://github.com/boxd-sh/virtax/issues/2009)). Our repairs are in [patches/](patches).

One command leads from a clone to the table above. It needs Python 3.11 and a virtax cluster. [One server](https://docs.virtax.dev/setup/install/one-server) is enough. It was tried from a clean copy with virtax 0.1.19 (5 min 14 s) and 0.1.20: there the table above is what it printed, after 5 min 4 s, and the reason after 7 min 52 s ([what it wrote](results/nats-one-moment.json)).

```sh
git clone https://github.com/swiftbotlabs/blackout && cd blackout
export VIRTAX_API=... VIRTAX_API_KEY=...
./quickstart.sh
```

## How it works

A replicated database promises that a write it confirmed survives a crash. Whether it does depends on which servers go down together, and at which moment. Tests usually kill servers at random and hope to hit the bad moment. If they hit it, the moment is gone, and nobody can ask what a different cut would have done.

A virtax point holds a machine's memory and its disk from one instant. That gives each server two futures:

- **K**: a fork of the point. The server goes on with its memory.
- **X**: a new machine that boots from a copy of the point's disk. Whatever was only in memory is gone. Virtax's documentation says that such a copy ["holds what was on it at that instant, as after a power cut"](https://docs.virtax.dev/concepts/disks).

Three servers have eight combinations. blackout runs all of them, on real machines with the real database. This is what it takes:

**One instant for the whole cluster.** The servers and the client that writes to them are separate machines. Capturing them one by one gives a picture that never existed: one machine remembers a message that the machine it came from has not sent yet. blackout pauses every machine, captures every machine, and lets go only when every snapshot is stored. A paused machine sends nothing, so nobody can hold a message its sender's past does not contain. Messages on their way are lost, and TCP sends them again. Virtax stops a paused machine's processors wherever they are, so a server can be caught in the middle of a flush, as in a real power cut. Pausing all of them took from 18 to 74 ms in the runs below, 37 ms in the middle, and up to 402 ms for a second cut, while servers recover ([all of them](results/README.md#the-command-behind-each-file)). It does not have to be faster: programs that know of each other only through the network cannot tell the difference.

The wait for the snapshots matters. Virtax accepts a capture before it takes it, so on a busy server a machine that is let go too soon can still be captured, at a later moment than the others. [Ramify](https://github.com/JahanzaibMohsin9/ramify#measured), another entry of this hackathon, found that by measuring. [`tests/live_freeze.py`](tests/live_freeze.py) measures it for blackout, with four etcd clusters that are frozen at the same moment on one server, over and over, while their clients write as fast as they can. Frozen in blackout's way, a cluster was at one instant 96 of 96 times, and stood still for 1.2 s in the median. With all snapshots asked for at the same moment and no pause, it was 57 of 96 times ([the table](results/README.md#how-long-a-freeze-takes)).

**A check of that, for every moment.** Every packet between machines carries a number, and a mark that no other packet has. Before the first future of a moment begins, blackout wakes up a fork of every machine. For each pair it takes the last packet that the receiver had got before the freeze, and asks the sender's fork whether it had already sent it. If not, the run says NOT ONE INSTANT and exits with 2. This matters. With `--careless 1500` the machines are captured one after another, 1.5 seconds apart. A NATS that flushes every write, and loses nothing in any future below, then [seems to lose 4 to 17 of 4,670 confirmed writes](results/nats-careless.json) in every future with a power cut, and has no leader any more in the future without one. blackout detects this and rejects the run: in 4 of 12 directions a machine held a packet that its sender had not sent.

**Servers that go on together.** Forks wake up one after another. A server that is awake first hears nothing of the others, and after a second or two it elects a new leader, which no power cut had asked for. So blackout's agent looks every 5 milliseconds whether its machine has gone on from a snapshot. If so, it holds the database still, with every process that belongs to it. When all servers that kept their power are awake and have heard from each other, all of them go on together. In the runs below a server had had at most 12.7 s (a Kafka broker, with its many threads; 0.4 s in the middle) of processor time by itself when it stood still, summed over all its threads, and was held for up to 15.8 s.

**Why not a guest service?** virtax can tell a guest service before a capture and after a start from a point. blackout does without, because guest services belong to the whole cluster: they are set in cluster.toml, and `up` then restarts each control node and updates each worker in turn. blackout needs only an API key. So its agent goes in with `exec` and `fs`, and notices a fork by looking every 5 milliseconds.

**Connections that survive the fork.** In a virtax cluster [no two machines have the same address](https://docs.virtax.dev/concepts/networks#addresses). Forks that live side by side need new ones, and that would end every TCP connection the frozen programs hold. blackout puts a small overlay in each machine ([`agent/overlay.go`](agent/overlay.go), a TUN device over UDP), which also numbers the packets for the check. The programs keep the addresses they had, and only the map from overlay address to virtax address changes. The machines draw that map themselves: each says hello to its whole network, and a fork does so the moment it sees that it has a new address. [A live test](tests/live_connections.py) asks the kernels: with NATS [all 26 sockets](results/nats-connections.txt) of its connections were open in the forks ten seconds later, with traffic in both directions. None had been reset, and no new one opened.

**A client that belongs to the moment.** It keeps the list of confirmed writes in memory and is forked with it, so each future is judged by exactly what the client knew at the cut. A write without an answer counts as unknown, never as lost.

**A cluster that has to become well again.** Servers that lost power come back when they have booted, while the others go on. After that, in this order:

1. The cluster answers a read within 60 seconds, or within the time its case allows.
2. Every confirmed write is there. One that is missing counts as lost only after 10 seconds of full reads without it.
3. The cluster takes a new write.
4. Every server, asked by itself, comes to hold what the cluster holds within 60 seconds. This finds a server that looks well and is not.

**Why it went wrong.** A cut that loses something is taken apart on the spot. blackout reads the files of every server that lost power twice: in a fork of it, where the kernel still holds everything that was written, and on a copy of its disk. What differs had been written and not flushed. Then it runs the same future once more, on the disks that the servers would have left behind if all of that had been flushed when the power went. If the loss is still there, no flush would have helped, and the fault is somewhere else. If it is gone, a flush was missing, and blackout looks for the file. It runs the same future again and again, each time with a flush of other files, until it has the fewest that are enough. The [table of databases](#what-it-says-about-databases) shows what it found.

**A cut while Linux writes.** What a program does not flush, Linux writes out by itself, later and in an order of its own. A power cut in the middle of that leaves one file new and another one old. With `--halfway` blackout tries that too. It has the files that were not flushed written out one after another, once from the first to the last and once from the last to the first, and tries every power cut again after each step. So for every two files there is a disk on which the first is new and the second is old, and one on which it is the other way round. A database that needs one of them to be there before the other, and never said so to Linux, is found out by one of the two. With NATS as it comes, [a cut during that writing](results/nats-default-halfway.json) lost every write 5 of 13 times: each time neither the stream's Raft log nor its message file was on the disk yet. [All runs with `--halfway`](results/README.md#a-cut-while-linux-writes).

**A second cut, while it recovers from the first.** A cluster is weakest then: a server that came back is still catching up, and only the others hold what it lacks. With `--then 3` blackout captures each future once more, 3 seconds after its power came back and with the client writing on, and tries every cut from there. For three servers that makes 56 futures. `XKK-KXX` is the one in which n1 loses power, and n2 and n3 lose it when n1 is back. [One run](results/etcd-second-cut.json) tried all 56 with etcd, and nothing was lost.

**A moment to go back to.** A failure that showed up once is not gone. `--hold` leaves the frozen moments in the cluster when the run ends, and `--again` goes back to them as often as you like, with the same memory and the same disks. With `--add`, the servers that lost power come back with another build: the fix, on the very disk that the old build left behind.

**A hunt for it.** Some faults need a rare instant. `--hunt 40` freezes the running cluster up to forty times and runs the futures of each moment. Moments in which all goes well are forgotten. It stops at the first one in which something goes wrong, and that one stays in the cluster to go back to:

```sh
blackout run cases/etcd-3.5.1-plain.toml --hunt 40 --only XXX --out found.json
blackout run cases/etcd-3.5.1-plain.toml --again found.json --times 3
```

These two lines catch a fault that etcd's makers know. In March 2022 they [stopped recommending 3.5.0 to 3.5.2 for production](https://groups.google.com/a/kubernetes.io/g/dev/c/B7gJs88XtQc/m/rSgNOzV2BwAJ), because after a crash "occasionally some committed transactions are not reflected on all the members". [The hunt](results/etcd-3.5.1-hunt.json) met it at moment 4: n1 came back and never got one confirmed write, although it got the new ones. [Going back to that moment](results/etcd-3.5.1-again.json) showed the same 3 of 3 times, and blackout found every file on the disk: no flush was missing. With the `etcd` program of 3.5.4, a later release of the same line, in the same image, [nothing was lost at 10 moments](results/etcd-3.5.4.json).

| virtax gives | blackout uses it for |
|---|---|
| point (memory and disk of one instant) | both futures of a server, from one capture, and a moment to go back to |
| pause, then capture while paused | one instant for the whole cluster, in the middle of whatever its processors do |
| copy-on-write memory and disks | many futures of a cluster on a small server |
| a copy of a disk that a machine is using | the disk of one fork after each file that it flushes |
| a disk that another machine can read | what a server had left on its disk, against what it had in memory |
| a fork can be captured like any machine | the second power cut |
| points in a pool that all workers share | a server that lost power boots on any worker |
| networks, with `egress` off | no future can reach another, or anything else |
| `exec` and `fs` inside machines | adding the agent to an image that has no shell |

Four things virtax does not do yet would help a tool like this: say when a capture was taken, and not only when it is stored; capture several machines at one instant; start a fork paused, without holding the source's processes still first; and let forks of one machine live side by side with the address of their source. Without the first, blackout keeps a cluster still for longer than it would have to. The other three it does itself.

## What it found in virtax

blackout leans on virtax's points, forks, disks and networks all day long, and it takes the power of whole workers in [a live test](tests/live_worker.py). So it meets the faults of the platform too. We reported seven in 0.1.19, each with the steps to repeat it. On the same day Virtax's maintainer confirmed six of them, and began to reproduce the seventh. In the evening 0.1.20 came out, and the maintainer wrote that five of the repairs are in it. On 0.1.20 our own steps show four of them repaired. A forced stop of #1992 still does not end. The repair of #2009 and #2017 is planned for the release after it.

| Report | What was wrong | What became of it |
|---|---|---|
| [#1991](https://github.com/boxd-sh/virtax/issues/1991), with a repair | Two writes that wait for room in the pool wake each other without a pause. Two of them cost 134 to 230% of a CPU, eight 374% | Confirmed, and repaired in 0.1.20 "as you proposed" |
| [#2004](https://github.com/boxd-sh/virtax/issues/2004), with a repair | When most of the control nodes go down while changes are coming in, the leader that is left gives no answer to any change until a majority is back. The documentation says that it refuses them | Confirmed, and repaired in 0.1.20 "as you proposed": the same steps now end with a refusal. One case is left for the release after it |
| [#1992](https://github.com/boxd-sh/virtax/issues/1992) | A machine whose writes wait for room in the pool does not stop, not even with `--force` | Confirmed, and repaired for `--force`, says the maintainer: "This is released in 0.1.20". On our one-server cluster of 0.1.20, the same steps from an empty pool still end in a forced stop that has not ended after 60 seconds, 5 of 5 times, and the machine and its disk cannot be removed. An ordinary stop is left for a later release |
| [#1998](https://github.com/boxd-sh/virtax/issues/1998) | In the Python SDK's `AsyncClient`, `end()` raises an error when the command is already over, and its output and exit code are lost | Confirmed, and repaired in 0.1.20, also in the TypeScript SDK: the same steps now give both |
| [#1982](https://github.com/boxd-sh/virtax/issues/1982) | A machine ends at once when its image names a working folder that is in no layer, as the image of etcd does, and nothing says how its command ended | "Both points are right." Since 0.1.20 the folder is made, and etcd's image runs as it is. How a command ended is to be reported from the release after it on |
| [#2009](https://github.com/boxd-sh/virtax/issues/2009), with a repair | After a power loss, a worker trusts its own half-written disks more than the pool | "Confirmed, all three causes". Their own repair is planned, and covers a case that ours leaves open |
| [#2017](https://github.com/boxd-sh/virtax/issues/2017), with a repair | A capture that is accepted while a worker's storage server restarts gets the wrong disk, or takes the machine's disk away | They are reproducing it, and plan a repair "along the lines you describe" |

The last two lose data:

- **After a power loss of a worker (#2009).** A flush returns once the worker has the write, and the pool usually has it half a minute before the worker's own disk does. When the worker comes back, it reads its own copy all the same. A disk that is whole in the pool, such as the one of a ready point, reads as zeros there for good. A machine that goes on there loses what it had flushed in about the last half minute (in the report, a machine that flushed a line every second had flushed 43, and 18 were left), and it can't be moved away. An etcd cluster with two servers on such a worker [lost 497 and 343 confirmed writes](#when-a-virtax-worker-fails) in two hard resets of that worker (a VM, reset with sysrq b), and none in two more with our repair. Our repair leaves one case open, a layer that was frozen just before the power loss, which the maintainer's own repair covers.
- **After a restart of a worker's storage server (#2017).** Machines keep running meanwhile, and their disks wait for it. A capture that is asked for in that time ends in a point that says it is ready, but the last flushed writes are not on its disk: 16 to 368 of them in five of five tries, and none with our repair. If two captures are asked for, the machine itself never gets its disk back.

[`patches/`](patches) has our four repairs, each with its tests, the commit it goes on and how to run them. Each passes virtax's own tests and comes with new ones that fail without it.

### Its control nodes

Virtax keeps the state of a cluster on its control nodes, in a log that more than half of them must have. That is a replicated database like any other. [`cases/virtax-control.toml`](cases/virtax-control.toml) runs three control nodes in machines of their own. The client makes networks through the API that `vx` uses, and remembers which ones were confirmed. On virtax 0.1.20 they lost nothing and became well again in every future: 32 at four moments, 32 more on two workers with all futures alive at once, 11 with a second cut while a node was behind, 16 with two leaders, and 18 while the leader waited for an answer of one node ([the table](results/README.md#virtaxs-control-nodes)).

The control nodes of 0.1.18, frozen while the leader waits for an answer of n1, show [#1903](https://github.com/boxd-sh/virtax/issues/1903), which another entry found and 0.1.19 repairs: after a power cut at n1, n1 came back, looked well and got no more changes, 1 of 6 times. With everything flushed first, it did so again 2 of 3 times, so a missing flush was not the reason: the fault is in the memory of the leader, a node that kept its power. The leader goes on waiting, on a connection that the node does not know any more. Going back to one held moment with each of the two releases [shows the fault and its repair](results/README.md#the-same-moment-with-two-releases) on the very same memory and disks.

Virtax has [a power-cut test of its own](https://github.com/boxd-sh/virtax/tree/main/cluster/examples/powercut), which replays the disk writes of one node's store up to any point. That is finer than what blackout does to a disk. blackout asks what the cluster does then.

## What it says about databases

The first rows have known answers. That is their use: a tool like this has to find them. NATS says that it [flushes every two minutes](https://docs.nats.io/reference/config/jetstream), and Kafka [recommends to leave flushing to the kernel](https://kafka.apache.org/44/operations/hardware-and-os/#application-vs-os-flush-management) and to rely on the copies. One etcd has its flush turned off on purpose. The client writes about 80 records a second. All rows ran on virtax 0.1.20. [More runs](results/README.md), with the command behind each file, are beside the files.

| What ran | Futures | What the power cuts did | What had to be flushed | |
|---|---|---|---|---|
| NATS 2.12.15 with JetStream, as it comes | 8 at each of 3 moments | **All three servers at once: 2,256 of 4,912, 228 of 5,612 and 1,315 of 6,278 writes gone**, the last 28, 3 and 21 seconds. **n1 and n3, at the second moment: the same 228 gone.** n2, which kept running, held them, and the two others went on without them. Any other one or two: nothing | The Raft log of the stream alone, `$SYS/_js_/S-R3F-60t5gKKH/msgs/1.blk` | [file](results/nats-default.json) |
| The same with n3 cut off from the others for 15 seconds before each freeze | 8 at each of 2 moments, 3 times each | **n1 and n2, 6 of 6 times: 232 or 816 of 5,712 writes gone at one moment, 252 of 7,602 at the other. n1 and n3, 1 of 6 times: 252.** Any one, and n2 and n3: nothing | The same, `$SYS/_js_/S-R3F-ZjN3V44d/msgs/1.blk` | [file](results/nats-one-behind.json) |
| Kafka 4.4.0 as it comes, with `acks=all` and `min.insync.replicas=2` | 8 at each of 3 moments | **All three at once: 60 of 4,628, 1,183 of 6,652 and 2,203 of 9,364 writes gone**, the last 1, 23 and 29 seconds. Any one or two: nothing | `ledger-0/00000000000000000000.log` | [file](results/kafka.json) |
| The same with a flush after every message | 8 at each of 2 moments | Nothing lost, all well again | | [file](results/kafka-flush-always.json) |
| InfluxDB 3.12.4 Core, one server, with its data in files and `--wal-flush-interval 100ms` | 2 at each of 3 moments, twice | **Every power cut: 1,296 of 2,432, 1,442 of 2,802 and 1,370 of 3,158 writes gone**, the last 32 to 39 seconds. After it the server ends itself at every new write, which is [a known fault](https://github.com/influxdata/influxdb/issues/26970) | Every new file of its write-ahead log, `wal/*.wal` | [file](results/influxdb3.json) |
| etcd 3.6.6 with `--unsafe-no-fsync` | 8 at one moment, 3 times each | **A server that loses power is broken every time: it ends itself at each start. When n1 and n3, or all three, lose power, the cluster does not answer any more** | Its write-ahead log, `member/wal/0000000000000000-0000000000000000.wal` | [file](results/etcd-no-fsync.json) |
| etcd 3.6.6, with `--no-writeback` | 8 at each of 3 moments | Nothing lost, all well again | | [file](results/etcd.json) |
| The same with a second cut, 3 seconds after the power came back | 56 at one moment | Nothing lost, all well again | | [file](results/etcd-second-cut.json) |
| NATS with `sync_interval: always` and `--no-writeback` | 8 at one moment | Nothing lost, all well again | | [file](results/nats-sync-always-no-writeback.json) |
| rqlite 10.10.2, with `--no-writeback` | 8 at each of 2 moments | Nothing lost, all well again | | [file](results/rqlite.json) |
| Qdrant 1.21.0 on three servers, with `--no-writeback` | 5 at each of 5 moments: no cut, any one, and all three | Nothing lost. **Once, after all three lost power, n3 held 2 writes that the cluster does not, also with everything flushed first** | | [file](results/qdrant-three.json) |
| SurrealDB 4.1.5, one server, with `--no-writeback` | 2 at each of 3 moments | Nothing lost, all well again | | [file](results/surrealdb.json) |
| Consul 2.1.1, frozen 3 seconds after its first writes | 8 at one moment | **A server that loses power does not start again. When two or three lose power, the cluster does not answer any more** | `node-id` | [file](results/consul-first-seconds.json) |
| Consul's main branch, built with [one line repaired](results/consul-node-id.diff), frozen like that | 8 at one moment | Nothing lost, all well again | | [file](results/consul-mine.json) |

Consul flushes its data. But a file called `node-id` it writes only once, at its first start, and never flushes. If the power goes before Linux has written the file out, it is there and empty, and Consul ends itself at each start: `NodeID in /consul/data/node-id is invalid: uuid string is wrong length`. blackout names the file by itself: with only `node-id` flushed first, the server came back 3 of 3 times. That concerns a server whose power goes in about the first half minute of its life. It is not our doing: [the same happens](results/consul-plain.txt) on an ordinary virtual machine, without virtax and without blackout. Somebody [reported the empty file in 2017](https://github.com/hashicorp/consul/issues/3489), after a forced restart, and the report is still open. The cause and [the one line that repairs it](results/consul-node-id.diff) are new. A Consul built with it came back well 3 of 3 times on that ordinary machine, and in all eight futures of a cluster.

## When a virtax worker fails

A flush inside a machine returns once the worker has the write, and [a worker that loses power without warning can lose what it had not pushed to the pool](https://docs.virtax.dev/internals/storage). [`tests/live_worker.py`](tests/live_worker.py) looks at what that means: it takes the power of a worker away while a cluster writes, and the same client judges the cluster when the worker is back. The worker is a VM, and the power cut is a hard reset of it (sysrq b), which writes nothing out. Here two of three etcd servers ran on that worker. etcd flushes every write.

| What ran | What the power cut did | |
|---|---|---|
| etcd 3.6.6 on virtax 0.1.19 | **497 of 2,612 writes gone**, the last 6 seconds. n2 and n3 came back with older disks and elected a leader. n1, which had everything, never agreed with them again | [file](results/real-cuts/etcd-1.json) |
| The same, once more | **343 of 2,600 writes gone**, the last 4 seconds, and the rest as before | [file](results/real-cuts/etcd-2.json) |
| The same with our repair of the workers' storage server ([#2009](https://github.com/boxd-sh/virtax/issues/2009)) | Nothing lost, all well again | [file](results/real-cuts/etcd-repaired-1.json) |
| With the repair, once more | Nothing lost, all well again | [file](results/real-cuts/etcd-repaired-2.json) |
| On virtax 0.1.19 with n2 alone on that worker | Nothing lost, all well again | [file](results/real-cuts/etcd-n2-alone.json) |

The writes were not lost, only not looked for: the pool had them. A recorder on the same worker flushes one number after another, about 170 times a second. On virtax 0.1.19 its disk came back 3.4 and 1.7 seconds old. With the repair it missed nothing in one run, and in the other the last number, which had not reached the pool yet. A disk that is written less often comes back older.

`--disks-back 5` plays this without taking a worker away: each server that loses power gets its disk from 5 seconds before the freeze (**B** instead of X). With etcd, all three at once lost 440 of 5,092 writes, and n2 or n3 alone did not start again. Two at a time, 5 times each, lost 466 writes once, and as after the real power cut, the two older servers elected a leader and the third, which had everything, never agreed with them again ([both runs](results/README.md#disks-from-5-seconds-before)). A server whose disk was 5 seconds back in time ended itself at every start: `tocommit(5101) is out of range [lastIndex(4661)]. Was the raft log corrupted, truncated, or lost?` So after a worker has lost its power without warning, an etcd server that ran on it should not simply be started again. It should be removed from its cluster and join it as a new one.

## Options

`quickstart.sh` does these steps by itself:

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e . && ./build.sh
blackout run cases/nats-default.toml --parallel 8
```

They need Python 3.11 or later and Go 1.26 or later. `build.sh` also runs all tests. They need no virtax: [whole runs](tests/test_run.py) go against a model of it. The quickest case is `cases/influxdb3.toml`: one server, two futures. Runs are small, because forks share the memory and the disks of their point: three control nodes of virtax and their client, one future at a time, took about 1 GB of the server's memory.

| Option | What it does |
|---|---|
| `--only XXK,XXX` | only these futures; `XXK@2` is that future of the second moment |
| `--moments 5` | freezes the same running cluster five times, and runs every future of each moment |
| `--times 3` | runs each future more than once: the same cut can end in more than one way |
| `--parallel 4` | more futures alive at the same time. They share the workers, so leave it at 1 when the fault depends on time-outs |
| `--no-writeback` | the servers' kernels write nothing to disk by themselves. Linux does that after half a minute, which can hide that a flush is missing |
| `--halfway` | cuts the power also while Linux is halfway through writing out what was not flushed, one file after another and in two opposite orders |
| `--disks-back 5` | a server that loses power also finds its disk as it was 5 seconds before |
| `--then 3` | the power goes a second time, 3 seconds after it came back |
| `--add /path/in/image=FILE` | tests another build of the database without another image |
| `--hold`, `--again` | keeps the frozen moments, and goes back to them |
| `--hunt 100` | freezes the running cluster up to a hundred times, until a future goes wrong, and keeps that moment |
| `--careless 1500` | freezes the machines one after another on purpose: blackout has to detect it and reject the run |
| `--keep` | leaves the futures running, to look inside with `vx machine exec` |

It exits with 0 when every future is well, 1 when something was lost or did not recover, and 2 when it could not judge every future or a frozen moment was not one instant. A stopped run removes what it made. After a crash, `blackout clean` lists what runs left in the cluster and asks before it removes it.

The cases that test virtax itself need its control plane as a file: `--add /usr/local/bin/virtax-control=FILE`. Take the one from a host where virtax is installed, or a build of your own, to see what a change does before it is released.

## Test your own cluster

Copy a file from [`cases/`](cases). It names an image, a command and the configuration files, and it can copy files from its own folder into the servers. Read a case from somebody else before you run it: it decides what runs in your cluster. If the database speaks HTTP, the case says how to write and read, and no code is needed:

```toml
write = 'POST /v3/kv/put {"key": "{record:base64}", "value": "MQ=="}'
read = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true}'
copy = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true, "serializable": true}'
```

`read` asks in the way that promises the most, `copy` asks one server what it holds by itself. A database with a protocol of its own needs a driver of four functions, as in [`agent/nats.go`](agent/nats.go) or [`agent/kafka.go`](agent/kafka.go): `setup`, `write`, `read` and `copyOf`.

## Where things are

| File | What it does |
|---|---|
| [`blackout/run.py`](blackout/run.py) | one run from the first boot to the verdict |
| [`blackout/lab.py`](blackout/lab.py) | everything blackout asks of virtax: machines, points, forks, networks, and whether a moment is one instant |
| [`blackout/report.py`](blackout/report.py) | what the answers mean, as a table and an exit code |
| [`agent/overlay.go`](agent/overlay.go) | the network that outlives a fork, with the number and the mark of every packet |
| [`blackout/why.py`](blackout/why.py) | why a cut did harm: the same one again and again, each time with other files flushed before it |
| [`blackout/halfway.py`](blackout/halfway.py) | the disks as they are while Linux writes files out |
| [`agent/files.go`](agent/files.go), [`blackout/files.py`](blackout/files.py) | what a server had written and its disk did not have |
| [`agent/load.go`](agent/load.go) | the client: writes, remembers what was confirmed, reads it back |
| [`agent/server.go`](agent/server.go) | keeps the database running, holds it still, says how it ended |
| [`tests/test_run.py`](tests/test_run.py) | whole runs against a model of a cluster that loses what it did not flush, without virtax |
| [`tests/live_freeze.py`](tests/live_freeze.py), [`live_connections.py`](tests/live_connections.py), [`live_worker.py`](tests/live_worker.py) | the measurements above, against a virtax cluster |
| [`patches/`](patches) | our repairs of virtax, with their tests |

## Limits

- **What a power cut means here:** memory is gone, and the disk keeps every write that the server's kernel had handed to it, flushed or not. So blackout finds what a database left in the kernel's cache. `--halfway` adds disks for which the kernel had written out some of the files, each of them in full. Writes that a drive tears or reorders are not found. `--disks-back` puts the whole disk back to an earlier state.
- **Servers that kept running see a pause.** They are held still until all forks of their future are awake: in the runs below from 1.7 to 3.9 s when one future ran at a time, and up to 15.8 s when several did. Then they go on together, but the clock of each went on meanwhile. A database whose leader lives by the clock may elect a new one, and a fault that ends with a new leader is then hidden. Every run prints the longest such pause. Forks wake up faster when little else goes on, so blackout starts the machines of one future at a time.
- **What had not been flushed** is read in forks that ran on for a few milliseconds before they were held still, so it can be a little too much. It counts in pieces of 4 KB, and files are left out when all of them together have more than 1 GB. The table says so then.
- One moment is one moment. Another one can end in another way, so use `--moments` and `--times`.
- When virtax runs out of room for disks, writes wait and the database waits with them. A future that goes wrong while a disk did nothing for more than 5 seconds counts as not judged, because that was not the database's fault.
- A fork's wall clock jumps to the present. A database that trusts the clock sees the pause.
- The runs above were made on workers that are virtual machines themselves, one or two of them ([the table of commands](results/README.md#the-command-behind-each-file) says which). They say nothing about the speed of virtax or of the databases.

## What is new

Everything in this repository was written for the virtax holiday hackathon, from 24 December 2026. It builds on the virtax Python SDK, the Go clients of NATS and Kafka (`nats.go`, `franz-go`), `golang.org/x/sys` and `google.golang.org/protobuf`.

Two other entries of this hackathon fork whole running clusters too. [Ramify](https://github.com/JahanzaibMohsin9/ramify) gives its forks random faults, power cuts among them, and finds out when a failure became certain and which of the faults did it. Ramify also keeps addresses with an overlay, checks its captures by packet numbers and tests virtax's control nodes. What blackout adds is the choice for each server between keeping and losing its power from one instant, the second cut, going back to a kept moment with a repaired build, and the search for the files that were not flushed. [Multiverse](https://github.com/rhedwan/Virtax) mirrors live traffic into a fork, and narrows a failure down to the network faults that it needs. blackout asks one question and leaves nothing of it to chance: when exactly these servers lose their power at this instant, is every write still there that the client had been told was safe? It tries every combination from the same instant, the second cut after each first one, and disks that are older, and the client's own list is the judge. When a write is gone, it shows which files had not been flushed, and proves it by taking the power at the same instant again with these files flushed.

Others have been near this before:

- [PACE](https://www.usenix.org/conference/osdi16/technical-sessions/presentation/alagappan) (OSDI 2016) asked eight systems nearly the same question: does the data survive when the replicas crash together? It records what a cluster writes, and works out the disk states that a crash can leave. That covers more states of the disks. In blackout the servers that did not crash go on too, with their memory.
- [Jepsen](https://jepsen.io) with [LazyFS](https://github.com/dsrhaslab/lazyfs) kills a database's process and drops what it had not flushed, one schedule at a time. [Its report on NATS 2.12.1](https://jepsen.io/analyses/nats-2.12.1) described in December 2025 what the table at the top shows, which is why we began with NATS. It also shows that losing one server can be enough when another is slow at the wrong time.
- [Antithesis](https://antithesis.com/blog/multiverse_debugging/) goes back to a moment and lets it go on in another way, with all servers as containers in one virtual machine of its own making. In blackout every server is a machine with its own kernel and its own disk. So one server can lose what its kernel had not written out, while the others go on from the same instant with their memory.
- Freezing machines so that no message is known before it is sent goes back to [Chandy and Lamport, 1985](https://lamport.azurewebsites.net/pubs/chandy.pdf).

## Licence

Apache-2.0
