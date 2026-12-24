# blackout

**Freeze a running database cluster, then cut the power to every combination of its servers from that same instant, and see which cuts lose data.**

@@RESULT@@

K keeps running, X loses power. Every line starts from the same frozen moment of the same running cluster, on [virtax](https://github.com/boxd-sh/virtax).

## Why

Replicated databases promise that a write they acknowledged survives a crash. Whether it does depends on which servers fail together, and at which moment. Tests usually kill servers at random and hope to hit the bad moment. If they do, the moment is gone, and nobody can ask what a different cut would have done.

A virtax point holds a machine's memory and its disks from one instant. That gives each server two futures:

- **K**: a fork of the point. The server goes on with its memory, as if nothing happened.
- **X**: a new machine that boots from a copy of the point's disk. Whatever was only in memory is gone, as after a power cut.

Three servers have eight combinations. blackout lives through all of them.

## Run it

You need a virtax cluster (one server is enough), Python 3.11 or later and Go 1.26 or later.

```sh
pip install virtax
export VIRTAX_API=... VIRTAX_API_KEY=...
./build.sh
python3 -m blackout run cases/nats-default.toml
```

| Option | What it does |
|---|---|
| `--only XXK,XXX` | only these futures |
| `--times 3` | lives through each future more than once; the same cut can end in more than one way |
| `--parallel 4` | more futures alive at the same time, if the workers have the memory |
| `--keep` | leaves the futures running, so you can look inside with `vx machine exec` |
| `--careless 1500` | freezes the machines one after another on purpose; the check has to object |

It exits with 0 when nothing was lost, 1 when something was, and 2 when it could not judge everything. `blackout clean` removes what a stopped run left behind.

To test your own setup, copy a file from `cases/`. It names an image, a command and the configuration files. The client speaks NATS JetStream and etcd; another database needs a driver with three functions in `agent/drivers.go`: `setup`, `write` and `readAll`.

## How it works

**One instant for the whole cluster.** The servers and the client that writes to them are separate machines, so capturing them one by one gives a picture that never existed: one machine remembers a message that the machine it came from has not sent yet. blackout pauses every machine, then captures every machine, then lets go. A paused machine sends nothing, so nobody can hold a message its sender's past does not contain. Messages in flight are lost, and TCP sends them again.

**It checks that, in every run.** Every packet between machines carries a number and a mark no other packet has. In each future, blackout asks the machines that kept their memory for the last packet they received, and asks the sender whether its past holds that packet with that mark. If not, the run says NOT CONSISTENT and exits with 2.

This matters. With `--careless 1500`, 4 of 8 directions failed the check, and NATS then found no leader for 60 seconds with **no power cut at all**. A careless snapshot invents a bug that the database does not have.

**Connections survive the fork.** Virtax gives every fork a new address, which would end every TCP connection the frozen programs hold. blackout puts a small overlay (`agent/overlay.go`, a TUN device over UDP) in each machine. The programs keep the addresses they had, and only the map from overlay address to virtax address changes. The same overlay cuts servers off from each other when a case asks for it.

**The client is part of the frozen moment.** It keeps the list of acknowledged writes in memory and is forked with it. Each future is judged by exactly what the client knew at the cut. Writes without an answer count as unknown, never as lost. A write is called lost only when it is still missing after the cluster has answered full reads for 10 seconds.

| virtax gives | blackout uses it for |
|---|---|
| point (memory and disks of one instant) | both futures of a server from one capture |
| pause, then capture while paused | one instant for the whole cluster |
| copy-on-write disks and memory | many futures of a cluster on a small server |
| networks | each future is alone; no copy can reach another |
| `exec` and `fs` inside machines | adding the agent to an image that has no shell |

## What it found

@@CASES@@

NATS says that JetStream relies on replication for this by default, and has an option, `sync_interval: always`. [Jepsen described the loss](https://jepsen.io/analyses/nats-2.12.1) in December 2025. We chose it because the answer is known: a tool like this should find it, should show exactly which cuts it takes, and should find nothing once the option is set.

## What it does not show

- **A power cut here means:** memory is gone, and the disk holds everything the machine had written to it. A disk that loses writes it had confirmed is not modelled, so a "kept" is not a promise for such a disk.
- One run tests one moment. Another moment can end in another way, so run it more than once.
- The runs above were made on a single worker inside a virtual machine. They say nothing about the speed of virtax or of the databases.

## Made during the hackathon

Everything in this repository was written during the virtax holiday hackathon, from 24 December 2026. It builds on the virtax Python SDK, the NATS Go client and `golang.org/x/sys`.

Related work: [Jepsen](https://jepsen.io) with [LazyFS](https://github.com/dsrhaslab/lazyfs) loses unflushed writes under a running database, one schedule at a time. The consistent cut goes back to Chandy and Lamport, 1985.

## Licence

Apache-2.0
