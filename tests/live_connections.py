"""Do the TCP connections of a cluster live on in a fork of it? Unlike the other tests, this one needs a virtax cluster:

    python tests/live_connections.py cases/nats-default.toml

It boots the cluster of a case and forks it while the client writes. Then it compares what the kernel of each machine said
of its connections just before with what the kernel of its fork says ten seconds later. The case's image has to have `cat`."""
import asyncio
import sys
from pathlib import Path
from typing import NamedTuple

import virtax

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from blackout.board import say  # noqa: E402
from blackout.case import SUBNET, load  # noqa: E402
from blackout.clean import sweep  # noqa: E402
from blackout.lab import Lab, Running  # noqa: E402
from blackout.run import until_it_writes  # noqa: E402

RUN = "live-connections"
INSIDE = bytes(map(int, reversed(SUBNET.split(".")))).hex().upper()  # the cluster's own addresses, as /proc/net/tcp has them


class Kernel(NamedTuple):
    """What the kernel of a machine says of TCP."""
    sockets: dict[tuple[str, str], str]  # of each open connection inside the cluster, by the two ends
    unconfirmed: int  # connections with data that the other end has not confirmed
    counted: dict[str, int]  # events since the machine was booted


def read(text: str) -> Kernel:
    rows = [line.split() for line in text.splitlines()]
    mine = [r for r in rows if len(r) > 9 and r[3] == "01" and INSIDE in r[1] and INSIDE in r[2]]  # 01 is ESTABLISHED
    names, values = (r[1:] for r in rows if r[0] == "Tcp:")
    return Kernel({(r[1], r[2]): r[9] for r in mine}, sum(int(r[4].split(":")[0], 16) > 0 for r in mine), dict(zip(names, map(int, values))))


async def main(path: str) -> bool:
    case = load(path)
    async with virtax.AsyncClient() as v:
        lab = Lab(v, case, HERE / "build" / "blackout-agent", RUN, say)

        async def look(cluster: Running) -> dict[str, Kernel]:
            texts = await asyncio.gather(*(lab.exec(m, ["cat", "/proc/net/tcp", "/proc/net/tcp6", "/proc/net/snmp"]) for m in cluster.machines.values()))
            return dict(zip(cluster.machines, map(read, texts)))

        try:
            source = await lab.boot()
            await until_it_writes(lab, source)
            await asyncio.sleep(10)
            before = await look(source)
            moment = await lab.freeze(source)
            fork = await lab.fork(moment, "K" * case.servers, await lab.network("fork"))
            await asyncio.sleep(2)
            first = await look(fork)
            await asyncio.sleep(8)
            after = await look(fork)
        finally:
            await sweep(v, {RUN}, say)
    well = True
    for name, was in before.items():
        now, since = after[name], {what: n - was.counted[what] for what, n in after[name].counted.items()}
        same = sum(now.sockets.get(ends) == socket for ends, socket in was.sockets.items())
        print(f"{name}: {same} of {len(was.sockets)} connections are in the fork too, with the same ports and the same socket in the kernel; "
              f"{since['ActiveOpens'] + since['PassiveOpens']} opened since, {since['EstabResets']} reset, {now.unconfirmed} with data that the other end has not confirmed; "
              f"in the last 8 seconds {now.counted['InSegs'] - first[name].counted['InSegs']} segments came in and {now.counted['OutSegs'] - first[name].counted['OutSegs']} went out")
        well &= same == len(was.sockets) > 0
    return well


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main(sys.argv[1])) else 1)
