"""What a server had written and its disk did not have: its files as they are in a fork of it, where the kernel still holds
in memory what was written, against those on a copy of its disk."""
from __future__ import annotations

from base64 import b64decode
from posixpath import commonpath, dirname
from typing import AbstractSet, Any

PIECE, SUM = 4096, 8  # the agent says eight bytes for every 4 KiB of a file, all zero for one of zeros
PATH = 4096  # no path on Linux is longer
MOST = 20_000  # files that the agent tells of


def contents(said: dict[str, Any]) -> dict[str, tuple[int, bytes]]:
    """What a machine says of its files: how large each is, and the sums of its pieces."""
    files = {path: (int(file["size"]), b64decode(file["sums"])) for path, file in said["files"].items()}
    if len(files) > MOST:
        raise ValueError(f"{len(files)} files are more than the agent tells of")
    if any(not path.startswith("/") or not 0 <= size < 1 << 63 for path, (size, _) in files.items()):
        raise ValueError("no file has such a name or size")
    return files


def compare(memory: dict[str, Any], disk: dict[str, Any], but: AbstractSet[str] = frozenset()) -> list[dict[str, Any]]:
    """The files that are not the same on both sides, those that differ the most first, `but` for some. A file that did
    not change since the server started is on neither side, so one that is only in the memory is not on the disk, or is
    there as the image had it."""
    found, mine, its = [], contents(memory), contents(disk)
    for path in (mine.keys() | its.keys()) - but:
        (size, here), (on_disk, there) = (side.get(path, (0, b"")) for side in (mine, its))
        long = max(len(here), len(there))
        here, there = here.ljust(long, b"\0"), there.ljust(long, b"\0")
        if apart := [at for at in range(0, long, SUM) if here[at:at + SUM] != there[at:at + SUM]]:
            first = apart[0] // SUM * PIECE
            found.append({"file": path, "size": size if path in mine else None, "on_disk": on_disk if path in its else None,
                          "differs": min(len(apart) * PIECE, max(size, on_disk) - first), "from": first})
    return sorted(found, key=lambda f: (-f["differs"], f["file"]))


def amount(least: int, most: int) -> str:
    """How much, in the unit of the larger of two numbers: 286 to 294 KB."""
    size, unit = next((size, unit) for size, unit in ((1e6, "MB"), (1e3, "KB"), (1, "bytes")) if most >= 0.9995 * size or size == 1)
    low, high = (f"{n / size:.{1 if unit == 'MB' else 0}f}" for n in (least, most))
    return f"{high} {unit}" if low == high else f"{low} to {high} {unit}"


def span(many: list[int]) -> str:
    """How many files: 4 files, or 4 to 7 files."""
    least, most = min(many), max(many)
    return f"{most if least == most else f'{least} to {most}'} file{'s' * (most != 1)}"


def by_file(servers: dict[str, dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """What differs by file and then by server. Servers of one cluster have the same files, as a rule."""
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for name, server in servers.items():
        for f in server["files"]:
            found.setdefault(f["file"], {})[name] = f
    return dict(sorted(found.items(), key=lambda one: (-max(f["differs"] for f in one[1].values()), one[0])))


def grouped(files: list[str], few: int, up: int = 0) -> list[list[str]]:
    """A few groups of files: each file by itself or, if they are too many, those of a folder together, or of the folder
    that their folders are in, and so on. So many steps `up` it begins."""
    at = ["/" + file[:PATH].lstrip("/") for file in files]  # the folder of "///x" is "///", and so is the folder of that
    while True:
        groups: dict[str, list[str]] = {}
        for place, file in zip(at, files):
            groups.setdefault(place, []).append(file)
        if up <= 0 and len(groups) <= few:
            return list(groups.values())
        at, up = [dirname(place) for place in at], up - 1


def short(file: str, most: int = 121) -> str:
    """A name for a line of a table. A program can call its file anything, and nothing it chose looks like a line of ours."""
    name, half = " ".join(file.split()), most // 2
    return name if len(name) <= most else f"{name[:half]}…{name[-half:]}"


def named(files: list[str], most: int = 3, folders: int = 6) -> list[str]:
    """These files, each by its name or, if they are more, by the number in each folder."""
    if len(files) <= most:
        return [short(file) for file in files]
    return [short(some[0]) if len(some) == 1 else f"{len(some)} files in {short(commonpath(some))}" for some in grouped(files, folders, up=1)]


def told(servers: dict[str, dict[str, Any]], most: int = 3) -> list[str]:
    """What these servers had not flushed, in a few lines."""
    lines, found = [], by_file(servers)
    for file, there in list(found.items())[:most]:
        differs, sizes = [f["differs"] for f in there.values()], [f["size"] or 0 for f in there.values()]
        if not any(sizes):
            much = "removed, and there again"
        elif all(n >= size for n, size in zip(differs, sizes)):
            much = "all " + amount(min(sizes), max(sizes))
        else:
            much = f"{amount(min(differs), max(differs))} of {amount(min(sizes), max(sizes))}"
        lines.append(f"{much}  {short(file)}" + (f"  at {' and '.join(there)}" if len(there) < len(servers) else ""))
    if rest := set(list(found)[most:]):
        sums = [sum(f["differs"] for f in server["files"] if f["file"] in rest) for server in servers.values()]
        lines.append(f"{amount(min(sums), max(sums))} in {len(rest)} more file" + "s" * (len(rest) > 1))
    if over := max(server["over"] for server in servers.values()):
        lines.append(f"unknown for {over} file{'s' * (over > 1)}, too large to be compared")
    return lines
