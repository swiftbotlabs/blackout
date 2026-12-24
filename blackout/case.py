"""A case: which database, how its servers run, what the client writes, and when to freeze."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUBNET = "10.200.0"
CLIENT = "client"
LEADER, FOLLOWER = "leader", "follower"  # in `stalled`: the server that leads at that moment, or one that does not


@dataclass(frozen=True)
class Case:
    name: str
    image: str
    servers: int
    memory_mb: int
    command: tuple[str, ...]
    files: dict[str, str]
    driver: str
    urls: str
    writers: int
    every_ms: int
    warm_seconds: float
    settle_seconds: int
    answer_within: int
    behind: tuple[str, ...] = field(default=())
    behind_seconds: float = 0
    stalled: tuple[str, ...] = field(default=())
    stalled_seconds: float = 0
    add: dict[str, Path] = field(default_factory=dict)
    secret: tuple[str, ...] = field(default=())
    lazy: bool = False  # the servers' kernels write nothing to disk by themselves; the run says so, not the case's file
    calls: dict[str, Any] = field(default_factory=dict)

    @property
    def nodes(self) -> list[str]:
        return [f"n{i}" for i in range(1, self.servers + 1)]

    def inner(self, node: str) -> str:
        return f"{SUBNET}.{100 if node == CLIENT else int(node[1:])}"

    def fill(self, text: str, node: str) -> str:
        """Puts a server's own words in: {name}, {ip}, {id}, which is 2 for n2, and {each:...} for one entry per server,
        joined by commas."""
        def each(found: re.Match[str]) -> str:
            return ",".join(self.fill(found[1].replace("<", "{").replace(">", "}"), n) for n in self.nodes)
        text = re.sub(r"\{each:([^{}]*)\}", each, text)
        return text.replace("{name}", node).replace("{ip}", self.inner(node)).replace("{id}", node.removeprefix("n"))


def load(path: str | Path, add: dict[str, Path] | None = None, made: bool = False) -> Case:
    """Reads a case. `add` puts files of this computer in the image: those the case needs, and any other. A case by itself
    takes files from its own folder only, so that one from somebody else cannot send what it likes into the cluster. A
    cluster that is made already needs no files any more."""
    raw = tomllib.loads(Path(path).read_text())
    db, client, freeze = raw["database"], raw["client"], raw["freeze"]
    here = Path(path).resolve().parent
    files = {inside: (here / file).resolve() for inside, file in db.get("add", {}).items()}
    if outside := [str(file) for file in files.values() if not file.is_relative_to(here)]:
        raise ValueError(f"the case may not take {', '.join(outside)}: it is not in the case's folder. Give it with --add")
    files |= add or {}
    if not made and (lacks := [inside for inside in db.get("needs", ()) if inside not in files]):
        raise ValueError("the case needs " + " and ".join(f"--add {inside}=FILE" for inside in lacks))
    calls = {k: client[k] for k in ("write", "read", "copy", "refused") if k in client}
    calls["setup"] = [{"call": step} if isinstance(step, str) else step for step in client.get("setup", ())]
    case = Case(
        name=raw["name"], image=db["image"], servers=db.get("servers", 3), memory_mb=db.get("memory_mb", 256),
        command=tuple(db["command"]), files=dict(db.get("files", {})), driver=client["driver"], urls=client["url"],
        writers=client.get("writers", 4), every_ms=client.get("every_ms", 50), warm_seconds=freeze["after_seconds"],
        settle_seconds=freeze.get("settle_seconds", 10), answer_within=freeze.get("answer_within_seconds", 60),
        behind=tuple(freeze.get("behind", ())), behind_seconds=freeze.get("behind_seconds", 0),
        stalled=tuple(freeze.get("stalled", ())), stalled_seconds=freeze.get("stalled_seconds", 0),
        add=files, secret=tuple(client.get("secret", ())), calls=calls,
    )
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}", case.name):
        raise ValueError("the name of a case is made of letters, digits, dots and dashes: files are called after it")
    if not 1 <= case.servers <= 7:
        raise ValueError("a case has 1 to 7 servers: every one more doubles the futures")
    if not 1 <= case.writers <= 8:
        raise ValueError("a case has 1 to 8 writers")
    if case.every_ms < 1:
        raise ValueError("every_ms is at least 1: a writer that is still waiting for an answer starts nothing new")
    if case.driver == "http" and (untold := {"write", "read", "copy"} - set(case.calls)):
        raise ValueError(f"the driver http needs to know how to {', '.join(sorted(untold))}")
    if unknown := (set(case.behind) | set(case.stalled) - {LEADER, FOLLOWER}) - set(case.nodes):
        raise ValueError(f"behind and stalled name servers the case does not have: {sorted(unknown)}")
    if FOLLOWER in case.stalled and (followers := len(case.stalled) - case.stalled.count(LEADER)) >= case.servers:
        raise ValueError(f"{case.servers} servers have fewer than {followers} followers")
    if case.stalled.count(LEADER) > 1 or LEADER in case.stalled and set(case.stalled) & set(case.nodes):
        raise ValueError("stalled names the leader once, and no server by its name beside it: that one could be the leader")
    if missing := [str(file) for file in case.add.values() if not file.is_file()]:
        raise ValueError(f"no such file to add: {', '.join(missing)}")
    return case


def futures(servers: int, cut: str = "X", twice: bool = False) -> list[str]:
    """Every way to cut the power: one letter per server, K keeps running, X loses power. Fewest cuts first. A server
    marked B loses power as X does, and its disk goes back in time as well. When the power goes twice, XKK-KXX is the
    future in which the first server loses it, and the two others when it is back."""
    words = ["".join(cut if bits >> i & 1 else "K" for i in range(servers)) for bits in range(1 << servers)]
    words.sort(key=lambda w: (servers - w.count("K"), [c == "K" for c in w]))
    return [f"{first}-{then}" for first in words[1:] for then in words] if twice else words


def chosen(only: str | None, every: list[str], moments: int) -> list[tuple[str, int]]:
    """The futures to live through, each with the number of its moment. XKK stands for that future of every moment, and
    XKK@2 for that of the second."""
    tries = []
    for wish in only.split(",") if only else every:
        word, at, moment = wish.partition("@")
        if word not in every:
            raise ValueError(f"no such future: {word}; there are {', '.join(every[:16])}" + (f" and {len(every) - 16} more" if every[16:] else ""))
        if at and moment not in map(str, range(1, moments + 1)):
            raise ValueError(f"no such moment: {wish}; there are {moments}")
        tries += [(word, n) for n in ([int(moment)] if at else range(1, moments + 1))]
    return tries


def smallest(words: list[str]) -> list[str]:
    """Of these futures, those that hold no smaller one of them: the cuts that matter."""
    cut = {w: {i for i, c in enumerate(w) if c not in "K-"} for w in words}
    return [w for w in words if not any(cut[o] < cut[w] for o in words)]
