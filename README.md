# blackout

**Freeze a database cluster once, then cut the power in every possible way.**

**[Cut the power yourself](https://swiftbotlabs.github.io/blackout/)**, in the browser, with nothing to install: choose which of three frozen servers lose their power, and see what that recorded run lost. There is a real run behind each of the 24 choices. Below them are 40 recorded power cuts of a whole virtax worker with two of three etcd servers on it, and what each cost etcd.

blackout stops a running database cluster, and the client that writes to it, at one instant. From that same instant it runs every combination of servers losing power, with the real database, each server in a virtual machine of its own, and asks each time whether every write that had been confirmed is still there. When some are gone, it finds out which file had not been flushed. It is built on [virtax](https://github.com/boxd-sh/virtax), whose points keep a machine's memory and its disk.

### Nine faults reported, eight repaired

Virtax has repaired all seven that we reported to it. On the hardest one its maintainer [wrote](https://github.com/boxd-sh/virtax/issues/2726#issuecomment-8142603455): "Confirmed, on 0.1.24 and on `main`, and your reading of the cause is right."

On 2 January we ran the steps of all seven virtax reports again on 0.1.30 as released, on new clusters: **[all seven hold](results/reruns/0.1.30.md)** — as they did [on 0.1.28 on 31 December](results/reruns/0.1.28.md).

| Fault | Report | Repaired in | Our steps on 0.1.30 |
|---|---|---|---|
| A worker that lost power trusts its own half-written disks. **etcd lost 497 of 2,612 confirmed writes** | [#2009](https://github.com/boxd-sh/virtax/issues/2009) | [0.1.21](https://github.com/boxd-sh/virtax/releases/tag/v0.1.21) | 9 power cuts under etcd, every confirmed write kept |
| A point taken while a storage server restarts lacks the last flushed writes | [#2017](https://github.com/boxd-sh/virtax/issues/2017) | [0.1.21](https://github.com/boxd-sh/virtax/releases/tag/v0.1.21) | 13 runs, nothing missing in any point |
| A machine whose writes wait for room in the pool can't be stopped, not even by force | [#1992](https://github.com/boxd-sh/virtax/issues/1992), and [#2726](https://github.com/boxd-sh/virtax/issues/2726) when 0.1.20 had not cured it | [0.1.26](https://github.com/boxd-sh/virtax/releases/tag/v0.1.26) | 6 forced stops, over in 0.7 to 1.9 seconds |
| Writes that wait for room keep the processors busy, eight of them 374% of a CPU | [#1991](https://github.com/boxd-sh/virtax/issues/1991) | [0.1.20](https://github.com/boxd-sh/virtax/releases/tag/v0.1.20) | eight need 1.5 to 3.1% |
| With most control nodes down, a change gets no answer | [#2004](https://github.com/boxd-sh/virtax/issues/2004) | [0.1.20](https://github.com/boxd-sh/virtax/releases/tag/v0.1.20) | refused after 9 seconds, 3 of 3 times |
| What a short command said gets lost in the Python SDK | [#1998](https://github.com/boxd-sh/virtax/issues/1998) | [0.1.20](https://github.com/boxd-sh/virtax/releases/tag/v0.1.20) | complete, 125 of 125 times |
| A machine ends at once, and nothing says why | [#1982](https://github.com/boxd-sh/virtax/issues/1982) | [0.1.20](https://github.com/boxd-sh/virtax/releases/tag/v0.1.20) and [0.1.21](https://github.com/boxd-sh/virtax/releases/tag/v0.1.21) | it runs, and `vx machine get` says how it ended |
| **immudb 1.12.5:** a new server that loses power in its first half minute does not start again | [#2190](https://github.com/codenotary/immudb/issues/2190) | [merged](https://github.com/codenotary/immudb/commit/1e992ce) on 27 December, another contributor's repair | not a virtax fault. [Gone with our own repair](results/immudb-repaired.json). Theirs we have not run |
| **Dgraph 25.5.2,** `--survive filesystem`: a power loss soon after a snapshot, and it does not start again | [#9932](https://github.com/dgraph-io/dgraph/issues/9932) | no answer by 31 December | not a virtax fault. [Gone with our own repair](results/dgraph/whole-machines.txt) |

The seven in virtax came up while we built and ran blackout. The two in databases did not begin with it: we suspected both from reading the code, and showed them on plain virtual machines first. Then blackout met immudb's by itself on five of five new servers, and named the file. It had no part in Dgraph's.

### Try it

**Run it live, with one command,** on your own virtax cluster. [One server](https://docs.virtax.dev/setup/install/one-server) is enough. After about eight minutes you have the losses and the file to blame, [as in this run on virtax 0.1.30](results/reruns/quickstart-0.1.30.txt):

```sh
git clone https://github.com/swiftbotlabs/blackout && cd blackout
export VIRTAX_API=... VIRTAX_API_KEY=...
./quickstart.sh
```

Two counts of confirmed writes stand in such a log, and they differ on purpose: the freeze line counts what the database had confirmed to the client when the freeze was asked for, and each future below it counts the writes confirmed at the frozen instant it starts from. The writers keep going in between, so the later numbers are a few writes higher, and the judgement uses those. The same command ran twice on 0.1.30: [7:19 minutes](results/reruns/quickstart-0.1.30.txt) and [8:19 minutes](results/reruns/quickstart-0.1.30-first.txt) from a clean copy, losing 2,228 of 4,908 and 2,204 of 4,932 confirmed writes when all three NATS servers lost their power.

| At a glance | |
|---|---|
| What loses its power | Any of the servers, in every combination: with three servers, eight futures from one frozen instant. A server that loses its power boots again from a copy of its disk alone. Beside that, 40 [power cuts of a whole virtax worker](#when-a-virtax-worker-fails) with two of three etcd servers on it |
| What is counted | Every write that the database had confirmed before that instant. NATS as it comes: [2,148 of 4,864](results/nats-one-moment.json) gone when all three servers lose their power, none in the other seven futures |
| What comes out | The file whose flush was missing, found by cutting again with that file flushed first |
| New faults reported | Nine: [seven in virtax](#what-it-found-in-virtax), one [in immudb](https://github.com/codenotary/immudb/issues/2190), one [in Dgraph](https://github.com/dgraph-io/dgraph/issues/9932) |
| What the makers did | virtax repaired all seven, [and all seven hold on 0.1.30](results/reruns/0.1.30.md). immudb [merged a repair](https://github.com/codenotary/immudb/commit/1e992ce) by another contributor. Dgraph has not answered yet |
| Try it | [In the browser](https://swiftbotlabs.github.io/blackout/), with nothing to install. With a virtax cluster: `./quickstart.sh`, about 8 minutes, [last run on 0.1.30](results/reruns/quickstart-0.1.30.txt). On a server that you throw away afterwards: `throwaway/run.sh --throwaway`, with [the log of our own run on our own machine](results/throwaway/README.md) |

### The seven in virtax, in words

**In virtax 0.1.19:** seven faults, each reported with the steps to repeat it, five of them with a repair and its test. Virtax has shipped fixes for all seven. On 2 January we ran all the steps on 0.1.30: [all seven hold](results/reruns/0.1.30.md), and on 31 December on [0.1.28](results/reruns/0.1.28.md). Before that we ran them on 0.1.22, and on 27 December on 0.1.23, before GitHub had a release of it. Those two showed the same:

- **Six held.** The heaviest was [#2009](https://github.com/boxd-sh/virtax/issues/2009): a worker that came back from a power loss trusted its own half-written disks more than the pool, and an etcd cluster on it [lost 497 of 2,612 confirmed writes](#when-a-virtax-worker-fails).
- **One did not, until 0.1.26:** [#1992](https://github.com/boxd-sh/virtax/issues/1992). When a machine's writes wait for room in the pool, a forced stop of it still hung, 6 of 6 times [on 0.1.22](results/reruns/0.1.22.md) and 6 of 6 [on 0.1.23](results/reruns/0.1.23.md), until room comes or `virtax-storage` is restarted. With [a small change of ours](patches/1992-forced-stop-0.1.22.diff) the stop is over in 0.4 to 1.3 seconds, 12 of 12 times. Another entrant met the fault on 0.1.22 too, [without looking for it](#seen-by-somebody-else). [On 0.1.24](results/reruns/0.1.24.md) and [on 0.1.25](results/reruns/0.1.25.md) it still hung, 6 of 6 times each. On 28 December the maintainer [answered](https://github.com/boxd-sh/virtax/issues/2726#issuecomment-8142603455): "Confirmed, on 0.1.24 and on `main`, and your reading of the cause is right." The same day they merged a fix of their own, with their own tests ([#2729](https://github.com/boxd-sh/virtax/pull/2729)). It came out on 29 December in 0.1.26, and we ran it there: the same stops are [over in 0.6 to 1.3 seconds, 6 of 6 times](results/reruns/0.1.26.md), and [in 0.5 to 1.4 seconds on 0.1.28](results/reruns/0.1.28.md).
- **A limit is left** that [virtax documents](https://docs.virtax.dev/internals/storage): a worker that loses power without warning can lose what it had not yet pushed to the pool. In our runs that was [the last 10 milliseconds at most](#when-a-virtax-worker-fails). It cost etcd one confirmed write in one of nine such power cuts on 0.1.21, and none in nine each on 0.1.22, 0.1.23, 0.1.28 and 0.1.30.

[All seven, and what became of each](#what-it-found-in-virtax). [Our repairs](patches).

**In databases:** most of the losses that blackout shows below were known, which is how we checked it. Beside them we found two faults whose causes were in no report that we could find. We reported both on 27 December, each with a repair. For the first, immudb's reviewer approved another contributor's repair the same day. For the second, nobody had answered by then:

- **[immudb 1.12.5](#immudb-does-not-start-again):** a server that loses its power in the first half minute of its life does not start again. We suspected it from the code and showed it on plain virtual machines. Then blackout met it in every power cut on five new servers, frozen 3 seconds after their first writes, and named the one file that had not been flushed. [The report](https://github.com/codenotary/immudb/issues/2190). Another contributor wrote [a repair for it](https://github.com/codenotary/immudb/pull/2191), which is not our patch. On 27 December immudb tested it and [merged it](https://github.com/codenotary/immudb/commit/1e992ce).
- **[Dgraph 25.5.2](#dgraph-does-not-start-again)** with the option that is there to survive a power loss: when the power goes soon after a snapshot, and nothing had been written for a minute before it, the server does not start again. blackout has no part in this one: we found it in the same reading of the code, and showed it on whole machines. [The report](https://github.com/dgraph-io/dgraph/issues/9932).

In neither case was a confirmed write lost in our runs. The server stays down until somebody repairs its files by hand.

The same question without blackout and without virtax, asked of ten widely used databases on plain virtual machines from 27 to 29 December, found one more file like immudb's: Neo4j's `server_id` is written once, at the first start, and not flushed, so a new server that loses its power within seconds does not start again. No confirmed write was lost there either. [The report](https://github.com/neo4j/neo4j/issues/14137), with a repair that worked in our runs.

### blackout and Ramify

[Ramify](https://github.com/JahanzaibMohsin9/ramify) is the entry of this hackathon that is nearest to ours. It asks a wide question, blackout a narrow one:

| | Ramify, as its README says on 28 December | blackout |
|---|---|---|
| The question | What can go wrong in this cluster, and when did it become certain? | These servers lose their power at this instant: is every confirmed write still there? |
| Faults | Kills, power cuts, partitions, bad networks, stalls, wrong clocks, drawn at random | Power cuts only, but every combination of servers from one instant, and a second cut after each first one |
| When something breaks | The moment, the faults and the messages that did it | The file whose flush was missing, proven by cutting again with it flushed |
| New faults reported | Three: two in virtax, one in rqlite, all fixed | Nine: seven in virtax, one in immudb, one in Dgraph. All in virtax are repaired. immudb is repaired, Dgraph has not answered yet |
| Without a server of your own | Its workflow on GitHub proves it from nothing | Recorded runs [in the browser](https://swiftbotlabs.github.io/blackout/), and [the log of our own run](results/throwaway/README.md) |

To search for trouble that nobody has thought of, take Ramify. To know what a power cut costs, and why, take blackout.

This is what a run looks like, with NATS as it comes:

```console
$ blackout run cases/nats-default.toml
nats-default  (3 servers, docker.io/library/nats:2.12.15-alpine)
  frozen after 4864 acknowledged writes
  KKK  no power cut                kept all 4864
  XKK  power cut at n1             kept all 4864
  KXK  power cut at n2             kept all 4864
  KKX  power cut at n3             kept all 4864
  XXK  power cut at n1 and n2      kept all 4864
  XKX  power cut at n1 and n3      kept all 4864
  KXX  power cut at n2 and n3      kept all 4864
  XXX  power cut at n1, n2 and n3  LOST 2148 of 4864 acknowledged writes, back to 26.8 s before the cut
  one instant: in 12 directions between machines, all that had been received had been sent
  servers that kept running were held still until all were awake, for at most 3.5 s, and had had at most 16 ms of processor time before that
  smallest cuts that lose data: n1, n2 and n3
  written and not flushed yet when the power went at n1, n2 and n3:
    265 to 273 KB of 597 KB  /data/jetstream/$SYS/_js_/S-R3F-hx0JKPCu/msgs/1.blk
    108 to 112 KB of 243 KB  /data/jetstream/$G/streams/LEDGER/msgs/1.blk
    all 52 bytes  /data/jetstream/$SYS/_js_/_meta_/msgs/index.db  at n1
    0 to 30 bytes in 1 more file
  the same cut again, with all of that flushed first: kept all 4864. A flush was missing
  with only this file flushed first: kept all, 3 of 3 times
    /data/jetstream/$SYS/_js_/S-R3F-hx0JKPCu/msgs/1.blk
```

K keeps running, X loses power. All eight lines start from the same frozen moment of the same running cluster. Then blackout cut the power at that instant again and again, each time with other files flushed first. The one that matters is the Raft log of the stream. ([Everything this run recorded](results/nats-one-moment.json), and [the film](https://youtu.be/_j6p_LVL0Ns), 2:55 long, shows it.)

The page shows another run, of the evening before, which is also the first NATS row in the tables further down. Each run has a cluster of its own and is frozen at other moments, so it loses other writes. Both ran on virtax 0.1.20, and the losses are those of NATS: with one file of NATS flushed first nothing was lost, and it loses writes in the same way on [0.1.22](results/reruns/quickstart-0.1.22.txt), [0.1.23](results/reruns/quickstart-0.1.23.txt) and [0.1.26](results/reruns/quickstart-0.1.26.txt):

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| NATS 2.12.15, 24 December: the page | 8 at each of 3 moments | **All three servers at once: 2,256 of 4,912, 228 of 5,612 and 1,315 of 6,278 writes gone. n1 and n3, at the second moment: the same 228 gone.** | [file](results/nats-default.json) |
| NATS 2.12.15, 25 December: above, and the film | 8 at one moment | **All three servers at once: 2,148 of 4,864 writes gone.** | [file](results/nats-one-moment.json) |

**Look at it without a cluster.** This took [11 seconds](results/look-without-cluster.txt) from a clean copy, and needs Python 3.11. The first command prints a saved run as the tool printed it, with every future and the file to blame. The second runs our Python tests, in which [whole runs](tests/test_run.py) go against a model of virtax:

```sh
git clone https://github.com/swiftbotlabs/blackout && cd blackout
python3 -m venv .venv && . .venv/bin/activate && pip install -e .
blackout show results/nats-default.json
python -m unittest discover -s tests
```

**From each claim to its code and to what it printed:**

| What we say | The code | What it printed |
|---|---|---|
| The whole cluster is frozen at one instant, and every run checks that | [`lab.py`](blackout/lab.py): `freeze`, `crossings`, `check` | [96 of 96 freezes](results/README.md#how-long-a-freeze-takes), and [a careless freeze that is rejected](results/nats-careless.json) |
| Every combination of power cuts starts from that instant | [`run.py`](blackout/run.py), [`lab.py`](blackout/lab.py): `fork`, `boot_again` | [eight futures at each of three moments](results/nats-default.json) |
| It names the file whose flush was missing | [`why.py`](blackout/why.py), [`files.go`](agent/files.go) | [one file is enough, 3 of 3 times](results/nats-one-moment.json) |
| Connections survive the fork | [`overlay.go`](agent/overlay.go) | [all 26 sockets](results/nats-connections.txt) |
| etcd lost 497 of 2,612 confirmed writes on a virtax worker that lost power | [`live_worker.py`](tests/live_worker.py), [our repair](patches/2009-worker-power-loss.diff) | [without the repair](results/real-cuts/etcd-1.json), [with it](results/real-cuts/etcd-repaired-1.json) |
| All of our seven reports are repaired on 0.1.30 | [the steps are in each report](#what-it-found-in-virtax), [our change for #1992](patches/1992-forced-stop-0.1.22.diff) | [all seven on 0.1.30](results/reruns/0.1.30.md), [all seven on 0.1.28](results/reruns/0.1.28.md), [#1992 on 0.1.26](results/reruns/0.1.26.md), [all seven on 0.1.23](results/reruns/0.1.23.md), [on 0.1.22](results/reruns/0.1.22.md) and [on 0.1.21](results/reruns/README.md) |
| Two of three NATS servers are enough to lose writes | [`nats-default.toml`](cases/nats-default.toml) | [228 of 5,612](results/nats-default.json) |
| A new immudb server does not start again after a power loss soon after its first start | [`immudb-first-seconds.toml`](cases/immudb-first-seconds.toml), [our repair](patches/immudb-identifier.diff) | [without the repair](results/immudb-first-seconds.json), [with it](results/immudb-repaired.json), and [on whole machines](results/immudb/whole-machines.txt) |
| Dgraph does not start again after a power loss soon after a snapshot that followed a quiet minute | [the steps](results/dgraph/cut.sh), [our repair](patches/dgraph-snapshot.diff) | [5 of 5 machines, four controls, and six earlier tries that went well](results/dgraph/whole-machines.txt) |
| A new Consul server does not start again after a power loss in its first 30 seconds. After 35 it is 2 of 3, after 40 none | [`consul_node_id.sh`](tests/consul_node_id.sh), [the repair of one line](patches/consul-3489-node-id.diff) | [every cut](results/consul-node-id-cuts.txt) |

**To run it,** [one command](#blackout) leads from a clone to the table above. It needs Python 3.11 and a virtax cluster, and [one server](https://docs.virtax.dev/setup/install/one-server) is enough. From a clean copy, on virtax 0.1.20, twice on 0.1.21 and once each on [0.1.22](results/reruns/quickstart-0.1.22.txt), [0.1.23](results/reruns/quickstart-0.1.23.txt) and [0.1.26](results/reruns/quickstart-0.1.26.txt), the table was there after 4 to 6 minutes, and the file to blame after 7 to 8. [An extra, uncut recording](https://youtu.be/7TPqQqSDfT4), 7:22 long, shows all of it.

**Without a cluster, but with a server that you throw away afterwards:** `throwaway/run.sh --throwaway` turns it into a virtax cluster of its own, runs this case and the one in which NATS flushes each write, and checks in what was recorded that the first lost confirmed writes and the second none. It wants Ubuntu 26.04 on x86-64 with KVM, 4 processors and 8 GB of memory. On ours it took 13 to 24 minutes, and went as it has to four times in a row. [The log and the raw results of our own run, and the two tries before, which failed](results/throwaway/README.md).

## How it works

A replicated database promises that a write it confirmed survives a crash. Whether it does depends on which servers go down together, and at which moment. Tests usually kill servers at random and hope to hit a bad moment. When they do, the moment is gone, and nobody can ask what another cut would have done.

A virtax point holds a machine's memory and its disk from one instant. That gives each server two futures:

- **K**: a fork of the point. The server goes on with its memory.
- **X**: a new machine that boots from a copy of the point's disk. Whatever was only in memory is gone. Virtax's documentation says that such a copy ["holds what was on it at that instant, as after a power cut"](https://docs.virtax.dev/concepts/disks).

Three servers have eight combinations, and blackout runs all of them. This is what it takes:

**One instant for the whole cluster.** The servers and the client are separate machines. Captured one by one they give a picture that never existed: one machine remembers a message that the machine it came from has not sent yet. So blackout pauses every machine, captures every machine, and lets go only when every snapshot is stored. Virtax stops a paused machine's processors wherever they are, so a server can be caught in the middle of a flush, as in a real power cut. Pausing all of them took 18 to 74 ms in the runs below, and up to 402 ms while servers recovered from a first cut.

The wait at the end matters. Virtax accepts a capture before it takes it, so a machine that is let go too soon can be captured later than the others. [Ramify](https://github.com/JahanzaibMohsin9/ramify#measured), another entry of this hackathon, found that by measuring. In [our own measurement](results/README.md#how-long-a-freeze-takes), with four busy etcd clusters frozen at the same moment, blackout's way gave one instant 96 of 96 times. Snapshots only asked for at the same moment gave it 57 of 96 times.

**A check of that, for every moment.** Every packet between machines carries a number, and a mark that no other packet has. Before the first future begins, blackout wakes up a fork of every machine. For each pair it takes the last packet that the receiver had got, and asks the sender's fork whether it had already sent it. If not, the run says NOT ONE INSTANT and exits with 2. This matters: with `--careless 1500` the machines are captured 1.5 seconds apart, and then a NATS that flushes every write [seems to lose 4 to 17 of 4,670 confirmed writes](results/nats-careless.json). blackout detects this and rejects the run, because in 4 of 12 directions a machine held a packet that its sender had not sent.

**Servers that go on together.** Forks wake up one after another. A server that is awake first hears nothing of the others, and after a second or two it elects a new leader, which no power cut had asked for. So blackout's agent looks every 5 milliseconds whether its machine has gone on from a snapshot. If so, it holds the database still, with every process that belongs to it, until all servers that kept their power are awake and have heard from each other. In the runs below the busiest server of a future had used 0.6 s of processor time in the median when it stood still, all its threads together, and a Kafka broker up to 12.7 s. Servers were held for 3 s in the median, and for 16 s at most.

**Connections that survive the fork.** In a virtax cluster [no two machines have the same address](https://docs.virtax.dev/concepts/networks#addresses). Forks that live side by side need new ones, and that would end every TCP connection of the frozen programs. blackout puts a small overlay in each machine ([`agent/overlay.go`](agent/overlay.go), a TUN device over UDP), which also numbers the packets. The programs keep the addresses they had, and only the map from overlay address to virtax address changes. The machines draw it themselves: a fork says hello to its whole network the moment it sees that it has a new address. [A live test](tests/live_connections.py) asked the kernels: [all 26 sockets](results/nats-connections.txt) of NATS's connections were open in the forks, with traffic in both directions, and no new one had been opened.

**A client that belongs to the moment.** It keeps the list of confirmed writes in memory and is forked with it, so each future is judged by exactly what the client knew at the cut. A write without an answer counts as unknown, never as lost.

**A cluster that has to become well again.** It has to answer a read within a minute, still hold every confirmed write, and take a new one. A write counts as lost only after 10 seconds of full reads without it. Then every server is asked by itself, and has to hold what the cluster holds within another minute. This finds a server that looks well and is not.

**Why it went wrong.** blackout reads the files of every server that lost power twice: in a fork of it, where the kernel still holds everything that was written, and on a copy of its disk. What differs had been written and not flushed. Then it cuts the power at the same instant again, on the disks that the servers would have left behind if all of that had been flushed. If the loss is still there, no flush would have helped, and the fault is somewhere else. If it is gone, blackout repeats the cut with fewer and fewer of these files flushed, until it has the fewest that are enough.

**A cut while Linux writes.** What a program does not flush, Linux writes out by itself, later and in an order of its own. With `--halfway` blackout has those files written out one after another, once from the first to the last and once from the last to the first, and runs every cut again after each step. So for any two files there is a disk on which only the first is new, and one on which only the second is. NATS as it comes [lost every write 5 of 13 times](results/nats-default-halfway.json) in such a cut: whenever neither the Raft log nor the message file was on the disk yet.

**A second cut, while it recovers from the first.** With `--then 3` blackout captures each future once more, 3 seconds after its power came back and with the client writing on, and runs every cut from there. For three servers that makes 56 futures. `XKK-KXX` is the one in which n1 loses power, and n2 and n3 lose it when n1 is back. [etcd lost nothing in any of the 56](results/etcd-second-cut.json).

**A moment to go back to, and a hunt for it.** `--hold` leaves the frozen moments in the cluster when the run ends, and `--again` goes back to them as often as you like, with the same memory and the same disks. With `--add`, the servers that lost power come back with another build: the fix, on the very disk that the old build left behind. When a fault needs a rare instant, `--hunt` freezes the running cluster again and again, runs the futures of each moment, and stops at the first one in which something goes wrong:

```sh
blackout run cases/etcd-3.5.1-plain.toml --hunt 40 --only XXX --out found.json
blackout run cases/etcd-3.5.1-plain.toml --again found.json --times 3
```

These two lines catch a fault that etcd's makers know. In March 2022 they [stopped recommending 3.5.0 to 3.5.2 for production](https://groups.google.com/a/kubernetes.io/g/dev/c/B7gJs88XtQc/m/rSgNOzV2BwAJ), because after a crash "occasionally some committed transactions are not reflected on all the members". [The hunt](results/etcd-3.5.1-hunt.json) met it at moment 4: n1 came back and never got one confirmed write, although it got the new ones. [Going back](results/etcd-3.5.1-again.json) showed the same 3 of 3 times, and that no flush was missing. With the program of 3.5.4, a later release, [nothing was lost at 10 moments](results/etcd-3.5.4.json).

### What it uses of virtax

| virtax gives | blackout uses it for |
|---|---|
| point (memory and disk of one instant) | both futures of a server, from one capture, and a moment to go back to |
| pause, then capture while paused | one instant for the whole cluster, in the middle of whatever its processors do |
| copy-on-write memory and disks | many futures of a cluster on a small server |
| a copy of a disk that a machine is using | the disk of a fork after each file that it flushes |
| a disk that another machine can read | what a server had left on its disk, against what it had in memory |
| a fork can be captured like any machine | the second power cut |
| points in a pool that all workers share | a server that lost power boots on any worker |
| networks, with `egress` off | no future can reach another, or anything else |
| `exec` and `fs` inside machines | adding the agent to an image that has no shell |

**Why not a guest service?** Virtax can tell [a guest service](https://docs.virtax.dev/setup/services) before a capture and after a start from a point. But guest services are set for the whole cluster, in `cluster.toml`, and `up` then restarts every control node and updates every worker in turn. blackout needs only an API key, on a cluster as it stands. So its agent goes in with `fs` and `exec`, and sees for itself that its machine is a fork.

Four things that virtax does not do yet would help a tool like this: say when a capture was taken, and not only when it is stored; capture several machines at one instant; start a fork paused, without holding the source's processes still first; and let forks of one machine live side by side with the address of their source. Without the first, blackout keeps a cluster still for longer than it would have to. The other three it does itself.

## What it found in virtax

blackout leans on virtax's points, forks, disks and networks all day long, and [a live test](tests/live_worker.py) takes the power of whole workers. So it meets the faults of the platform too. We reported seven in 0.1.19. The last column says what the maintainer did, and what our own steps show on 0.1.21, with [all they printed](results/reruns/README.md). [On 0.1.22](results/reruns/0.1.22.md) and [on 0.1.23](results/reruns/0.1.23.md) they end the same way for each of the seven, and [on 0.1.26](results/reruns/0.1.26.md) the last one is repaired too. [On 0.1.28](results/reruns/0.1.28.md) all seven hold:

| Report | What was wrong | What became of it |
|---|---|---|
| [#2009](https://github.com/boxd-sh/virtax/issues/2009), with [a repair](patches) | After a power loss, a worker trusts its own half-written disks more than the pool. A machine that goes on there loses what it had flushed last, and can't be moved away. A disk that is whole in the pool, such as the one of a ready point, can read as zeros there for good | "Confirmed, all three causes", and repaired in 0.1.21. Their repair also covers a case that ours leaves open. The same steps, 3 times: every file is right on both workers, and the machine can be moved. The worker gives back all that the pool has. Only what was flushed in the last milliseconds can be gone, [a documented limit](#when-a-virtax-worker-fails) that cost etcd one confirmed write in one of nine power cuts |
| [#2017](https://github.com/boxd-sh/virtax/issues/2017), with [a repair](patches) | A capture that is accepted while a worker's storage server restarts ends in a point that says it is ready, but its disk lacks the last flushed writes: 16 to 368 of them in five of five tries, and none with our repair. After two such captures the machine itself never gets its disk back | Repaired in 0.1.21, "along the lines you describe". The same steps, 13 times, 4 of them with two captures: every point is ready, and nothing is missing in any of them |
| [#1992](https://github.com/boxd-sh/virtax/issues/1992), now with [a repair](patches) | A machine whose writes wait for room in the pool does not stop, not even with `--force` | Confirmed, and released as repaired in 0.1.20. The forced stop still hung there, 6 of 6 times, on 0.1.21, 6 of 6 times, and on 0.1.22 and 0.1.23, 6 of 6 times each: the machine process waits for an answer of the storage server, and that waits for the write. [We sent the cause and a change](https://github.com/boxd-sh/virtax/issues/1992#issuecomment-8055738557). With it, the stop is over within 1.4 seconds on 0.1.21, 6 of 6 times, and after 0.4 to 1.3 seconds on 0.1.22 and 0.1.23, 12 of 12 times. [Another entrant met it too](#seen-by-somebody-else). The maintainer confirmed the cause on 28 December ([#2726](https://github.com/boxd-sh/virtax/issues/2726)) and released a repair of their own in 0.1.26: there the stop is over in 0.6 to 1.3 seconds, 6 of 6 times |
| [#1991](https://github.com/boxd-sh/virtax/issues/1991), with [a repair](patches) | Two writes that wait for room in the pool wake each other without a pause. Two of them cost 134 to 230% of a CPU, eight 374% | Confirmed, and repaired in 0.1.20 "as you proposed". On 0.1.21 the storage server needs 4% of a CPU with two waiting writes and 6 to 7% with eight |
| [#2004](https://github.com/boxd-sh/virtax/issues/2004), with [a repair](patches) | When most of the control nodes go down while changes are coming in, the leader that is left gives no answer to any change until a majority is back. The documentation says that it refuses them | Confirmed, and repaired in 0.1.20 "as you proposed". On 0.1.21 the same steps end with a refusal after 9 seconds, 3 of 3 times. Its release notes say that a change already on its way is now answered too, as unknown |
| [#1998](https://github.com/boxd-sh/virtax/issues/1998) | In the Python SDK's `AsyncClient`, `end()` raises an error when the command is already over, and its output and exit code are lost | Confirmed, and repaired in 0.1.20, also in the TypeScript SDK. On 0.1.21 the same steps give both, 125 of 125 times |
| [#1982](https://github.com/boxd-sh/virtax/issues/1982) | A machine ends at once when its image names a working folder that is in no layer, as the image of etcd does, and nothing says how its command ended | "Both points are right." Since 0.1.20 the folder is made, and etcd's image runs as it is. Since 0.1.21 `vx machine get` also says how a command ended, for example `Ended: with code 3` |

[`patches/`](patches) has our five repairs with their tests, what was seen without and with each, and how to try them.

### Seen by somebody else

Luca Berton ([lucab85](https://github.com/lucab85)) has another entry in this hackathon, [LabFork](https://github.com/lucab85/labfork). They met #1992 on 0.1.22 without looking for it, and wrote [under our report](https://github.com/boxd-sh/virtax/issues/1992#issuecomment-8103902608) on 26 December:

> Seen on 0.1.22 as well, one run, not looked for: a single-node cluster with a 64 GiB pool, an efi machine (8 processors, 16 GiB) whose writes waited for room for about 15 minutes. stop with force had not ended after 40 seconds and the machine still said "its disk waits for room in the pool". After systemctl restart virtax-storage it was stopped within 33 seconds, as described above. The pool had filled in part because of #2407.

That is one run by one person. It adds two things to our own runs: the fault also comes to somebody who does not provoke it, and the way out that the report names works on somebody else's cluster too. [#2407](https://github.com/boxd-sh/virtax/issues/2407), which they reported too, can help to fill a pool. When a machine writes in pieces of 512 bytes, the storage server can fail to clean a part of its disk's log and try again for ever, so the log is not given back. The maintainers have confirmed it, and the source of 0.1.23 has a repair, which we have not tested. It should make a full pool rarer. It does not change what a forced stop does once the pool is full: that still hung on 0.1.23, and is repaired in 0.1.26.

### When a virtax worker fails

A flush inside a machine returns once the worker has the write, and [a worker that loses power without warning can lose what it had not pushed to the pool](https://docs.virtax.dev/internals/storage). The pool usually has it long before the worker's own disk does, but up to 0.1.20 a worker that came back read its own copy all the same. [`tests/live_worker.py`](tests/live_worker.py) shows what that does to a database. It resets a whole worker while a cluster writes, and the same client judges the cluster when the worker is back. The worker is a virtual machine, and the reset is `sysrq b`: its kernel restarts at once and writes nothing out. Here two of three etcd servers ran on that worker. etcd flushes every write.

| What ran | What the power cut did | |
|---|---|---|
| etcd 3.6.6 on virtax 0.1.19 | **497 of 2,612 writes gone**, the last 6 seconds. n2 and n3 came back with older disks and elected a leader. n1, which had everything, never agreed with them again | [file](results/real-cuts/etcd-1.json) |
| The same, once more | **343 of 2,600 writes gone**, the last 4 seconds, and the rest as before | [file](results/real-cuts/etcd-2.json) |
| The same with our repair of the workers' storage server | Nothing lost, all well again | [file](results/real-cuts/etcd-repaired-1.json) |
| With the repair, once more | Nothing lost, all well again | [file](results/real-cuts/etcd-repaired-2.json) |
| On virtax 0.1.21, with its own repair, eight of nine times | Nothing lost, all well again | [file](results/real-cuts/etcd-0.1.21-1.json) |
| On virtax 0.1.21, one of nine times | **1 of 2,651 writes gone.** n2 and n3 came back without it and elected a leader, and n1, which had it, never agreed with them again | [file](results/real-cuts/etcd-0.1.21-4.json) |
| On virtax 0.1.22, nine of nine times | Nothing lost, all well again | [file](results/real-cuts/etcd-0.1.22-1.json) |
| On virtax 0.1.23, nine of nine times | Nothing lost, all well again | [file](results/real-cuts/etcd-0.1.23-1.json) |
| On virtax 0.1.28, nine of nine times | Nothing lost, all well again | [file](results/real-cuts/etcd-0.1.28-1.json) |
| On virtax 0.1.30, nine of nine times | Nothing lost, all well again | [file](results/real-cuts/etcd-0.1.30-1.json) |
| On virtax 0.1.19 with n2 alone on that worker | Nothing lost, all well again | [file](results/real-cuts/etcd-n2-alone.json) |

The 497 and 343 writes go back seconds, and the pool had them: with our repair, which looks there, none was lost in two runs. Virtax's own repair in 0.1.21 looks there too, but [a flush returns before the pool has the write](https://docs.virtax.dev/internals/storage), so the last moment before the cut can still be gone. We measured how much that is. Six machines on such a worker wrote numbers to disks without a file system, and flushed each one, while the worker was reset eight times ([`live_flush.py`](tests/live_flush.py)). After each reset we searched the pool itself for every number ([`pool_search.py`](tests/pool_search.py)). Of 214,250 flushed writes 21 were gone, on 6 of the 48 disks, all told within the last 10 milliseconds before a disk's last one. None of the 21 was in the pool, and every other one was there and was given back ([all of it](results/real-cuts/flushes-0.1.21.jsonl)). So the fault is repaired, and the documented limit is left. In a database like etcd, whose servers count on each other's flushes, a few milliseconds are enough: it lost one confirmed write in one of nine cuts ([all nine](results/real-cuts)). On 0.1.22 and 0.1.23 etcd kept everything in nine more each. But the recorder that runs beside it, and flushes about 200 lines a second, lost its last flushed line in three of the 18. So the limit is still there, and 18 good runs of etcd do not mean that it is safe.

`--disks-back 5` plays the same without taking a worker away: each server that loses power finds its disk as it was 5 seconds before the freeze. [Then](results/README.md#disks-from-5-seconds-before) etcd lost 440 of 5,092 writes when all three came back like that, and a server that did so alone can end itself at every start. So after a worker has lost its power without warning, on 0.1.21 to 0.1.30 too, an etcd server that ran on it should not simply be started again. It should be removed from its cluster and join it as a new one.

### Its control nodes

Virtax keeps the state of a cluster on its control nodes, in a log that more than half of them must have. That is a replicated database like any other, so blackout has [a case for it](cases/virtax-control.toml): three control nodes in machines of their own, and a client that makes networks through the API that `vx` uses. [In every run on 0.1.20](results/README.md#virtaxs-control-nodes) they kept every confirmed change and became well again: 109 futures, among them second cuts, a node that had been cut off, and an old leader that did not know that it had been replaced.

## What it says about databases

### immudb does not start again

[immudb](https://github.com/codenotary/immudb) is a database whose clients can check that nobody has changed its past. It flushes every write (`--synced`, on by default: "synced mode prevents data lost under unexpected crashes"). But at its first start it writes a small file with the server's identifier, and that one it does not flush. This is what blackout printed for a server that had been taking writes for 3 seconds:

```
immudb-first-seconds  (1 server, docker.io/codenotary/immudb:1.12.5)
  frozen after 337 acknowledged writes
  K  no power cut     kept all, 3 of 3 times
  X  power cut at n1  3 of 3 times NO ANSWER any more: Post "http://10.200.0.1:8080/api/db/scan": dial tcp 10.200.0.1:8080: connect: connection refused; n1 ended by itself 57 times (exit status 1): immudb 2026/12/27 01:30:27 ERROR: Unable to get or set uuid: xid: invalid ID
  one instant: in 2 directions between machines, all that had been received had been sent
  servers that kept running were held still until all were awake, for at most 1.9 s, and had had at most 9 ms of processor time before that
  smallest cuts it does not recover from: n1
  written and not flushed yet when the power went at n1:
    all 407 bytes  /var/lib/immudb/systemdb/index_00/commit/00000000.ri
    all 394 bytes  /var/lib/immudb/systemdb/index_00/nodes/00000000.n
    all 12 bytes  /var/lib/immudb/immudb.identifier
  the same cut again, with all of that flushed first: kept all, 3 of 3 times. A flush was missing
  with only this file flushed first: kept all, 3 of 3 times
    /var/lib/immudb/immudb.identifier
```

[This one](results/immudb-first-seconds.json) and [four more new servers](results/immudb) ended like this, five of five, with three futures each. The same with [our repair](patches/immudb-identifier.diff): [nothing lost, all well again](results/immudb-repaired.json), three of three. ([The repair that immudb approved](https://github.com/codenotary/immudb/pull/2191) is another one. It also starts a server whose file is empty already. We have not run it.) It is neither virtax nor blackout: we had seen it before with neither, on virtual machines of plain QEMU with Ubuntu 26.04 that are killed and booted again.

| What ran | Killed after the first start | Then |
|---|---|---|
| immudb 1.12.5 | 5 s; 10 s three times; 20 s; 25 s; 28 s | 7 of 7: it does not start |
| immudb 1.12.5 | 45 s | It starts: Linux has written the file out by itself |
| The same with that one file flushed by hand | 10 s twice; 25 s | 3 of 3: it starts |
| With our repair | 5 s; 10 s; 20 s | 3 of 3: it starts |

[Every run](results/immudb/whole-machines.txt), and [the short way to see it](tests/immudb_identifier.sh). No confirmed write was lost: with the empty file removed by hand, the server starts and has them all. But it gives itself a new identifier then, and immudb's own Go client that knew it before [refuses verified reads from it](results/immudb/client.txt) until its identity file is removed too: "failed to validate the identity of the server".

### Dgraph does not start again

After Consul we read the code of other databases for a missing flush. That led to immudb's file, and to this one. Dgraph's option `--survive filesystem` promises "no data loss in case of hard reboot". It syncs its Raft log after every write. But when it takes a snapshot, it writes that into a memory-mapped file, does not sync it, and deletes the log files that the snapshot stands for. ext4 as `mount` makes it has the deletion on the disk within about 5 seconds, and Linux writes the snapshot out after 30 to 35. In between the disk has neither.

Whole machines again, each new, with 28,000 confirmed writes, an orderly restart after each half, and then a quiet minute until the snapshot:

| What ran | Killed after the deletion | Then |
|---|---|---|
| Dgraph 25.5.2, `--survive filesystem` | 7 s; 10 s three times; 20 s | 5 of 5: it does not start (`Assert failed`) |
| The same | 45 s | It starts |
| With [one sync more](patches/dgraph-snapshot.diff) | 10 s twice; 20 s | 3 of 3: it starts |

[Every run](results/dgraph/whole-machines.txt), also six earlier ones with less quiet before the snapshot, two of them with another snapshot setting, which went well. In two others, on a disk that ext4 commits every 30 seconds, the deletion was not on the disk yet. Left out are runs in which no log file was deleted before the kill, which test nothing, and five that broke off. No confirmed write was lost where we looked, on four of the five machines: with the folder `w` removed by hand, the server starts and has all 28,000. We tried a single server only. Alphas that do not start after a power loss were reported before ([#8756](https://github.com/dgraph-io/dgraph/issues/8756)), with another message and probably another cause. blackout can't show this fault as it is, because its client never stops writing, and the next write syncs the snapshot.

### Consul and its empty node-id

Consul flushes its data, but a file called `node-id` it writes only once, at its first start, and does not flush. If the power goes before Linux has written it out, the file is there and empty, and Consul ends itself at each start: `NodeID in /consul/data/node-id is invalid: uuid string is wrong length`. [The same happens](results/consul-plain.txt) on an ordinary virtual machine, without virtax and without blackout.

None of this is a discovery of ours. It was [reported in 2017](https://github.com/hashicorp/consul/issues/3489), after a forced restart, and a contributor answered then that the file should be swapped into place. [NixOS's tests](https://github.com/NixOS/nixpkgs/pull/222584) met it in 2023 when they crashed whole servers. In October 2026 [harmony](https://github.com/pH14/harmony/pull/895), a fault search too, found it in Nomad after a power loss, named the missing flush as the cause, and wrote that Consul has the same code. What is added here: blackout's search picked this one file out of all that had not been flushed, and we measured how long a new server is in danger. The report of 2017 is still open, and we found no repair of it. So we made one: Consul has a function that flushes a file before it renames it into place, and uses it for its services and tokens. [One changed line](patches/consul-3489-node-id.diff) uses it for `node-id` too. On Consul's main branch (f0d9b47, the newest on 25 December):

| | Without it | With it |
|---|---|---|
| [A test](patches/consul-3489-node-id.diff) in which the write is interrupted, as in the report | Fails: an empty `node-id` is left, and the next start refuses it | Passes, and so do the other tests of `node-id` |
| [`tests/consul_node_id.sh`](tests/consul_node_id.sh), which needs no virtax: what a new server's disk holds when the power goes | [Up to 30 seconds after the first start, 18 of 18 times](results/consul-node-id-cuts.txt), Consul does not start again. After 35 seconds 2 of 3 times, after 40 and 60 seconds never: by then Linux has written the file out | Consul starts again, 27 of 27 times |
| blackout, 3 seconds after the first writes, 8 futures | [Servers do not start again](results/consul-orig.json) | [All well again](results/consul-mine.json) |

### Two of three NATS servers are enough

NATS confirms a write once two of its three servers have it, and flushes it later. So it can lose writes even when one server keeps its power, if the two others go down together. [Jepsen described this kind of loss](https://jepsen.io/analyses/nats-2.12.1) in December 2025. This is the saved run, and `blackout show results/nats-default.json` prints it again (it needs `pip install -e .`, but no cluster):

```
nats-default  (3 servers, docker.io/library/nats:2.12.15-alpine)
  frozen after 4912, 5612 and 6278 acknowledged writes, at 3 moments of one run
  KKK  no power cut                kept all, 3 of 3 times
  XKK  power cut at n1             kept all, 3 of 3 times
  KXK  power cut at n2             kept all, 3 of 3 times
  KKX  power cut at n3             kept all, 3 of 3 times
  XXK  power cut at n1 and n2      kept all, 3 of 3 times
  XKX  power cut at n1 and n3      1 of 3 times LOST 228 of 5612 acknowledged writes, back to 2.8 s before the cut; n2 never comes to agree: it lacks 1 and holds 228 that the cluster does not
  KXX  power cut at n2 and n3      kept all, 3 of 3 times
  XXX  power cut at n1, n2 and n3  3 of 3 times LOST 2256 of 4912 acknowledged writes, back to 28.2 s before the cut
  each of 3 moments is one instant: in 36 directions between machines, all that had been received had been sent
  servers that kept running were held still until all were awake, for at most 4.2 s, and had had at most 1294 ms of processor time before that
  smallest cuts that lose data: n1 and n3
```

The 228 writes were there all the time, on n2. n1 and n3 came back without them, elected a leader and went on. That happened at one of the three moments, because it depends on which server lags behind a little. To see it nearly every time, cut one server off for a while first, as a slow link does: `blackout run cases/nats-one-behind.toml --moments 2 --between 7 --times 3 --parallel 4` [lost 232 to 816 writes](results/nats-one-behind.json) when n1 and n2 went down, 6 of 6 times.

### All the runs

Most of these answers are known, and that is their use: a tool like this has to find them. Only immudb's is new. NATS says that it [flushes every two minutes](https://docs.nats.io/reference/config/jetstream), and Kafka [recommends to leave flushing to the kernel](https://kafka.apache.org/44/operations/hardware-and-os/#application-vs-os-flush-management) and to rely on the copies. One etcd has its flush turned off on purpose. The client writes about 80 records a second. Bold means that confirmed writes were gone, or that the cluster did not become well again. [A test](tests/test_results.py) checks the numbers against the files.

| What ran | Futures | What the power cuts did | What had to be flushed | |
|---|---|---|---|---|
| NATS 2.12.15 with JetStream, as it comes | 8 at each of 3 moments | **All three servers at once: 2,256 of 4,912, 228 of 5,612 and 1,315 of 6,278 writes gone**, the last 28, 3 and 21 seconds. **n1 and n3, at the second moment: the same 228 gone.** n2, which kept running, held them, and the two others went on without them. Any other one or two: nothing | The Raft log of the stream alone, `$SYS/_js_/S-R3F-60t5gKKH/msgs/1.blk` | [file](results/nats-default.json) |
| The same with n3 cut off from the others for 15 seconds before each freeze | 8 at each of 2 moments, 3 times each | **n1 and n2, 6 of 6 times: 232 or 816 of 5,712 writes gone at one moment, 252 of 7,602 at the other. n1 and n3, 1 of 6 times: 252.** Any one, and n2 and n3: nothing | The same, `$SYS/_js_/S-R3F-ZjN3V44d/msgs/1.blk` | [file](results/nats-one-behind.json) |
| Kafka 4.4.0 as it comes, with `acks=all` and `min.insync.replicas=2` | 8 at each of 3 moments | **All three at once: 60 of 4,628, 1,183 of 6,652 and 2,203 of 9,364 writes gone**, the last 1, 23 and 29 seconds. Any one or two: nothing | `ledger-0/00000000000000000000.log` | [file](results/kafka.json) |
| InfluxDB 3.12.4 Core, one server, with its data in files and `--wal-flush-interval 100ms` | 2 at each of 3 moments, twice | **Every power cut: 1,296 of 2,432, 1,442 of 2,802 and 1,370 of 3,158 writes gone**, the last 32 to 39 seconds. After it the server ends itself at every new write, which is [a known fault](https://github.com/influxdata/influxdb/issues/26970) | Every new file of its write-ahead log, `wal/*.wal` | [file](results/influxdb3.json) |
| etcd 3.6.6 with `--unsafe-no-fsync` | 8 at one moment, 3 times each | **A server that loses power is broken every time: it ends itself at each start. When n1 and n3, or all three, lose power, the cluster does not answer any more** | Its write-ahead log, `member/wal/0000000000000000-0000000000000000.wal` | [file](results/etcd-no-fsync.json) |
| immudb 1.12.5, one server, frozen 3 seconds after its first writes | 2 at one moment, 3 times each | **It does not start again** | `immudb.identifier` | [file](results/immudb-first-seconds.json) |
| Consul 2.1.1, frozen 3 seconds after its first writes | 8 at one moment | **A server that loses power does not start again. When two or three lose power, the cluster does not answer any more** | `node-id` | [file](results/consul-first-seconds.json) |

[Nothing was lost](results/README.md#more-runs-of-the-databases) by etcd 3.6.6, rqlite 10.10.2, SurrealDB 4.1.5 and NATS with `sync_interval: always`, although Linux wrote nothing out by itself in these runs (`--no-writeback`), nor by Kafka with a flush after every message.

## How to run it

`quickstart.sh` does these steps by itself:

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e . && ./build.sh
blackout run cases/nats-default.toml --parallel 8
```

They need Python 3.11 or later and Go 1.26 or later. `build.sh` also runs all tests. They need no virtax: [whole runs](tests/test_run.py) go against a model of it. The quickest case is `cases/influxdb3.toml`: one server, two futures.

| Option | What it does |
|---|---|
| `--only XXK,XXX` | only these futures; `XXK@2` is that future of the second moment |
| `--moments 5` | freezes the same running cluster five times, and runs every future of each moment |
| `--times 3` | runs each future more than once: the same cut can end in more than one way |
| `--parallel 4` | more futures alive at the same time. They share the workers, so leave it at 1 when the fault depends on time-outs |
| `--no-writeback` | the servers' kernels write nothing to disk by themselves. Linux does that after half a minute, which can hide that a flush is missing |
| `--halfway` | cuts the power also while Linux is halfway through writing out what was not flushed |
| `--disks-back 5` | a server that loses power also finds its disk as it was 5 seconds before |
| `--then 3` | the power goes a second time, 3 seconds after it came back |
| `--add /path/in/image=FILE` | tests another build of the database without another image |
| `--hold`, `--again` | keeps the frozen moments, and goes back to them |
| `--hunt 100` | freezes the running cluster up to a hundred times, until a future goes wrong, and keeps that moment |
| `--careless 1500` | freezes the machines one after another on purpose: blackout has to reject the run |
| `--keep` | leaves the futures running, to look inside with `vx machine exec` |

It exits with 0 when every future is well, 1 when something was lost or did not recover, and 2 when it could not judge every future or a frozen moment was not one instant. A stopped run removes what it made. After a crash, `blackout clean` lists what runs left in the cluster and asks before it removes it.

The result file says more than the table: for a future that went wrong the last 8,000 letters of each server's log, and always the paths of the files that a case adds. Look through it before you share it. With a plain address in `VIRTAX_API` the SDK sends the key unencrypted, so over the internet use `https://` and a name, or a tunnel.

### Your own cluster

Copy a file from [`cases/`](cases). It names an image, a command and the configuration files, and it can copy files from its own folder into the servers. Read a case from somebody else before you run it: it decides what runs in your cluster. If the database speaks HTTP, the case says how to write and read, and no code is needed:

```toml
write = 'POST /v3/kv/put {"key": "{record:base64}", "value": "MQ=="}'
read = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true}'
copy = 'POST /v3/kv/range {"key": "AA==", "range_end": "AA==", "keys_only": true, "serializable": true}'
```

`read` asks in the way that promises the most, `copy` asks one server what it holds by itself. A database with a protocol of its own needs a driver of four functions, as in [`agent/nats.go`](agent/nats.go) or [`agent/kafka.go`](agent/kafka.go): `setup`, `write`, `read` and `copyOf`.

### Where things are

[`agent/`](agent) is the program in every machine: the overlay, the hold, the client and the database drivers. [`blackout/`](blackout) runs on your computer and does the rest. [`lab.py`](blackout/lab.py) has everything it asks of virtax, [`run.py`](blackout/run.py) is one run from the first boot to the verdict, and [`why.py`](blackout/why.py) looks for the file to blame. The tests called `live_` are the measurements above, and need a virtax cluster.

## A fault that Ramify found

[#1903](https://github.com/boxd-sh/virtax/issues/1903) is not one of our reports. [Ramify](https://github.com/JahanzaibMohsin9/ramify), another entry of this hackathon, found it in virtax 0.1.18, and 0.1.19 repairs it: a control node that lost its power comes back, looks well, and gets no more changes. We used it to check blackout. Going back to one held moment with each of the two releases [shows the fault and its repair](results/README.md#the-same-moment-with-two-releases) on the very same memory and disks.

## Limits

- **What a power cut means here:** memory is gone, and the disk keeps every write that the server's kernel had handed to it, flushed or not. So blackout finds what a database left in the kernel's cache, and not what a drive does to writes when it tears or reorders them. `--halfway` adds disks with some of the files written out, each of them in full.
- **Servers that kept running see a pause.** They are held still until all forks of their future are awake: 1.7 to 3.9 s when one future ran at a time, and up to 16 s when several did. Their clocks go on meanwhile, and the time of day jumps to the present when a fork wakes up. A database whose leader lives by the clock may elect a new one, and a fault that ends with a new leader is then hidden. Every run prints the longest such pause.
- **Which file it names:** what had not been flushed is read in forks that ran on for a few milliseconds before they were held still, so it can be a little too much. It counts in pieces of 4 KB. On ext4, the flush of one file can also bring the names of new files and finished renames to the disk, so the named file can be one whose flush only carried another change along. Nothing is compared when these files have more than 1 GB together or are more than 20,000, and the table says so.
- One moment is one moment. Another one can end in another way, so use `--moments` and `--times`.
- When virtax runs out of room for disks, writes wait. A future that goes wrong while a disk did nothing for more than 5 seconds counts as not judged, because that was not the database's fault.
- The runs above were made on one or two workers that are virtual machines themselves. [The table of commands](results/README.md#the-command-behind-each-file) says which, and with which release of virtax. They say nothing about the speed of virtax or of the databases.

## What is new

Everything in this repository was written for the virtax holiday hackathon, from 24 December 2026. It builds on the virtax Python SDK, the Go clients of NATS and Kafka (`nats.go`, `franz-go`), `golang.org/x/sys` and `google.golang.org/protobuf`.

Other entries of this hackathon fork whole running clusters too. [LabFork](https://github.com/lucab85/labfork) captures a prepared Kubernetes cluster while it is quiet, and gives each student a fork of it to break and reset. [Ramify](https://github.com/JahanzaibMohsin9/ramify) gives its forks random faults, power cuts among them, and finds out when a failure became certain and which of the faults did it. It also keeps addresses with an overlay, checks its captures by packet numbers and tests virtax's control nodes. [Multiverse](https://github.com/rhedwan/Virtax) mirrors live traffic into a fork, and narrows a failure down to the network faults that it needs. blackout leaves nothing of its one question to chance: when exactly these servers lose their power at this instant, is every confirmed write still there? It tries every combination from that instant, and the second cut after each first one. When a write is gone, it names the file that had not been flushed, and proves it by taking the power at the same instant again with that file flushed. And a bad moment can be opened again with a repaired build.

Others have been near this before:

- [PACE](https://www.usenix.org/conference/osdi16/technical-sessions/presentation/alagappan) (OSDI 2016) asked eight systems nearly the same question: does the data survive when the replicas crash together? It works out the disk states that a crash can leave from what a cluster writes, which covers more of them. In blackout the servers that did not crash go on too, with their memory.
- [Jepsen](https://jepsen.io) with [LazyFS](https://github.com/dsrhaslab/lazyfs) kills a database's process and drops what it had not flushed, one schedule at a time. [Its report on NATS 2.12.1](https://jepsen.io/analyses/nats-2.12.1) described in December 2025 what the table at the top shows, which is why we began with NATS.
- [Antithesis](https://antithesis.com/blog/multiverse_debugging/) goes back to a moment and lets it go on in another way, with all servers as containers in one virtual machine of its own making. In blackout every server has a kernel and a disk of its own, so one can lose what its kernel had not written out while the others go on.
- Virtax has [a power-cut test of its own](https://github.com/boxd-sh/virtax/tree/main/cluster/examples/powercut), which replays the disk writes of one control node up to any point. That is finer than what blackout does to a disk, and blackout asks what the cluster does then.
- Freezing machines so that no message is known before it is sent goes back to [Chandy and Lamport, 1985](https://lamport.azurewebsites.net/pubs/chandy.pdf).

## Licence

Apache-2.0. The files in [`patches/`](patches) change the source of virtax, and one that of Consul, so each is under the licence of the files that it changes.
