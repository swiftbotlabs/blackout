# Results

Every file here is what one run of blackout wrote, with everything each future did. `blackout show FILE` prints it as a table. The [README](../README.md) has the runs that say most. Here are the others, the full tables behind its summaries, and [the command behind each file](#the-command-behind-each-file). Bold means that confirmed writes were gone, or that the cluster did not become well again. [A test](../tests/test_results.py) checks the numbers here and there against the files. The runs of 24 December from 19:00 UTC on were made on virtax 0.1.20 with the version of blackout in this repository. The table at the end says which file is older.

## How long a freeze takes

[`tests/live_freeze.py`](../tests/live_freeze.py) freezes four etcd clusters at the same moment on one server, over and over, while their clients write as fast as they can, in three ways. [`freeze/etcd.json`](freeze/etcd.json) has every freeze. It ran on virtax 0.1.19.

| How they are frozen | One instant | A cluster stood still for |
|---|---|---|
| All snapshots asked for at the same moment | 57 of 96 | no more than each of its snapshots takes |
| All paused, all snapshots asked for, all let go | 95 of 96 | 0.8 s, at most 1.6 s |
| The same, but let go when every snapshot is stored: blackout | 96 of 96 | 1.2 s, at most 2.6 s |

## Virtax's control nodes

[`cases/virtax-control.toml`](../cases/virtax-control.toml) runs three control nodes of virtax in machines of their own, with the client making networks through the API that `vx` uses. All of these ran on a cluster of virtax 0.1.20. The control nodes inside the machines are of the release that the row names: `--add /usr/local/bin/virtax-control=FILE` puts them in, from a host where virtax is installed, or a build of your own, to see what a change does before it is released.

| The control nodes of | Futures | What the power cuts did | |
|---|---|---|---|
| virtax 0.1.20, with `--no-writeback` | 8 at each of 4 moments | Nothing lost, all well again | [file](virtax-control.json) |
| The same on two workers with one shared pool, all eight futures alive at once | 8 at each of 4 moments | Nothing lost, all well again | [file](virtax-control-two-servers.json) |
| virtax 0.1.20 with n1 cut off from the others for 40 seconds before the freeze, and a second cut two seconds after the power is back | 11 at one moment | Nothing lost, all well again | [file](virtax-control-behind.json) |
| virtax 0.1.20 with its leader held still for 8 seconds before the freeze: the others have elected a new one, and the old one still thinks that it leads | 8 at one moment, 2 times each | Nothing lost, all well again | [file](virtax-control-two-leaders.json) |
| virtax 0.1.18, frozen while the leader waits for an answer of n1 | 3 at each of 2 moments, 3 times each | **Power cut at n1, the node that the leader waits for: 1 of 6 times it comes back, looks well and gets no more changes.** It stays behind by 62 records. Power cut at n2 or n3: nothing | [file](virtax-control-stalled-0.1.18.json) |
| virtax 0.1.20, frozen while the leader waits for an answer of n1 | 3 at each of 2 moments, 3 times each | Nothing lost, all well again | [file](virtax-control-stalled-0.1.20.json) |

[`cases/virtax-control-stalled.toml`](../cases/virtax-control-stalled.toml) holds one node still for half a second before the freeze, so that the leader waits for it at that instant. In the run of 0.1.18, blackout cut the power at n1 again with everything flushed first, and n1 stayed behind 2 of 3 times all the same: a missing flush is not the reason.

## The same moment with two releases

Two moments of virtax's control nodes were kept with `--hold`, and gone back to with `--again`. At each of them the leader is waiting for an answer of n1 when the power goes, as in [#1903](https://github.com/boxd-sh/virtax/issues/1903). These four files were made with the earlier version of blackout, on virtax 0.1.19.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| virtax 0.1.18, frozen while the leader waits for an answer of n1 | 8 at one moment | **Power cut at n1: it stays behind by 65 records. At n1 and n3 together: the cluster takes no more changes.** Any other: nothing | [file](virtax-control-held-0.1.18.json) |
| virtax 0.1.19, frozen like that | 8 at one moment | Nothing lost, all well again | [file](virtax-control-held-0.1.19.json) |

Whether the cluster takes changes again after n1 and n3 lost power together is a matter of timing. It did not [three more times](virtax-control-held-0.1.18-again.json), when the two servers started some seconds after their machines. It did [three other times](virtax-control-held-0.1.18-at-once.json), when they started together with them.

## Real power cuts

[`real-cuts/`](real-cuts) has what [`tests/live_worker.py`](../tests/live_worker.py) wrote for [the table in the README](../README.md#when-a-virtax-worker-fails), on virtax 0.1.19 and, in the nine files each that say so, 0.1.21, 0.1.22 and 0.1.23. The runs 4 to 9 on 0.1.21 and all on the later two have a stricter recorder, which tells a number only if its flush reported no error. Both workers are virtual machines with a kernel of their own. The power cut is a hard reset of the worker that its kernel makes at once and writes nothing out for (sysrq b):

```sh
python tests/live_worker.py cases/etcd-default.toml --servers n2,n3 --worker w1 --rest w0 \
    --cut "timeout 5 ssh ubuntu@10.0.0.21 'echo b | sudo tee /proc/sysrq-trigger'"
```

In the two runs called repaired, both workers ran a storage server built from virtax's source (c77de09) with the change that is in [#2009](https://github.com/boxd-sh/virtax/issues/2009) and in [`patches/`](../patches). `disk` is what a recorder on the same worker found: how many numbers it had flushed and told, how many of them were on its disk afterwards, and how old that made the disk.

## Disks from 5 seconds before

`--disks-back 5` gives each server that loses power its disk from 5 seconds before the freeze (**B** instead of X), as a worker that lost its power would.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| etcd 3.6.6 with `--disks-back 5` | 8 at one moment | **All three at once: 440 of 5,092 writes gone. n2 alone, and n3 alone: it ends itself at each start.** Any two, and n1 alone: nothing | [file](etcd-disks-back.json) |
| The same with two servers at a time, 5 times each | 15 at one moment | **n1 and n3, 1 of 5 times: 466 of 5,195 writes gone.** As after the real power cut, the two older servers elected a leader, and the third, which had everything, never agreed with them again. The other times nothing | [file](etcd-two-back.json) |

## etcd 3.5.1 and the release that repairs it

etcd's makers [stopped recommending 3.5.0 to 3.5.2](https://groups.google.com/a/kubernetes.io/g/dev/c/B7gJs88XtQc/m/rSgNOzV2BwAJ), because after a crash "occasionally some committed transactions are not reflected on all the members". The control below puts the `etcd` program of 3.5.4, a later release of the same line, into the same image. [`cases/etcd-3.5.1.toml`](../cases/etcd-3.5.1.toml) makes each write compare a range over all keys, so that applying it takes long, and the fault shows at many moments. [`cases/etcd-3.5.1-plain.toml`](../cases/etcd-3.5.1-plain.toml) writes plainly with 64 writers, so that it is rare, and a hunt is needed.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| etcd 3.5.1, each write compares a range over all keys | 4 at each of 10 moments | **A server that lost power came back and never got one confirmed write, although it got the new ones: n1 2, n2 5 and n3 3 of 10 times. All three at once: 3 of 10 times 1 write gone, and 3 more times a server never got one or never came to agree** | [file](etcd-3.5.1.json) |
| The same, with the `etcd` program of the later release put into the image | 4 at each of 10 moments | Nothing lost, all well again | [file](etcd-3.5.4.json) |
| etcd 3.5.1 with plain writes, `--hunt 40 --only XXX` | 1 at each of 4 moments | **At the fourth moment n1 came back and never got one confirmed write** | [file](etcd-3.5.1-hunt.json) |
| Going back to that moment with `--again`, 3 times | 8 at one moment, 3 times each | **Each time n1 lost power, it never got that write: 3 of 3 times. When n1 and n2 lost power, n2 and n3 each held one that the cluster does not.** blackout found every file on the disk: no flush was missing | [file](etcd-3.5.1-again.json) |

## More runs of the databases

How much is lost depends on the moment. Linux writes out what a program did not flush after about half a minute, and right after that little is at risk: [one run of NATS](nats-just-written-out.json), with the earlier version of blackout on virtax 0.1.19, froze at such a moment and lost 20 of 4,881 writes. That is why blackout can freeze one cluster at several moments, and why there is `--no-writeback`. With it, everything that was never flushed is gone after a cut, whenever it comes, and a database that still loses nothing does flush.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| NATS 2.12.15 with JetStream, as it comes, with `--no-writeback` | 2 at one moment | **All three at once: all 4,913 writes gone** | [file](nats-no-writeback.json) |
| NATS 2.12.15 with `sync_interval: always`, without `--no-writeback` | 8 at each of 3 moments | Nothing lost, all well again | [file](nats-sync-always.json) |
| The same with `--no-writeback` | 8 at one moment | Nothing lost, all well again | [file](nats-sync-always-no-writeback.json) |
| Kafka 4.4.0 with a flush after every message | 8 at each of 2 moments | Nothing lost, all well again | [file](kafka-flush-always.json) |
| InfluxDB 3.12.4 Core, one server, with `--no-writeback` | 2 at each of 2 moments | **Every power cut: the server does not start again, because the file of its catalog is empty** | [file](influxdb3-no-writeback.json) |
| etcd 3.6.6, with `--no-writeback` | 8 at each of 3 moments | Nothing lost, all well again | [file](etcd.json) |
| The same with a second cut, 3 seconds after the power came back | 56 at one moment | Nothing lost, all well again | [file](etcd-second-cut.json) |
| etcd 3.6.6 on two virtax workers with one shared pool, with `--no-writeback` and all eight futures alive at once, on virtax 0.1.19 | 8 at one moment | Nothing lost, all well again | [file](etcd-two-workers.json) |
| rqlite 10.10.2, with `--no-writeback` | 8 at each of 2 moments | Nothing lost, all well again | [file](rqlite.json) |
| SurrealDB 4.1.5, one server, with `--no-writeback` | 2 at each of 3 moments | Nothing lost, all well again | [file](surrealdb.json) |
| Qdrant 1.21.0, one server, with `--no-writeback` | 2 at each of 3 moments | Nothing lost, all well again | [file](qdrant-one.json) |
| Qdrant 1.21.0 on three servers, with `--no-writeback` | 5 at each of 5 moments: no cut, any one, and all three | Nothing lost. **Once, after all three lost power, n3 held 2 writes that the cluster does not, also with everything flushed first** | [file](qdrant-three.json) |
| immudb 1.12.5 with [our repair](../patches/immudb-identifier.diff), one server, frozen 3 seconds after its first writes | 2 at one moment, 3 times each | Nothing lost, all well again | [file](immudb-repaired.json) |
| Consul 2.1.1, frozen after a minute | 8 at each of 2 moments | Nothing lost, all well again | [file](consul.json) |
| Consul 2.1.1, frozen after a minute, with `--no-writeback` | 8 at each of 2 moments | **A server that loses power does not start again. When two or three lose power, the cluster does not answer any more** | [file](consul-no-writeback.json) |
| Consul's main branch, built from source, frozen 3 seconds after its first writes | 8 at one moment | **n2 or n3 does not start again after it lost power; n1 did. When n2 and n3 lose power together, the cluster does not answer any more** | [file](consul-orig.json) |
| The same with [one line repaired](../patches/consul-3489-node-id.diff) | 8 at one moment | Nothing lost, all well again | [file](consul-mine.json) |

Consul shows it: a minute after the start nobody would see that its file `node-id` was never flushed, and `--no-writeback` still does. In both runs that lost something, blackout named `node-id` as the one file that had to be flushed.

The film opens with [immudb-first-seconds.json](immudb-first-seconds.json), and then shows the run of [nats-one-moment.json](nats-one-moment.json). Its addresses, before the freeze and in the first future, are the ones that virtax gave out then: [film/addresses.json](film/addresses.json).

## A cut while Linux writes

With `--halfway`, blackout has the files that the database had not flushed written out one after another, once from the first to the last and once from the last to the first, and tries the power cuts again after each step. All these runs are with `--no-writeback`, so that something is left to write.

| What ran | Futures | What the power cuts did | |
|---|---|---|---|
| NATS 2.12.15 as it comes, all three at once | 1 at one moment, and again after each step | **All 4,856 writes gone, and during the writing out the same each time neither the stream's Raft log nor its message file was on the disk yet.** Once one of them was, nothing | [file](nats-default-halfway.json) |
| NATS 2.12.15 with `sync_interval: always` | 4 at one moment, and again after each step | Nothing lost, all well again | [file](nats-sync-always-halfway.json) |
| Consul 2.1.1, n1 alone and all three | 2 at one moment, and again after each step | **n1 does not start again, and after all three lose power the cluster does not answer, until `node-id` is on the disk.** From then on nothing | [file](consul-halfway.json) |
| etcd 3.6.6 | 4 at one moment | Nothing lost, all well again. There was nothing left for Linux to write out | [file](etcd-halfway.json) |
| SurrealDB 4.1.5, one server | 1 at one moment, and again after each step | Nothing lost, all well again | [file](surrealdb-halfway.json) |
| Qdrant 1.21.0, n1 alone and all three | 2 at one moment, and again after each step | Nothing lost, all well again | [file](qdrant-halfway.json) |
| Kafka 4.4.0 with a flush after every message, n1 alone and all three | 2 at one moment, and again after each step | Nothing lost, all well again | [file](kafka-flush-always-halfway.json) |
| InfluxDB 3.12.4 Core, one server | 1 at one moment, and again after each step | **The server does not start again, because the file of its catalog is empty. During the writing out the same, until every file was on the disk** | [file](influxdb3-halfway.json) |

## The command behind each file

- **All paused after:** how long it took until every machine stood still, for the first to the last moment.
- **Held:** for how long servers that kept running were held still until all of their future were awake, over all futures.
- **By itself:** the most processor time, summed over all threads, that such a server had had since the freeze when it was held. Empty where no two machines kept running, and for a file of the earlier version of blackout, which let every server go on as soon as it was awake.
- **virtax:** the release of the cluster. Files of 0.1.19 were made with the earlier version of blackout.
- **held.json** is what a run with `--hold` had written: it names the frozen moment that `--again` goes back to.
- **nats-one-moment** is the quickstart.json that `./quickstart.sh` wrote, run from a clean copy of this repository on virtax 0.1.20.
- **consul-mine** is Consul's main branch (f0d9b47) with the one line of [consul-3489-node-id.diff](../patches/consul-3489-node-id.diff), and **consul-orig** is the same without it.
- [`immudb/`](immudb) has four more runs like **immudb-first-seconds** and two more like **immudb-repaired**, each with a new server, what the whole machines printed, what the client of immudb said, and the tests of `pkg/server` with our repair. A run frozen after a minute is not here: the case reads at most 2,500 keys. [`dgraph/`](dgraph) has no run of blackout. It has what the whole machines with Dgraph printed, the script that made 8 of the 15 and its load.py, the tests of `raftwal` with our repair, and a small program that shows the fault without a server (`snapcut.go.txt`; [our report](https://github.com/dgraph-io/dgraph/issues/9932) says how to run it).

| File | Command | Futures | All paused after | Held | By itself | virtax | Workers | Ran at (UTC) |
|---|---|---|---|---|---|---|---|---|
| [consul-first-seconds.json](consul-first-seconds.json) | `blackout run cases/consul-first-seconds.toml --parallel 3` | 8 | 38 ms | 2.6 to 4.1 s | 253 ms | 0.1.20 | 2 | 2026-12-24 20:12 |
| [consul-halfway.json](consul-halfway.json) | `blackout run cases/consul.toml --halfway --no-writeback --parallel 6 --only XKK,XXX` | 20 | 31 ms | 1.5 to 7.7 s | 1860 ms | 0.1.20 | 2 | 2026-12-24 21:45 |
| [consul-mine.json](consul-mine.json) | `blackout run cases/consul-first-seconds.toml --parallel 8 --add /bin/consul=../consul-mine` | 8 | 70 ms | 1.2 to 6.9 s | 717 ms | 0.1.20 | 2 | 2026-12-24 20:34 |
| [consul-no-writeback.json](consul-no-writeback.json) | `blackout run cases/consul.toml --moments 2 --between 5 --parallel 4 --no-writeback` | 16 | 44 to 45 ms | 2.1 to 9.4 s | 879 ms | 0.1.20 | 2 | 2026-12-24 20:48 |
| [consul-orig.json](consul-orig.json) | `blackout run cases/consul-first-seconds.toml --parallel 8 --add /bin/consul=../consul-orig` | 8 | 41 ms | 2.0 to 4.6 s | 1519 ms | 0.1.20 | 2 | 2026-12-24 20:23 |
| [consul.json](consul.json) | `blackout run cases/consul.toml --moments 2 --between 5 --parallel 4` | 16 | 33 to 59 ms | 1.6 to 15.8 s | 1516 ms | 0.1.20 | 2 | 2026-12-24 20:38 |
| [etcd-3.5.1-again.json](etcd-3.5.1-again.json) | `blackout run cases/etcd-3.5.1-plain.toml --again held.json --times 3 --parallel 4` | 24 |  | 1.4 to 5.2 s | 1043 ms | 0.1.20 | 1 | 2026-12-24 19:53 |
| [etcd-3.5.1-hunt.json](etcd-3.5.1-hunt.json) | `blackout run cases/etcd-3.5.1-plain.toml --hunt 40 --only XXX --between 1` | 4 | 31 to 43 ms |  |  | 0.1.20 | 1 | 2026-12-24 19:48 |
| [etcd-3.5.1.json](etcd-3.5.1.json) | `blackout run cases/etcd-3.5.1.toml --moments 10 --between 3 --only XKK,KXK,KKX,XXX --parallel 4` | 40 | 27 to 49 ms | 1.9 to 4.9 s | 933 ms | 0.1.20 | 1 | 2026-12-24 21:05 |
| [etcd-3.5.4.json](etcd-3.5.4.json) | `blackout run cases/etcd-3.5.1.toml --moments 10 --between 3 --only XKK,KXK,KKX,XXX --parallel 4 --add /usr/local/bin/etcd=etcd-3.5.4` | 40 | 30 to 43 ms | 1.8 to 5.1 s | 1488 ms | 0.1.20 | 1 | 2026-12-24 21:22 |
| [etcd-disks-back.json](etcd-disks-back.json) | `blackout run cases/etcd-default.toml --disks-back 5 --parallel 4` | 8 | 28 ms | 2.2 to 4.0 s | 233 ms | 0.1.20 | 2 | 2026-12-24 20:32 |
| [etcd-halfway.json](etcd-halfway.json) | `blackout run cases/etcd-default.toml --halfway --no-writeback --parallel 8 --only XKK,KXK,KKX,XXX` | 4 | 51 ms | 3.0 to 4.2 s | 214 ms | 0.1.20 | 2 | 2026-12-24 21:23 |
| [etcd-no-fsync.json](etcd-no-fsync.json) | `blackout run cases/etcd-no-fsync.toml --times 3 --parallel 4` | 24 | 62 ms | 1.8 to 6.7 s | 1226 ms | 0.1.20 | 2 | 2026-12-24 20:17 |
| [etcd-second-cut.json](etcd-second-cut.json) | `blackout run cases/etcd-default.toml --then 3 --no-writeback --parallel 8` | 56 | 30 to 402 ms | 1.2 to 7.2 s | 2852 ms | 0.1.20 | 2 | 2026-12-24 19:10 |
| [etcd-two-back.json](etcd-two-back.json) | `blackout run cases/etcd-default.toml --disks-back 5 --only KBB,BKB,BBK --times 5 --parallel 3` | 15 | 37 ms | 1.3 to 7.1 s | 941 ms | 0.1.20 | 2 | 2026-12-24 20:37 |
| [etcd-two-workers.json](etcd-two-workers.json) | `blackout run cases/etcd-default.toml --no-writeback --parallel 8` | 8 | 25 ms |  |  | 0.1.19 | 2 | 2026-12-24 11:37 |
| [etcd.json](etcd.json) | `blackout run cases/etcd-default.toml --moments 3 --between 5 --no-writeback --parallel 4` | 24 | 41 to 73 ms | 1.5 to 6.5 s | 1454 ms | 0.1.20 | 2 | 2026-12-24 19:41 |
| [immudb-first-seconds.json](immudb-first-seconds.json) | `blackout run cases/immudb-first-seconds.toml --times 3 --parallel 2` | 6 | 18 ms | 1.3 to 1.9 s | 9 ms | 0.1.22 | 2 | 2026-12-27 01:28 |
| [immudb-repaired.json](immudb-repaired.json) | `blackout run cases/immudb-first-seconds.toml --times 3 --parallel 2 --add /usr/sbin/immudb=immudb-fixed` | 6 | 19 ms | 1.5 to 2.0 s | 12 ms | 0.1.22 | 2 | 2026-12-27 02:02 |
| [influxdb3-halfway.json](influxdb3-halfway.json) | `blackout run cases/influxdb3.toml --halfway --no-writeback --only X --parallel 2` | 16 | 26 ms |  |  | 0.1.20 | 1 | 2026-12-24 21:51 |
| [influxdb3-no-writeback.json](influxdb3-no-writeback.json) | `blackout run cases/influxdb3.toml --moments 2 --between 5 --no-writeback --parallel 2` | 4 | 21 to 25 ms | 1.8 to 1.9 s | 69 ms | 0.1.20 | 2 | 2026-12-24 21:40 |
| [influxdb3.json](influxdb3.json) | `blackout run cases/influxdb3.toml --moments 3 --between 7 --times 2 --parallel 2` | 12 | 18 to 29 ms | 2.1 to 3.0 s | 27 ms | 0.1.20 | 1 | 2026-12-24 19:36 |
| [kafka-flush-always-halfway.json](kafka-flush-always-halfway.json) | `blackout run cases/kafka-flush-always.toml --halfway --no-writeback --parallel 2 --only XKK,XXX` | 20 | 29 ms | 1.8 to 3.6 s | 6452 ms | 0.1.20 | 2 | 2026-12-24 22:25 |
| [kafka-flush-always.json](kafka-flush-always.json) | `blackout run cases/kafka-flush-always.toml --moments 2 --between 40 --parallel 2` | 16 | 36 to 73 ms | 0.7 to 7.5 s | 12715 ms | 0.1.20 | 2 | 2026-12-24 19:52 |
| [kafka.json](kafka.json) | `blackout run cases/kafka.toml --moments 3 --between 40 --parallel 2` | 24 | 21 to 34 ms | 0.8 to 9.2 s | 9397 ms | 0.1.20 | 2 | 2026-12-24 22:58 |
| [nats-careless.json](nats-careless.json) | `blackout run cases/nats-sync-always.toml --careless 1500 --parallel 4` | 8 |  | 1.6 to 3.2 s | 792 ms | 0.1.20 | 2 | 2026-12-24 20:12 |
| [nats-default-halfway.json](nats-default-halfway.json) | `blackout run cases/nats-default.toml --halfway --no-writeback --only XXX --parallel 4` | 14 | 28 ms |  |  | 0.1.20 | 1 | 2026-12-24 21:39 |
| [nats-default.json](nats-default.json) | `blackout run cases/nats-default.toml --moments 3 --between 7 --parallel 4` | 24 | 21 to 33 ms | 1.3 to 4.2 s | 1294 ms | 0.1.20 | 1 | 2026-12-24 19:22 |
| [nats-just-written-out.json](nats-just-written-out.json) | `blackout run cases/nats-default.toml --parallel 8` | 8 | 24 ms |  |  | 0.1.19 | 1 | 2026-12-24 09:16 |
| [nats-no-writeback.json](nats-no-writeback.json) | `blackout run cases/nats-default.toml --only KKK,XXX --no-writeback --parallel 2` | 2 | 40 ms | 3.1 s | 1088 ms | 0.1.20 | 2 | 2026-12-24 20:50 |
| [nats-one-behind.json](nats-one-behind.json) | `blackout run cases/nats-one-behind.toml --moments 2 --between 7 --times 3 --parallel 4` | 48 | 22 to 36 ms | 1.0 to 4.5 s | 691 ms | 0.1.20 | 1 | 2026-12-24 20:44 |
| [nats-one-moment.json](nats-one-moment.json) | `blackout run cases/nats-default.toml --parallel 8 --out quickstart.json` | 8 | 32 ms | 1.8 to 3.5 s | 16 ms | 0.1.20 | 1 | 2026-12-25 04:52 |
| [nats-sync-always-halfway.json](nats-sync-always-halfway.json) | `blackout run cases/nats-sync-always.toml --halfway --no-writeback --parallel 8 --only XKK,KXK,KKX,XXX` | 16 | 44 ms | 2.1 to 6.6 s | 2175 ms | 0.1.20 | 2 | 2026-12-24 21:28 |
| [nats-sync-always-no-writeback.json](nats-sync-always-no-writeback.json) | `blackout run cases/nats-sync-always.toml --no-writeback --parallel 4` | 8 | 50 ms | 1.1 to 3.0 s | 1437 ms | 0.1.20 | 2 | 2026-12-24 20:45 |
| [nats-sync-always.json](nats-sync-always.json) | `blackout run cases/nats-sync-always.toml --moments 3 --between 7 --parallel 4` | 24 | 31 to 71 ms | 1.8 to 5.8 s | 1551 ms | 0.1.20 | 2 | 2026-12-24 19:54 |
| [qdrant-halfway.json](qdrant-halfway.json) | `blackout run cases/qdrant.toml --halfway --no-writeback --parallel 4 --only XKK,XXX` | 28 | 35 ms | 1.8 to 6.0 s | 1070 ms | 0.1.20 | 2 | 2026-12-24 22:08 |
| [qdrant-one.json](qdrant-one.json) | `blackout run cases/qdrant-one.toml --moments 3 --between 5 --no-writeback --parallel 3` | 6 | 23 to 39 ms | 1.7 to 3.2 s | 28 ms | 0.1.20 | 2 | 2026-12-24 21:42 |
| [qdrant-three.json](qdrant-three.json) | `blackout run cases/qdrant.toml --moments 5 --between 4 --no-writeback --parallel 3 --only KKK,XKK,KXK,KKX,XXX` | 25 | 31 to 57 ms | 1.7 to 7.3 s | 4360 ms | 0.1.20 | 2 | 2026-12-24 21:22 |
| [rqlite.json](rqlite.json) | `blackout run cases/rqlite.toml --moments 2 --between 5 --no-writeback --parallel 4` | 16 | 37 to 59 ms | 1.1 to 6.5 s | 1297 ms | 0.1.20 | 2 | 2026-12-24 21:08 |
| [surrealdb-halfway.json](surrealdb-halfway.json) | `blackout run cases/surrealdb.toml --halfway --no-writeback --parallel 4 --only X` | 2 | 22 ms |  |  | 0.1.20 | 2 | 2026-12-24 22:05 |
| [surrealdb.json](surrealdb.json) | `blackout run cases/surrealdb.toml --moments 3 --between 5 --no-writeback --parallel 3` | 6 | 22 to 46 ms | 2.7 to 6.1 s | 62 ms | 0.1.20 | 2 | 2026-12-24 21:17 |
| [virtax-control-behind.json](virtax-control-behind.json) | `blackout run cases/virtax-control-behind.toml --then 2 --no-writeback --parallel 1 --only KXK-KKK,KXK-XKK,KXK-XKX,KXK-XXX,KKX-XKK,KKX-XXK,KKX-XXX,XKK-XKK,XKK-KXK,XKK-KXX,XKK-XXX --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 11 | 26 to 69 ms | 1.9 to 3.3 s | 274 ms | 0.1.20 | 1 | 2026-12-24 20:18 |
| [virtax-control-held-0.1.18-again.json](virtax-control-held-0.1.18-again.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --only XKX --times 3 --parallel 1 --add /usr/local/bin/virtax-control=virtax-control-0.1.18` | 3 |  |  |  | 0.1.19 | 1 | 2026-12-24 11:30 |
| [virtax-control-held-0.1.18-at-once.json](virtax-control-held-0.1.18-at-once.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --only XKX --times 3 --parallel 1` | 3 |  |  |  | 0.1.19 | 1 | 2026-12-24 10:24 |
| [virtax-control-held-0.1.18.json](virtax-control-held-0.1.18.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --parallel 1 --add /usr/local/bin/virtax-control=virtax-control-0.1.18` | 8 |  |  |  | 0.1.19 | 1 | 2026-12-24 10:18 |
| [virtax-control-held-0.1.19.json](virtax-control-held-0.1.19.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --parallel 1` | 8 |  |  |  | 0.1.19 | 1 | 2026-12-24 10:26 |
| [virtax-control-stalled-0.1.18.json](virtax-control-stalled-0.1.18.json) | `blackout run cases/virtax-control-stalled.toml --moments 2 --only XKK,KXK,KKX --times 3 --parallel 1 --add /usr/local/bin/virtax-control=virtax-control-0.1.18` | 18 | 32 to 50 ms | 2.2 to 3.0 s | 20 ms | 0.1.20 | 1 | 2026-12-24 20:33 |
| [virtax-control-stalled-0.1.20.json](virtax-control-stalled-0.1.20.json) | `blackout run cases/virtax-control-stalled.toml --moments 2 --only XKK,KXK,KKX --times 3 --parallel 1 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 18 | 50 to 68 ms | 2.5 to 2.9 s | 114 ms | 0.1.20 | 1 | 2026-12-24 20:26 |
| [virtax-control-two-leaders.json](virtax-control-two-leaders.json) | `blackout run cases/virtax-control-two-leaders.toml --times 2 --parallel 2 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 16 | 27 ms | 1.9 to 4.5 s | 819 ms | 0.1.20 | 2 | 2026-12-24 21:17 |
| [virtax-control-two-servers.json](virtax-control-two-servers.json) | `blackout run cases/virtax-control.toml --moments 4 --between 10 --no-writeback --parallel 8 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 32 | 44 to 67 ms | 1.5 to 7.5 s | 1319 ms | 0.1.20 | 2 | 2026-12-24 20:59 |
| [virtax-control.json](virtax-control.json) | `blackout run cases/virtax-control.toml --moments 4 --between 10 --no-writeback --parallel 1 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 32 | 32 to 74 ms | 1.7 to 3.9 s | 556 ms | 0.1.20 | 1 | 2026-12-24 20:03 |
