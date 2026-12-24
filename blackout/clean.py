"""What runs make in the cluster carries a label with the run's name. This finds it by that, and removes it."""
from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any, Awaitable, Callable, Container

import virtax

RUN, IMAGE = "blackout.run", "blackout.image"
IMAGES = "prepared images"  # what the disks labelled IMAGE are called in a list of runs
PATIENCE = 60  # seconds in which something that is removed has to be gone; it takes one or two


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


async def gone(name: str, work: Awaitable[Any], say: Callable[[str], None]) -> bool | None:
    """Removes something, and answers whether it is gone; None when it still was not after a long time."""
    try:
        async with asyncio.timeout(PATIENCE):
            await work
        return True
    except virtax.VirtaxError as error:
        say(f"{name} is not removed yet: {error}")
        return False
    except TimeoutError:
        say(f"{name} is not removed yet, after {PATIENCE} s")
        return None


async def end(v: virtax.AsyncClient, machine) -> None:
    """Of a machine only its own disk goes with it: another one it has was attached by somebody."""
    if (machine.phase, machine.wanted) != ("stopped", "stopped"):  # it may be stopped still, on its way to running
        await v.machine.stop(machine, force=True, wait=True)
    await v.machine.remove(machine, disks="boot")


async def sweep(v: virtax.AsyncClient, runs: set[str], say: Callable[[str], None], but: Container[str] = ()) -> bool:
    """Removes everything these runs made, in whatever state a failure left it, but the points and disks named, and says
    whether all of it is gone. When a run is stopped, requests on their way may still make something, so one look that
    finds nothing is not enough."""
    async def all_of(find: Callable[[], Awaitable[Any]], remove: Callable[[Any], Awaitable[Any]]) -> list[bool | None]:
        try:
            things = [thing for thing in await find() if owner(thing) in runs and thing.id not in but]
        except virtax.VirtaxError as error:
            say(f"what is left cannot be listed: {error}")
            return [False]
        return await asyncio.gather(*(gone(thing.name or thing.id, remove(thing), say) for thing in things))

    for look in range(6):
        if look:
            await asyncio.sleep(1)
        # Points go together with the machines made from them: when the pool is full, a machine cannot stop before its
        # last writes have room, and it is the points that hold it. A disk or a network that something uses cannot go.
        machines, points = await asyncio.gather(all_of(v.machine.list, lambda m: end(v, m)), all_of(v.point.list, v.point.remove))
        went = [*machines, *points, *await all_of(lambda: v.disk.list(unused=True), v.disk.remove), *await all_of(v.network.list, v.network.remove)]
        if look and not went:
            return True
        if None in went and True not in went:  # what is left does not go now, however long one waits
            return False
    return False
