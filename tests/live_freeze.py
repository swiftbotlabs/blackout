"""Is a freeze one instant when the server is busy, and how long does the cluster stand still for it? Unlike the other
tests, this one needs a virtax cluster:

    python tests/live_freeze.py cases/etcd-default.toml --clusters 4 --rounds 12 --out freeze.json

It boots the cluster of a case several times. While their clients write as fast as they can, all of these clusters are
frozen at the same moment, over and over, in three ways that take turns. After each freeze blackout's own check wakes up a
fork of every machine and asks whether anybody had received what nobody had sent. The clusters stand still for as long as
that takes, and run for three seconds before the next freeze."""
import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import replace
from pathlib import Path

import virtax

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from blackout.board import say  # noqa: E402
from blackout.case import load  # noqa: E402
from blackout.clean import sweep  # noqa: E402
from blackout.lab import Lab, Moment, Running  # noqa: E402
from blackout.run import until_it_writes  # noqa: E402

RUN = "live-freeze"
WAYS = {"alone": "capture all, asked for at the same moment",
        "early": "pause all, capture all, let go",
        "stored": "pause all, capture all, let go when every snapshot is stored: blackout"}


async def stop(lab: Lab, source: Running) -> None:
    await asyncio.gather(*(lab.v.machine.pause(m, wait=True) for m in source.machines.values()))


async def freeze(lab: Lab, source: Running, way: str) -> tuple[Moment, float | None]:
    """One freeze, and for how many milliseconds machines of the cluster were paused for it."""
    if way == "stored":
        moment = await lab.freeze(source)
        return moment, moment.times["stood_still_ms"]
    names, machines, began = list(source.machines), list(source.machines.values()), time.monotonic()
    if way == "early":
        await stop(lab, source)
    points = await asyncio.gather(*(lab.v.machine.capture(m, name=f"{lab.run} {n}", labels=lab.labels) for n, m in zip(names, machines)))
    if way == "early":
        await lab.go_on(source)
    still = 1000 * (time.monotonic() - began) if way == "early" else None
    points = await asyncio.gather(*(lab.v.point.ready(p) for p in points))
    return Moment(dict(zip(names, points)), {}, on={n: m.on for n, m in source.machines.items() if m.on}), still


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("case")
    p.add_argument("--clusters", type=int, default=4)
    p.add_argument("--rounds", type=int, default=12)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    case = replace(load(args.case), writers=8, every_ms=1)
    seen: list[dict] = []
    async with virtax.AsyncClient() as v:
        labs = [Lab(v, case, HERE / "build" / "blackout-agent", f"{RUN}-{n}", lambda what, n=n: say(f"cluster {n}: {what}")) for n in range(1, args.clusters + 1)]
        together = asyncio.Barrier(args.clusters)

        async def one(number: int, lab: Lab) -> None:
            source = await lab.boot()
            await until_it_writes(lab, source)
            for turn in range(args.rounds):
                for way in [*WAYS, *WAYS][turn % len(WAYS):][:len(WAYS)]:
                    async with together:
                        pass
                    moment, still = await freeze(lab, source, way)
                    await stop(lab, source)
                    await lab.check(moment)
                    seen.append({"cluster": number, "round": turn + 1, "way": way, "stood_still_ms": still and round(still, 1),
                                 "directions_checked": moment.checked, "orphans": moment.orphans})
                    await lab.forget(moment)
                    await lab.go_on(source)
                    await asyncio.sleep(3)
                if number == 1:
                    say(f"round {turn + 1} of {args.rounds} is over")

        version = await v.cluster.version()
        try:
            async with asyncio.TaskGroup() as group:
                for n, lab in enumerate(labs, 1):
                    group.create_task(one(n, lab))
        finally:
            args.out.write_text(json.dumps({"case": case.name, "clusters": args.clusters, "writers": case.writers, "virtax": version.build,
                                            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "ways": WAYS, "freezes": seen}, indent=1) + "\n")
            await sweep(v, {lab.run for lab in labs}, say)
    for way, words in WAYS.items():
        those = [s for s in seen if s["way"] == way and s["directions_checked"]]
        stood = [s["stood_still_ms"] for s in those if s["stood_still_ms"]]
        print(f"{words}\n    {sum(not s['orphans'] for s in those)} of {len(those)} were one instant"
              + (f"; the cluster stood still for {statistics.median(stood) / 1000:.2f} s in the middle of all, {max(stood) / 1000:.1f} s at most" if stood else ""))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
