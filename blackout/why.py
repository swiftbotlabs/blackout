"""Why did a power cut do harm? Something that a server had written may not have been flushed. The same cut is made
again, at the same instant, each time with other files flushed before it, until it is clear which flush was missing."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any, Awaitable, Callable, Sequence, TypeVar

from . import report
from .board import say
from .files import by_file, grouped
from .lab import LONGEST, Lab, LabError, Moment

FEW = 8  # groups of files that are told apart at a time: single files, or whole folders if there are more
PARTS = 4  # into which the files of one folder are parted then
SURE = 3  # so often at least a future goes well before blackout says which flush was missing

Disks = TypeVar("Disks")


class Inquiry:
    """Into one future of a moment that went wrong. `live` runs it once more, at a moment with other disks. If it
    is told to hurry, it gives servers that differ no time to agree when something is lost anyway."""

    def __init__(self, lab: Lab, moment: Moment, word: str, live: Callable[[Moment, bool], Awaitable[dict]], times: int, at_once: int) -> None:
        self.lab, self.moment, self.word, self.live, self.times, self.at_once = lab, moment, word, live, times, at_once
        self.dark = [name for name, fate in lab.fates(word) if fate != "K"]

    async def flushed(self, steps: Sequence[list[str] | None]) -> list[dict[str, str]]:
        return await self.lab.in_time(self.lab.flushed(self.moment, self.dark, steps), LONGEST)

    async def ends(self, disks: dict[str, str], times: int, hurry: bool = False) -> list[dict]:
        """How the future ends when the servers without power find these disks."""
        there = replace(self.moment, disks=self.moment.disks | disks)
        return await asyncio.gather(*(self.live(there, hurry) for _ in range(times)))

    async def kept(self, disks: dict[str, str]) -> bool:
        [end] = await self.ends(disks, 1, hurry=True)
        say(f"with some of them flushed: {report.told(end)}")
        if report.outcome(end) == "unknown":
            raise LabError(report.told(end))
        return report.outcome(end) == "kept"

    async def find_out(self, why: dict[str, Any]) -> None:
        """What the servers without power had written and not flushed, whether the future goes well when all of that was
        flushed, and if so, the fewest files that are enough. What is known goes into `why` at once."""
        why["servers"] = await self.lab.in_time(self.lab.unflushed(self.moment, self.dark), LONGEST)
        if not (files := list(by_file(why["servers"]))):
            return
        say(f"the same future once more, with {report.count(len(files), 'file')} flushed before the power goes")
        [disks] = await self.flushed([None])
        why["flushed"] = await self.ends(disks, self.times)
        if len(files) == 1 or {report.outcome(end) for end in why["flushed"]} != {"kept"}:
            return
        say("and again with only some of these files flushed, to find out which of them matter")
        some, disks = await narrow(files, self.flushed, self.kept, self.at_once)
        if len(some) < len(files):
            why["enough"] = {"files": some, "flushed": await self.ends(disks, max(SURE, self.times))}


async def fewest(groups: list[list[str]], flushed: Callable[[Sequence[list[str]]], Awaitable[list[Disks]]],
                 kept: Callable[[Disks], Awaitable[bool]], at_once: int = 1) -> tuple[list[list[str]], Disks]:
    """Some of these groups of files, so that a flush of theirs is enough and none of them can be left out, and the disks
    after it. A flush of all is enough, and one of none is not. `flushed` gives the disks after each of some steps, and
    `kept` runs a future on them; as many as `at_once` may do so side by side.

    The groups are flushed one after another. Between the last disks on which something is lost and the first on which
    nothing is, a group was flushed that is needed. Then the same once more, with this group before all others and
    without those that came after it, until the needed ones are enough."""
    needed: list[list[str]] = []
    least = 1  # of the groups that are not known to be needed, so many at least have to be flushed too
    while True:
        after = await flushed([sum(needed, []), *groups])
        most = len(groups)  # and so many are enough
        while least < most:
            known = least > 0  # if not, the needed ones alone may well be enough, and that is tried first
            tried = sorted({least + (most - least) * i // (at_once + known) for i in range(known, at_once + known)})
            well = await asyncio.gather(*(kept(after[n]) for n in tried), return_exceptions=True)  # none goes on alone
            for n, good in zip(tried, well):
                if isinstance(good, BaseException):
                    raise good
                if good:
                    most = n
                    break
                least = n + 1
        if most:
            needed = [*needed, groups[most - 1]]
        if most <= 1:
            return needed, after[most]
        groups, least = groups[:most - 1], 0


async def narrow(files: list[str], flushed: Callable[[Sequence[list[str]]], Awaitable[list[Disks]]],
                 kept: Callable[[Disks], Awaitable[bool]], at_once: int = 1) -> tuple[list[str], Disks]:
    """The files that matter. Of many files, first the folders that do, and then what in these matters, until every group
    is needed, or is a single file."""
    while True:
        groups = parts(files)
        needed, disks = await fewest(groups, flushed, kept, at_once)
        files = sum(needed, [])
        if len(needed) == len(groups) or len(files) == len(needed):
            return files, disks


def parts(files: list[str]) -> list[list[str]]:
    """A few groups of files: by folder or, if they are all in one, by their order."""
    if len(groups := grouped(files, FEW)) > 1:
        return groups
    each = -(-len(files) // PARTS)
    return [files[at:at + each] for at in range(0, len(files), each)]
