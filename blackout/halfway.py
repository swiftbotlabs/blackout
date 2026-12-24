"""A power cut while Linux is writing out what a server had not flushed. It does that by itself, in an order that no program
can rely on, so the disk can have the new state of one file and the old one of another."""
from __future__ import annotations

from .files import by_file, grouped
from .lab import LONGEST, Lab, Moment

MOST = 8  # steps in which the files are written out; of more files, whole folders at a time


async def written_out(lab: Lab, moment: Moment, servers: list[str]) -> tuple[list[list[str]], dict[tuple[int, int], dict[str, str]]]:
    """The files that these servers had not flushed, in the steps in which they are written out, and the disks of the
    servers after some of the steps: (0, 3) are the disks when the first three had been done and no others.

    They are done from the first to the last, and on other forks from the last to the first. So for every two steps there
    is a disk with the first of them and without the second, and one with the second and without the first."""
    files = grouped(list(by_file(await lab.in_time(lab.unflushed(moment, servers), LONGEST))), MOST)
    down, up = [await lab.in_time(lab.flushed(moment, servers, steps), LONGEST) for steps in (files, files[:0:-1])]
    disks = {(0, done): after for done, after in enumerate(down, 1)}
    return files, disks | {(len(files) - done, len(files)): after for done, after in enumerate(up, 1)}
