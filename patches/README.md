# Repairs of virtax

These are the changes that we proposed with [our reports](../README.md#what-it-found-in-virtax), each in one file with its tests. Each of them is already in its report on GitHub; here they are in one place, ready to apply. They change virtax's own source, so each is under the licence of the files that it changes.

| Repair | Its tests | Without the repair | With it | What virtax did, and where its own repair goes further |
|---|---|---|---|---|
| [1991-waiting-writes.diff](1991-waiting-writes.diff) for [#1991](https://github.com/boxd-sh/virtax/issues/1991) | Three, with one, two and eight writes that wait for room in the pool | Eight waiting writes wake each other 139,215 times in two seconds (3.03 s of CPU) | 884 times (0.08 s) | Repaired in 0.1.20 "as you proposed". Their version also tells the push and the cleaner at once of a first wait and of a larger one |
| [1992-forced-stop.diff](1992-forced-stop.diff), and [for 0.1.22 and 0.1.23](1992-forced-stop-0.1.22.diff), for [#1992](https://github.com/boxd-sh/virtax/issues/1992) | One | On 0.1.20 and on 0.1.21 a machine with a write that waits for room in the pool has not stopped 60 seconds after `--force`, 6 of 6 times each. The same on 0.1.22 and 0.1.23, 6 of 6 times each | It has stopped after 0.7 to 1.7 seconds on 0.1.20 and after 0.6 to 1.3 seconds on 0.1.21, 6 of 6 times each, and after 0.4 to 1.3 seconds on 0.1.22 and 0.1.23, 6 of 6 times each | The maintainer had released a repair of this in 0.1.20. It gives such a write up when the machine process hangs up, but that process waits for an answer first, and the answer waits for the write. [We sent this change](https://github.com/boxd-sh/virtax/issues/1992#issuecomment-8055738557) on 25 December. It hangs up without asking. 0.1.26 repairs it with [a change of the maintainer's own](https://github.com/boxd-sh/virtax/pull/2729), which we did not write |
| [2004-majority-lost.diff](2004-majority-lost.diff) for [#2004](https://github.com/boxd-sh/virtax/issues/2004) | One | A change gets no answer in the 20 seconds that the test waits, 8 of 8 times | The change is refused within 30 ms, 27 of 27 times | Repaired in 0.1.20 "as you proposed". Their version also covers the wait on the founding lock and a leader that was just elected, and never lets a cluster of one control node refuse itself |
| [2009-worker-power-loss.diff](2009-worker-power-loss.diff) for [#2009](https://github.com/boxd-sh/virtax/issues/2009) | Four, which play a power loss: they note what every file holds when it is synced, and put the files back to that | All four fail. An etcd cluster on such a worker lost 497 and 343 confirmed writes ([README](../README.md#when-a-virtax-worker-fails)) | All four pass. The same etcd test lost nothing, twice | Confirmed, and repaired in 0.1.21 with a repair of their own. A worker gives back all that the pool has there. Only the last milliseconds of flushes can still be gone, a documented limit that cost the etcd test one confirmed write in one of nine runs ([README](../README.md#when-a-virtax-worker-fails)). It covers the case that ours leaves open (a layer frozen just before the power loss), and it checks copies left by earlier builds instead of trusting them |
| [2017-capture-while-storage-restarts.diff](2017-capture-while-storage-restarts.diff) for [#2017](https://github.com/boxd-sh/virtax/issues/2017) | Five: four fail without the repair, and the fifth is a control that passes either way | A point is ready but lacks 16 to 368 flushed writes, five of five tries. With two captures the machine loses its disk | Nothing missing in any of those cases | Repaired in 0.1.21, "along the lines you describe". Nothing was missing there in 13 of 13 tries. Theirs also sees to it that such a machine can always be stopped |

All tests of the crate that a repair changes passed with it as well: 276 of the storage engine for #1991, 1,089 of `virtax-cluster` for #2004, 429 and 440 of `virtax-storage` for #2009 and #2017. For #1992 it was every test of `virtax-vmm` that `cargo test` runs by itself; those that need `/dev/kvm` were left out. On 0.1.22 `cargo test -p virtax-vmm` [says](../results/reruns/tests-0.1.22.txt) 232 passed, 0 failed and 114 left out, and on 0.1.23 [it says](../results/reruns/tests-0.1.23.txt) 242, 0 and 111. It needs erofs-utils.

## Consul

[consul-3489-node-id.diff](consul-3489-node-id.diff) is for Consul, not for virtax: one line, with a test that fails without it. [The README says](../README.md#consul-and-its-empty-node-id) who described the fault before, and what was seen without and with the line.

## immudb and Dgraph

- [immudb-identifier.diff](immudb-identifier.diff), on immudb 1.12.5: the server's identifier is written to a temporary file, flushed, and renamed into place. [The tests of `pkg/server`](../results/immudb/tests.txt) pass with it. [What was seen without and with it](../README.md#immudb-does-not-start-again), and [our report](https://github.com/codenotary/immudb/issues/2190).
- [dgraph-snapshot.diff](dgraph-snapshot.diff), on Dgraph 25.5.2: the snapshot is synced before the log files below it are deleted. [The tests of `raftwal`](../results/dgraph/tests.txt) pass with it. [What was seen without and with it](../README.md#dgraph-does-not-start-again), and [our report](https://github.com/dgraph-io/dgraph/issues/9932).

## Base

Those for #1991, #2004 and #2009 were made on virtax's main branch at [c77de09](https://github.com/boxd-sh/virtax/commit/c77de09dc473728cb8afbb53398091414eccc8ff) (24 December, after 0.1.19), and also apply to the tag v0.1.19. Those for #1992 and #2017 were made on main at [29f5383](https://github.com/boxd-sh/virtax/commit/29f53836edd998a25ee6ca6dd8ad66c9b3f6311c), which is 0.1.20. #2017's also applies to c77de09, and #2009's to 0.1.20. #1991's and #2004's do not apply to 0.1.20, because it has their repairs already. To 0.1.21 ([defc4b8](https://github.com/boxd-sh/virtax/commit/defc4b8)) only #1992's applies, and it does so as it is: the four others are repaired there. In 0.1.22 ([16cf28c](https://github.com/boxd-sh/virtax/commit/16cf28c)) the lines around it have changed, so [1992-forced-stop-0.1.22.diff](1992-forced-stop-0.1.22.diff) is the same change, line for line, made for that tag. It applies to v0.1.23 ([5e2917f](https://github.com/boxd-sh/virtax/commit/5e2917f)) as it is.

## To try one

```sh
git clone https://github.com/boxd-sh/virtax && cd virtax
git checkout c77de09dc473728cb8afbb53398091414eccc8ff          # for 1991, 2004 and 2009
git apply ../blackout/patches/2009-worker-power-loss.diff
cargo test -p virtax-storage --test engine power               # four tests pass
git checkout -- worker/storage/src                             # the repair out, its tests in
cargo test -p virtax-storage --test engine power               # all four fail
```

| Repair | Its tests, once the diff is applied |
|---|---|
| 1991 | `cargo test -p virtax-storage --test engine without_spinning` |
| 1992 | `cargo test -p virtax-vmm --lib a_machine_s_end`, on 29f5383, or on 16cf28c with the diff for 0.1.22. The test calls what the repair adds, so it can't be built without it |
| 2004 | `cargo test -p virtax-cluster --test proposing refuses_changes` |
| 2009 | `cargo test -p virtax-storage --test engine power` |
| 2017 | `cargo test -p virtax-storage --test engine -- was_away away_again captured_before no_record_of`, on 29f5383 |

To see the tests of #1991 or #2017 fail, put back `worker/storage/src` in the same way; for #2004 it is `cluster/src`.
