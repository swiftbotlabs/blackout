# Our reports once more, on virtax 0.1.21

**The same [on 0.1.22](0.1.22.md) and [on 0.1.23](0.1.23.md). The last one, #1992, is repaired [on 0.1.26](0.1.26.md). All seven hold [on 0.1.28](0.1.28.md), and [on 0.1.30](0.1.30.md).**

What the steps of [our seven reports](../../README.md#what-it-found-in-virtax) printed on 25 December 2026 on virtax 0.1.21 (build 8c7846ee18fee6db). The clusters were new: one with a single server, and one with two workers. All hosts are virtual machines with Ubuntu 26.04, and times are in UTC. Six of the seven faults are repaired. **#1992 is not.** In the third etcd run below, the last line that the recorder had flushed is missing. That is not the fault of #2009 but a limit that virtax documents, and [it can cost a confirmed write](../../README.md#when-a-virtax-worker-fails).

## [#2009](https://github.com/boxd-sh/virtax/issues/2009)

The steps of the report three times, on two workers. w1 loses its power (`sysrq b`). Then [`tests/live_worker.py`](../../tests/live_worker.py) three times, with n2 and n3 of an etcd cluster on w1.

```
=== 2026-12-25T12:12:15Z  #2009 report.sh, try 1
A writes a file and flushes it:   8a7095c1c23bfadc311fe6b16d950582  /file
The point of A is ready, B has flushed its line 43, and w1 loses its power.
A:                                8a7095c1c23bfadc311fe6b16d950582  /file
A machine from the point on w0:    8a7095c1c23bfadc311fe6b16d950582  /file
A machine from the point on w1:    8a7095c1c23bfadc311fe6b16d950582  /file
The last line of B's log:         44
A, asked to move to w0:            (Worker: w0)
=== 2026-12-25T12:14:50Z  #2009 report.sh, try 2
A writes a file and flushes it:   8a7095c1c23bfadc311fe6b16d950582  /file
The point of A is ready, B has flushed its line 43, and w1 loses its power.
A:                                8a7095c1c23bfadc311fe6b16d950582  /file
A machine from the point on w0:    8a7095c1c23bfadc311fe6b16d950582  /file
A machine from the point on w1:    8a7095c1c23bfadc311fe6b16d950582  /file
The last line of B's log:         43
A, asked to move to w0:            (Worker: w0)
=== 2026-12-25T12:17:26Z  #2009 report.sh, try 3
A writes a file and flushes it:   8a7095c1c23bfadc311fe6b16d950582  /file
The point of A is ready, B has flushed its line 43, and w1 loses its power.
A:                                8a7095c1c23bfadc311fe6b16d950582  /file
A machine from the point on w0:    8a7095c1c23bfadc311fe6b16d950582  /file
A machine from the point on w1:    8a7095c1c23bfadc311fe6b16d950582  /file
The last line of B's log:         44
A, asked to move to w0:            (Worker: w0)
=== 2026-12-25T12:20:01Z  #2009 etcd, n2 and n3 on w1, try 1
[12:20:01] preparing docker.io/library/busybox:1.37
[12:20:31] preparing gcr.io/etcd-development/etcd:v3.6.6
[12:21:21] the cluster runs: {'n1': 'w0', 'n2': 'w1', 'n3': 'w1', 'client': 'w0'}
[12:21:55] w1 loses its power, after 2464 acknowledged writes
[12:22:23] n2 runs again, 28 s after the cut
[12:22:23] n3 runs again, 28 s after the cut
n2, n3 on the worker that lost its power: kept all 2800
the recorder's disk: {'flushed_and_told': 19675, 'on_the_disk_after': 19675, 'lost': 0, 'lost_seconds': 0, 'per_second': 231}
=== 2026-12-25T12:22:32Z  #2009 etcd, n2 and n3 on w1, try 2
[12:22:54] the cluster runs: {'n1': 'w0', 'n2': 'w1', 'n3': 'w1', 'client': 'w0'}
[12:23:30] w1 loses its power, after 2448 acknowledged writes
[12:24:00] n2 runs again, 31 s after the cut
[12:24:00] n3 runs again, 31 s after the cut
n2, n3 on the worker that lost its power: kept all 2848
the recorder's disk: {'flushed_and_told': 6940, 'on_the_disk_after': 6940, 'lost': 0, 'lost_seconds': 0, 'per_second': 146}
=== 2026-12-25T12:24:09Z  #2009 etcd, n2 and n3 on w1, try 3
[12:24:31] the cluster runs: {'n1': 'w0', 'n2': 'w1', 'n3': 'w1', 'client': 'w0'}
[12:25:04] w1 loses its power, after 2427 acknowledged writes
[12:25:34] n2 runs again, 30 s after the cut
[12:25:35] n3 runs again, 30 s after the cut
n2, n3 on the worker that lost its power: kept all 2848
the recorder's disk: {'flushed_and_told': 9137, 'on_the_disk_after': 9136, 'lost': 1, 'lost_seconds': 0.01, 'per_second': 198}
```

## [#2017](https://github.com/boxd-sh/virtax/issues/2017)

The script of the report 13 times, on w0 and w1 at the same time, each with the services of its own. A line names the services that were stopped. "crash" is a killed `virtax-storage`, and no name means that `virtax-worker` and `virtax-storage` were both stopped.

```
=== 2026-12-25T12:01:29Z  #2017 pair.py w0, captures 1, services virtax-storage
the machine: flushed 279, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_388b4297e1116cf7aaeb is ready
  a machine from it: flushed 2354, of these not on the disk: 0
the machine: flushed 28276, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:03:06Z  #2017 pair.py w0, captures 1, services virtax-storage
the machine: flushed 2302, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_bc96ed00925a921ec537 is ready
  a machine from it: flushed 5023, of these not on the disk: 0
the machine: flushed 36742, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:04:37Z  #2017 pair.py w0, captures 1, services crash
the machine: flushed 609, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_f54c095b1fc23617b5ea is ready
  a machine from it: flushed 3044, of these not on the disk: 0
the machine: flushed 25017, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:06:10Z  #2017 pair.py w0, captures 1, services 
the machine: flushed 3423, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_2ba81caf71f9e786cce7 is ready
  a machine from it: flushed 6036, of these not on the disk: 0
the machine: flushed 36215, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:07:37Z  #2017 pair.py w0, captures 1, services 
the machine: flushed 2144, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_324c125bc3cce4aef34c is ready
  a machine from it: flushed 5244, of these not on the disk: 0
the machine: flushed 34577, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:09:08Z  #2017 pair.py w0, captures 2, services crash
the machine: flushed 508, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_567401903a7bbdbb12e3 is ready
  a machine from it: flushed 2958, of these not on the disk: 0
pnt_667d172627744180e1c5 is ready
  a machine from it: flushed 3098, of these not on the disk: 0
the machine: flushed 22598, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:10:41Z  #2017 pair.py w0, captures 2, services 
the machine: flushed 4896, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_23d077e040d20998dbf5 is ready
  a machine from it: flushed 7647, of these not on the disk: 0
pnt_4a4abae1e98a5b3b5f95 is ready
  a machine from it: flushed 7521, of these not on the disk: 0
the machine: flushed 55338, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:01:29Z  #2017 pair.py w1, captures 1, services virtax-storage
the machine: flushed 219, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_3e66a95311335285abd9 is ready
  a machine from it: flushed 1907, of these not on the disk: 0
the machine: flushed 33824, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:03:01Z  #2017 pair.py w1, captures 1, services crash
the machine: flushed 1843, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_30eed3946eaef1998793 is ready
  a machine from it: flushed 5022, of these not on the disk: 0
the machine: flushed 33859, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:04:30Z  #2017 pair.py w1, captures 1, services crash
the machine: flushed 1433, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_58fc6f018295429fb8c0 is ready
  a machine from it: flushed 3770, of these not on the disk: 0
the machine: flushed 24169, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:05:57Z  #2017 pair.py w1, captures 1, services 
the machine: flushed 1215, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_7b20db8d9ae9cc71305e is ready
  a machine from it: flushed 4575, of these not on the disk: 0
the machine: flushed 35051, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:07:35Z  #2017 pair.py w1, captures 2, services crash
the machine: flushed 1465, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_f874f0d49dcc2be13ae1 is ready
  a machine from it: flushed 4415, of these not on the disk: 0
pnt_2e82aa4ab63934067c61 is ready
  a machine from it: flushed 4330, of these not on the disk: 0
the machine: flushed 35465, of these not on the disk: 0
20 s after a stop with force it is stopped
=== 2026-12-25T12:09:07Z  #2017 pair.py w1, captures 2, services 
the machine: flushed 827, of these not on the disk: 0
30 s later it is running, and waits for: None
pnt_7c5b043557312ec04241 is ready
  a machine from it: flushed 2422, of these not on the disk: 0
pnt_d9069ee7b6c9dc8c2758 is ready
  a machine from it: flushed 2392, of these not on the disk: 0
the machine: flushed 22288, of these not on the disk: 0
20 s after a stop with force it is stopped
```

## [#1992](https://github.com/boxd-sh/virtax/issues/1992), still there

The steps of the report six times, on one worker with an empty pool of 14 GiB: a machine whose writes wait for room is stopped with `--force`, and given 60 seconds. "ended with 124" is that limit. The program is the released machine process, `virtax-vmm`.

```
=== 2026-12-25T12:00:18Z  #1992 stop20b.sh, six forced stops
12:00:18 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:00:23 machine processes that are ready: c27766035640 c27766035640
12:00:23 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:02:15 RESULT a: program c27766035640 ; 1 writers, waited 0 s, in flight (reads writes):  0 1 ; the forced stop ended with 124 after 60034 ms; machine NOT removed, disk NOT removed
12:02:35 a machine is still there: restarting the storage server
12:04:31 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:07:00 RESULT b: program c27766035640 ; 1 writers, waited 30 s, in flight (reads writes):  0 1 ; the forced stop ended with 124 after 60019 ms; machine NOT removed, disk NOT removed
12:07:20 a machine is still there: restarting the storage server
12:09:16 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:11:29 RESULT c: program c27766035640 ; 2 writers, waited 10 s, in flight (reads writes):  0 2 ; the forced stop ended with 124 after 60014 ms; machine NOT removed, disk NOT removed
12:11:49 a machine is still there: restarting the storage server
12:13:45 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:15:48 RESULT d: program c27766035640 ; 8 writers, waited 10 s, in flight (reads writes):  0 8 ; the forced stop ended with 124 after 60018 ms; machine NOT removed, disk NOT removed
12:16:08 a machine is still there: restarting the storage server
12:18:04 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:20:07 RESULT e: program c27766035640 ; 1 writers, waited 0 s, in flight (reads writes):  0 1 ; the forced stop ended with 124 after 60017 ms; machine NOT removed, disk NOT removed
12:20:27 a machine is still there: restarting the storage server
12:22:23 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:24:31 RESULT f: program c27766035640 ; 1 writers, waited 0 s, in flight (reads writes):  0 1 ; the forced stop ended with 124 after 60034 ms; machine NOT removed, disk NOT removed
12:24:51 a machine is still there: restarting the storage server
12:26:47 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
```

## #1992 with our change

The same, with a `virtax-vmm` built from the tag v0.1.21 with [our change](../../patches/1992-forced-stop.diff).

```
=== 2026-12-25T12:38:59Z  #1992 with the change: stop20b.sh, six forced stops
12:39:19 a machine is still there: restarting the storage server
12:41:16 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:41:21 machine processes that are ready:
12:41:21 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:42:17 RESULT a: program 2208d234ecfa ; 1 writers, waited 0 s, in flight (reads writes):  0 1 ; the forced stop ended with 0 after 885 ms; machine removed, disk removed
12:42:17 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:43:47 RESULT b: program 2208d234ecfa ; 1 writers, waited 30 s, in flight (reads writes):  0 1 ; the forced stop ended with 0 after 687 ms; machine removed, disk removed
12:43:47 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:44:56 RESULT c: program 2208d234ecfa ; 2 writers, waited 10 s, in flight (reads writes):  0 2 ; the forced stop ended with 0 after 1316 ms; machine removed, disk removed
12:44:56 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:46:05 RESULT d: program 2208d234ecfa ; 8 writers, waited 10 s, in flight (reads writes):  0 8 ; the forced stop ended with 0 after 1133 ms; machine removed, disk removed
12:46:05 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:46:57 RESULT e: program 2208d234ecfa ; 1 writers, waited 0 s, in flight (reads writes):  0 1 ; the forced stop ended with 0 after 577 ms; machine removed, disk removed
12:46:57 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
12:47:54 RESULT f: program 2208d234ecfa ; 1 writers, waited 0 s, in flight (reads writes):  0 1 ; the forced stop ended with 0 after 701 ms; machine removed, disk removed
12:47:54 clean: local   14 GiB  0 B   14 GiB  14 GiB  worker-0 0 B of 14 GiB
```

## [#1991](https://github.com/boxd-sh/virtax/issues/1991)

What the storage server needs while no, one, two, four and eight writes wait for room in the pool, over 10 seconds each.

```
=== 2026-12-25T12:30:28Z  #1991 spin3.sh
no writes           4.2% of one CPU,      376 switches/s:  tokio-rt-worker 2%
12:31:41
1 write waits       4.1% of one CPU,      479 switches/s:  virtax-clean-ly 1%  virtax-blk-io 1%  tokio-rt-worker 2%
2 writes wait       3.9% of one CPU,      571 switches/s:  virtax-blk-io 1%  tokio-rt-worker 1%
4 writes wait       4.5% of one CPU,      680 switches/s:  virtax-clean-ly 1%  virtax-blk-io 2%  tokio-rt-worker 1%
8 writes wait       6.4% of one CPU,      942 switches/s:  virtax-clean-ly 1%  virtax-blk-io 3%  tokio-rt-worker 2%
8, once more        6.7% of one CPU,      908 switches/s:  virtax-clean-ly 1%  virtax-blk-io 3%  tokio-rt-worker 2%
```

## [#2004](https://github.com/boxd-sh/virtax/issues/2004)

Three control nodes on one host, without a worker. "busy" is the case of the report, "idle" the one that was always refused.

```
=== 2026-12-25T12:28:27Z  #2004 hang.py busy, try 1
n3 leads, 8 threads make networks
the two others are killed
a change asked 10 s later, after 9 s: ['Unavailable: no control node is leading right now']
with the two others back, after 9 s: ['Unavailable: no control node is leading right now']
=== 2026-12-25T12:28:56Z  #2004 hang.py busy, try 2
n2 leads, 8 threads make networks
the two others are killed
a change asked 10 s later, after 9 s: ['Unavailable: no control node is leading right now']
with the two others back, after 9 s: ['Unavailable: no control node is leading right now']
=== 2026-12-25T12:29:25Z  #2004 hang.py busy, try 3
n2 leads, 8 threads make networks
the two others are killed
a change asked 10 s later, after 9 s: ['Unavailable: no control node is leading right now']
with the two others back, after 9 s: ['Unavailable: no control node is leading right now']
=== 2026-12-25T12:29:54Z  #2004 hang.py idle
n2 leads, 0 threads make networks
the two others are killed
a change asked 10 s later, after 9 s: ['Unavailable: no control node is leading right now']
with the two others back, after 9 s: ['Unavailable: no control node is leading right now']
```

## [#1998](https://github.com/boxd-sh/virtax/issues/1998)

The example of the report, and then many times with a pause between `exec` and `end()`.

```
=== 2026-12-25T12:28:05Z  #1998 end.py
[Output(bytes=b'Linux\n'), Exited(code=0)]
=== 2026-12-25T12:28:12Z  #1998 end-race.py 40
    0 s between exec and end(), 40 tries: {'fine': 40}; then: {"(b'Linux\\n', 0)": 40}
 0.02 s between exec and end(), 40 tries: {'fine': 40}; then: {"(b'Linux\\n', 0)": 40}
  0.1 s between exec and end(), 40 tries: {'fine': 40}; then: {"(b'Linux\\n', 0)": 40}
  0.5 s between exec and end(), 5 tries: {'fine': 5}; then: {"(b'Linux\\n', 0)": 5}
virtax 0.1.21 grpcio 1.86.1 python 3.14.4
```

## [#1982](https://github.com/boxd-sh/virtax/issues/1982)

etcd's image as it is, 15 seconds after its start, and how commands end.

```
          ID: mch_36344a3919f71f995292
        Kind: oci
Architecture: x86-64
       Phase: running
      Worker: worker-0
  Processors: 1 of at most 1
=== 2026-12-25T12:27:19Z  #1982 workdir2.sh
--- busybox -- sh -c sleep 2; exit 3
{"phase":"stopped","ended":{"code":3},"waiting":null}
{"phase":"stopped","ended":{"code":3},"waiting":null}
{"phase":"stopped","ended":{"code":3},"waiting":null}
--- busybox --workdir /nope -- sh -c sleep 2; exit 3
{"phase":"stopped","ended":{"code":3},"waiting":null}
{"phase":"stopped","ended":{"code":3},"waiting":null}
{"phase":"stopped","ended":{"code":3},"waiting":null}
--- busybox -- sh -c exit 0
{"phase":"stopped","ended":{"code":0},"waiting":null}
{"phase":"stopped","ended":{"code":0},"waiting":null}
{"phase":"stopped","ended":{"code":0},"waiting":null}
--- busybox -- /no/such/program
{"phase":"stopped","ended":{"code":127},"waiting":null}
{"phase":"stopped","ended":{"code":127},"waiting":null}
{"phase":"stopped","ended":{"code":127},"waiting":null}
No machines.
=== 2026-12-25T12:27:40Z  #1982 ended.py
--- exit 3 after 3 s
11.3s create answered Arrived
11.3s ('running', 'running', None, None)
14.3s ('running', 'stopped', EndedCode(code=3), None)
14.6s ('stopped', 'stopped', EndedCode(code=3), None)
--- the same in a folder that is not there
11.1s create answered Arrived
11.1s ('running', 'running', None, None)
14.1s ('running', 'stopped', EndedCode(code=3), None)
14.4s ('stopped', 'stopped', EndedCode(code=3), None)
--- no such program
11.4s create answered Arrived
11.4s ('running', 'running', None, None)
11.7s ('stopped', 'stopped', EndedCode(code=127), None)
--- exit 0 at once
11.5s create answered Arrived
11.5s ('running', 'stopped', EndedCode(code=0), None)
11.8s ('stopped', 'stopped', EndedCode(code=0), None)
```
