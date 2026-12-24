# Results

Every file is what one run of blackout wrote, with everything each future did. `blackout show FILE` prints it as a table.

- **All paused after:** how long it took until every machine stood still, for the first to the last moment.
- **Apart:** how long servers that kept running did not hear each other after the fork, over all futures.
- **held.json** is what a run with `--hold` had written: it names the frozen moment that `--again` goes back to.
- **consul-mine** is Consul's main branch (f0d9b47) with the one line of [consul-node-id.diff](consul-node-id.diff), and **consul-orig** is the same without it.

| File | Command | Futures | All paused after | Apart | Workers | Ran at (UTC) |
|---|---|---|---|---|---|---|
| [consul-first-seconds.json](consul-first-seconds.json) | `blackout run cases/consul-first-seconds.toml --parallel 3` | 8 | 46 ms | 0.4 to 1.3 s | 1 | 2026-12-24 11:03 |
| [consul-mine.json](consul-mine.json) | `blackout run cases/consul-first-seconds.toml --parallel 8 --add /bin/consul=../consul-mine` | 8 | 22 ms | 0.7 to 2.0 s | 2 | 2026-12-24 11:41 |
| [consul-no-writeback.json](consul-no-writeback.json) | `blackout run cases/consul.toml --moments 2 --between 5 --no-writeback --parallel 4` | 16 | 43 to 47 ms | 0.5 to 4.3 s | 1 | 2026-12-24 10:55 |
| [consul-orig.json](consul-orig.json) | `blackout run cases/consul-first-seconds.toml --parallel 8 --add /bin/consul=../consul-orig` | 8 | 25 ms | 1.1 to 1.6 s | 2 | 2026-12-24 11:44 |
| [consul.json](consul.json) | `blackout run cases/consul.toml --moments 2 --between 5 --parallel 4` | 16 | 42 to 45 ms | 1.1 to 4.0 s | 1 | 2026-12-24 11:09 |
| [etcd-disks-back.json](etcd-disks-back.json) | `blackout run cases/etcd-default.toml --disks-back 5 --parallel 4` | 8 | 98 ms | 2.2 to 6.6 s | 1 | 2026-12-24 11:23 |
| [etcd-no-fsync.json](etcd-no-fsync.json) | `blackout run cases/etcd-no-fsync.toml --times 3 --parallel 4` | 24 | 37 ms | 0.9 to 3.8 s | 1 | 2026-12-24 10:38 |
| [etcd-two-workers.json](etcd-two-workers.json) | `blackout run cases/etcd-default.toml --no-writeback --parallel 8` | 8 | 25 ms | 1.6 to 3.9 s | 2 | 2026-12-24 11:37 |
| [etcd.json](etcd.json) | `blackout run cases/etcd-default.toml --moments 3 --between 5 --no-writeback --parallel 4` | 24 | 39 to 65 ms | 0.9 to 5.1 s | 1 | 2026-12-24 10:30 |
| [influxdb3-no-writeback.json](influxdb3-no-writeback.json) | `blackout run cases/influxdb3.toml --moments 2 --between 5 --no-writeback --parallel 2` | 4 | 27 to 28 ms |  | 1 | 2026-12-24 11:14 |
| [influxdb3.json](influxdb3.json) | `blackout run cases/influxdb3.toml --moments 3 --between 7 --times 2 --parallel 2` | 12 | 19 to 36 ms |  | 1 | 2026-12-24 08:42 |
| [nats-careless.json](nats-careless.json) | `blackout run cases/nats-sync-always.toml --careless 1500 --parallel 4` | 8 |  | 1.2 to 4.0 s | 1 | 2026-12-24 08:27 |
| [nats-default.json](nats-default.json) | `blackout run cases/nats-default.toml --moments 3 --between 7 --parallel 4` | 24 | 28 to 34 ms | 0.5 to 6.4 s | 1 | 2026-12-24 08:17 |
| [nats-just-written-out.json](nats-just-written-out.json) | `blackout run cases/nats-default.toml --parallel 8` | 8 | 24 ms | 1.0 to 5.2 s | 1 | 2026-12-24 09:16 |
| [nats-no-writeback.json](nats-no-writeback.json) | `blackout run cases/nats-default.toml --only KKK,XXX --no-writeback --parallel 2` | 2 | 59 ms | 3.9 s | 1 | 2026-12-24 09:40 |
| [nats-one-behind.json](nats-one-behind.json) | `blackout run cases/nats-one-behind.toml --moments 2 --between 7 --times 3 --parallel 4` | 48 | 26 to 27 ms | 0.3 to 3.7 s | 1 | 2026-12-24 08:59 |
| [nats-one-moment.json](nats-one-moment.json) | `blackout run cases/nats-default.toml --parallel 8` | 8 | 29 ms | 1.1 to 4.3 s | 1 | 2026-12-24 09:21 |
| [nats-sync-always-no-writeback.json](nats-sync-always-no-writeback.json) | `blackout run cases/nats-sync-always.toml --no-writeback --parallel 4` | 8 | 41 ms | 0.7 to 1.8 s | 1 | 2026-12-24 11:18 |
| [nats-sync-always.json](nats-sync-always.json) | `blackout run cases/nats-sync-always.toml --moments 3 --between 7 --parallel 4` | 24 | 22 to 49 ms | 0.6 to 6.7 s | 1 | 2026-12-24 08:50 |
| [qdrant-one.json](qdrant-one.json) | `blackout run cases/qdrant-one.toml --moments 3 --between 5 --no-writeback --parallel 3` | 6 | 27 to 37 ms |  | 1 | 2026-12-24 11:16 |
| [rqlite.json](rqlite.json) | `blackout run cases/rqlite.toml --moments 2 --between 5 --no-writeback --parallel 4` | 16 | 25 to 36 ms | 1.0 to 5.3 s | 1 | 2026-12-24 10:48 |
| [surrealdb.json](surrealdb.json) | `blackout run cases/surrealdb.toml --moments 3 --between 5 --no-writeback --parallel 3` | 6 | 49 to 74 ms |  | 1 | 2026-12-24 11:04 |
| [virtax-control-behind.json](virtax-control-behind.json) | `blackout run cases/virtax-control-behind.toml --then 2 --no-writeback --parallel 1 --only KXK-KKK,KXK-XKK,KXK-XKX,KXK-XXX,KKX-XKK,KKX-XXK,KKX-XXX,XKK-XKK,XKK-KXK,XKK-KXX,XKK-XXX --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 11 | 31 to 50 ms | 0.3 to 0.6 s | 1 | 2026-12-24 10:03 |
| [virtax-control-held-0.1.18-again.json](virtax-control-held-0.1.18-again.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --only XKX --times 3 --parallel 1 --add /usr/local/bin/virtax-control=virtax-control-0.1.18` | 3 |  |  | 1 | 2026-12-24 11:30 |
| [virtax-control-held-0.1.18-at-once.json](virtax-control-held-0.1.18-at-once.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --only XKX --times 3 --parallel 1` | 3 |  |  | 1 | 2026-12-24 10:24 |
| [virtax-control-held-0.1.18.json](virtax-control-held-0.1.18.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --parallel 1 --add /usr/local/bin/virtax-control=virtax-control-0.1.18` | 8 |  | 0.6 to 1.1 s | 1 | 2026-12-24 10:18 |
| [virtax-control-held-0.1.19.json](virtax-control-held-0.1.19.json) | `blackout run cases/virtax-control-stalled.toml --again held.json --parallel 1` | 8 |  | 0.3 to 0.8 s | 1 | 2026-12-24 10:26 |
| [virtax-control-stalled-0.1.18.json](virtax-control-stalled-0.1.18.json) | `blackout run cases/virtax-control-stalled.toml --moments 2 --only XKK,KXK,KKX --times 3 --parallel 1 --add /usr/local/bin/virtax-control=virtax-control-0.1.18` | 18 | 50 to 260 ms | 0.4 to 1.6 s | 1 | 2026-12-24 09:25 |
| [virtax-control-stalled-0.1.19.json](virtax-control-stalled-0.1.19.json) | `blackout run cases/virtax-control-stalled.toml --moments 2 --only XKK,KXK,KKX --times 3 --parallel 1 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 18 | 36 to 49 ms | 0.3 to 2.9 s | 1 | 2026-12-24 09:39 |
| [virtax-control-two-leaders.json](virtax-control-two-leaders.json) | `blackout run cases/virtax-control-two-leaders.toml --times 2 --parallel 2 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 16 | 30 ms | 0.3 to 0.6 s | 2 | 2026-12-24 11:48 |
| [virtax-control.json](virtax-control.json) | `blackout run cases/virtax-control.toml --moments 4 --between 10 --no-writeback --parallel 1 --add /usr/local/bin/virtax-control=/usr/local/bin/virtax-control` | 32 | 19 to 49 ms | 0.1 to 1.9 s | 1 | 2026-12-24 09:48 |
