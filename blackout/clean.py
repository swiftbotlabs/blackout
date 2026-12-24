"""What runs make in the cluster carries a label with the run's name. This finds it by that, and removes it."""
from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any, Callable, Container

import virtax

RUN, IMAGE = "blackout.run", "blackout.image"
IMAGES = "prepared images"  # what the disks labelled IMAGE are called in a list of runs


def owner(thing) -> str | None:
    """The run that made a machine, point, disk or network; None for what is not blackout's."""
    return thing.labels.get(RUN) or (IMAGES if thing.labels.get(IMAGE) else None)


async def left(v: virtax.AsyncClient) -> dict[str, Counter[str]]:
    """What is there of every run, those still going on among them: how many of each kind."""
    kinds: dict[str, Any] = {"machines": v.machine, "points": v.point, "disks": v.disk, "networks": v.network}
    there: dict[str, Counter[str]] = {}
    for kind, things in zip(kinds, await asyncio.gather(*(of.list() for of in kinds.values()))):
        for thing in things:
            if run := owner(thing):
                there.setdefault(run, Counter())[kind] += 1
    return there


async def sweep(v: virtax.AsyncClient, runs: set[str], say: Callable[[str], None], but: Container[str] = ()) -> int:
    """Removes everything these runs made, in whatever state a failure left it, but the points and disks named, and says
    how many things there were. Of a machine only its own disk goes with it: another one it has was attached by somebody."""
    async def quiet(work) -> None:
        try:
            await work
        except virtax.VirtaxError as error:
            say(f"left behind: {error}")

    async def end(machine) -> None:
        if machine.phase != "stopped":
            await v.machine.stop(machine, force=True, wait=True)
        await v.machine.remove(machine, disks="boot")

    # In this order: a point or a disk that something still uses cannot go.
    steps: list[tuple[Any, Any]] = [(v.machine.list, end), (v.point.list, v.point.remove),
                                    (lambda: v.disk.list(unused=True), v.disk.remove), (v.network.list, v.network.remove)]
    found = 0
    for find, remove in steps:
        things = [thing for thing in await find() if owner(thing) in runs and thing.id not in but]
        found += len(things)
        await asyncio.gather(*(quiet(remove(thing)) for thing in things))
    return found
