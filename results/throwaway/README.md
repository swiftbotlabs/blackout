# Our own runs of `throwaway/run.sh`

These are ours, on our machine: a fresh virtual machine with Ubuntu 26.04.1, Linux 7.0.0, 4 processors and 8 GB of memory, on a rented server. In it is a clean copy of this repository, and the one command `throwaway/run.sh --throwaway`. The files here, except those whose names begin with `failed`, are what it left on 27 December 2026 at 15:06 UTC, unchanged: four logs and the two raw results, [as it comes](quickstart.json) and [flushing each write](always.json). Whether you see the same on yours is what the script is for.

| 27 December, UTC | The virtual machine | Minutes | How it ended |
|---|---|---|---|
| 13:42 | 8 GB, at the same time as the next one | 26 | It did not go as it has to: without a power cut the cluster did not answer in time ([what it printed](failed-8-GB-verdict.txt)) |
| 13:42 | 16 GB, all eight futures at the same time | 19 | It did not go as it has to: four futures took longer than 10 minutes ([its log](failed-16-GB.txt)) |
| 14:09 | 8 GB, alone, as all from here on | 24 | It went as it has to. 2,363 of 4,799 confirmed writes lost as NATS comes, none when it flushes each write |
| 14:36 | 8 GB | 15 | It went as it has to. 2,368 of 4,840, and none |
| 14:51 | 8 GB | 13 | It went as it has to. 2,168 of 4,916, and none |
| 15:06 | 8 GB, the files here | 13 | It went as it has to. 2,100 of 4,852, and none |

Why the first two failed is not proven. We think that the rented server was too slow for two at once, but we did not record how busy it was. What is recorded: in the first, a frozen cluster was paused after 298 ms ([its raw result](failed-8-GB.json), `all_paused_after_ms`), and in the last after 30 ms. So the script now runs three futures at a time on any server, and when a run ends it says how much processor time the server's own host kept from it. The first five runs had the version before that line was added. Nothing else differs for 8 GB.
