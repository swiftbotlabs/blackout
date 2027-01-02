"""One run: a cluster boots, takes writes and is frozen; then every future of that instant is run. Or the cluster is
one that an earlier run froze and held."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Iterable

import virtax

from . import report
from .board import Board, say
from .case import CLIENT, FOLLOWER, LEADER, Case, chosen, futures
from .halfway import written_out
from .lab import LONGEST, Lab, LabError, Moment, Running
from .why import Inquiry


WAITED = 5000  # milliseconds; a disk that does no write for longer, although some wait, is out of room
INQUIRY = 6 * LONGEST  # seconds in which it has to be found out which flush was missing


async def until_it_writes(lab: Lab, source: Running) -> None:
    """Waits until the cluster acknowledges writes, 20 more than it has."""
    async def state() -> dict:
        return await lab.ask(source.machines[CLIENT], "load", "state")
    first = now = await state()
    for _ in range(120):
        if now["acked"] >= first["acked"] + 20:
            return
        await lab.stay_up(source)
        await asyncio.sleep(1)
        now = await state()
    raise LabError(f"the cluster acknowledges nothing: {now}"[:600])


def held_still(case: Case, leads: str = "", through: str = "") -> list[str]:
    """The servers that `stalled` means now. A follower is one the client does not write through, if there is a choice:
    the client would stop too, and nothing would be on its way to the server that is held still."""
    followers = sorted((n for n in case.nodes if n != leads and n not in case.stalled), key=lambda n: n == through)
    return [leads if n == LEADER else followers.pop(0) if n == FOLLOWER else n for n in case.stalled]


async def bring_about(lab: Lab, case: Case, source: Running) -> list[str]:
    """Makes true what the case wants to be so at the freeze: servers that are behind, servers that are held still.
    Returns those held still."""
    if case.behind:
        await lab.cut_off(source, list(case.behind))
        say(f"{', '.join(case.behind)} cut off from the rest for {case.behind_seconds:g} s, so it is behind at the freeze")
        await asyncio.sleep(case.behind_seconds)
    if not case.stalled:
        return []
    now = await lab.ask(source.machines[CLIENT], "load", "leader") if {LEADER, FOLLOWER} & set(case.stalled) else {}
    stalled = held_still(case, **now)
    await lab.stall(source, stalled, True)
    say(f"{', '.join(stalled)} held still for {case.stalled_seconds:g} s before the freeze"
        + (f"; {now['leads']} leads, and the client writes through {now['through']}" if now else ""))
    await asyncio.sleep(case.stalled_seconds)
    return stalled


async def put_right(lab: Lab, case: Case, source: Running, stalled: list[str]) -> None:
    """Ends what the case wanted to be so at the freeze."""
    await lab.stall(source, stalled, False)
    if case.behind:
        await lab.cut_off(source, [])


async def freeze(lab: Lab, case: Case, source: Running, careless_ms: int | None, disks_back: float | None, stay: bool) -> Moment:
    stalled = await bring_about(lab, case, source)
    earlier = {}
    if disks_back:
        earlier = await lab.copy_disks(source)
        say(f"the servers' disks are kept as they are now, {disks_back:g} s before the freeze")
        await asyncio.sleep(disks_back)
    before = await lab.ask(source.machines[CLIENT], "load", "state")
    moment = await lab.in_time(lab.freeze(source, careless_ms, stay), LONGEST)
    moment.disks |= earlier
    moment.stalled = stalled
    say(f"frozen: all paused after {moment.times.get('all_paused_after_ms', 0):.0f} ms; "
        f"{before['acked']} writes acknowledged when the freeze was asked for")
    say("the writers kept going until everything had stopped, so each line below counts a few more")
    if before["unknown"] > case.writers:
        say(f"{before['unknown']} writes got no answer or were refused, the last one so: {before.get('last_refusal', '')[:300]}")
    if not stay:
        await put_right(lab, case, source, stalled)
    return moment


async def freeze_a_cluster(lab: Lab, case: Case, args) -> AsyncIterator[tuple[int, Moment]]:
    """Starts the cluster and freezes it as often as asked. In a hunt it stands still while the futures of a moment
    are run: they have the workers to themselves, and the client's list does not grow meanwhile."""
    source = await lab.in_time(lab.boot(), LONGEST)
    await until_it_writes(lab, source)
    say(f"the cluster takes writes; letting it run {case.warm_seconds:g} s")
    await asyncio.sleep(case.warm_seconds)
    stalled: list[str] = []
    for n in range(1, (args.hunt or args.moments) + 1):
        if n > 1:
            if args.hunt:
                await lab.go_on(source)
                await put_right(lab, case, source, stalled)
            await until_it_writes(lab, source)  # after a pause a cluster may have to find itself again
            await asyncio.sleep(args.between)
        moment = await freeze(lab, case, source, args.careless, args.disks_back, stay=bool(args.hunt))
        stalled = moment.stalled
        yield n, moment
    await lab.drop(source.network)


async def go_back(lab: Lab, held: list[dict], wanted: Iterable[int], add: dict[str, Path]) -> AsyncIterator[tuple[int, Moment]]:
    """The moments that an earlier run held, those that are wanted."""
    for n in wanted:
        say(f"back to moment {n} of {len(held)}" + (f"; servers that lose power come back with another {' and '.join(add)}" if add else ""))
        yield n, await lab.in_time(lab.back_to(held[n - 1], {inside: file.read_bytes() for inside, file in add.items()}), LONGEST)


async def live(lab: Lab, case: Case, moment: Moment, word: str, network: virtax.Network, now: Callable[[str], None], hurry: bool = False) -> dict:
    """Runs one future and judges it by the ledger of its own client. In a hurry the servers get no time to agree
    when something is lost."""
    cluster = await lab.fork(moment, word, network)
    kept = Running(network, dict(cluster.machines))
    if len(kept.machines) <= case.servers:
        now("the servers that lost power boot")
        await lab.boot_again(moment, word, cluster)
    now("the client reads everything back")
    at_cut = await lab.ask(cluster.machines[CLIENT], "load", "stop")
    verdict = await lab.ask(cluster.machines[CLIENT], "load", "check",
                            {"seconds": case.answer_within, "settle": case.settle_seconds, "hurry": hurry})
    servers = await lab.servers(cluster)
    waited = lab.waited(servers)
    result = {**verdict, "ended": lab.ended(servers, moment, kept), "unknown_at_cut": at_cut["unknown"], **cluster.woke}
    if moment.since:
        result["ended_between"] = moment.since.ended
        waited = {n: max(ms, moment.since.waited[n]) for n, ms in waited.items()}
    result["disk_waited_ms"] = waited
    if report.outcome(result) != "kept":  # the first thing to ask is what the servers said
        result["servers_said"] = {n: s.get("says", "") for n, s in servers.items()}
        if slow := [n for n, ms in waited.items() if ms > WAITED]:  # it was not the database's fault then
            result |= {"it_looked": report.told(result), "verdict": "failed",
                       "why": f"the disk of {report.listed(slow)} did no write for {max(waited.values()) / 1000:.0f} s although some were waiting: "
                              "is there room left in the pool and on the worker's own disk?"}
    return result


def failed(error: Exception) -> dict:
    """The result of a future that broke off."""
    expected = isinstance(error, (LabError, virtax.VirtaxError))
    return {"verdict": "failed", "why": str(error) if expected else f"{type(error).__name__}: {error}"}


def about(moment: Moment, n: int, first: str = "") -> dict:
    """What the result says of an instant: the n-th of the cluster, or one that came after a first power cut."""
    said = {"moment": n, "after": first, "stalled": moment.stalled, **{k: round(v, 1) for k, v in moment.times.items()},
            "directions_checked": moment.checked, "orphans": moment.orphans}
    if moment.since:
        said |= {"ended_before": moment.since.ended, "disk_waited_ms": moment.since.waited, **moment.since.woke}
    return said


def files(add: dict[str, Path]) -> dict[str, dict[str, str]]:
    """Which files were put in the image: their names alone would not say which build it was."""
    return {inside: {"file": str(file), "sha256": hashlib.sha256(file.read_bytes()).hexdigest()} for inside, file in add.items()}


def held_by(file: str, case: Case) -> dict:
    """The result of an earlier run of this case, with the moments it held."""
    result = report.read(file)
    if (result["case"], result["servers"], result["image"]) != (case.name, case.servers, case.image):
        raise ValueError(f"{file} is a result of {result['case']} with {result['servers']} servers of {result['image']}")
    if not result.get("held"):
        raise ValueError(f"{file} holds no moments: run the case with --hold")
    return result


def put(text: str, at: Path) -> None:
    """A new file takes the place of the old one when it is whole and flushed, so a full disk or a power cut leaves one of
    the two."""
    if at.is_symlink() or at.exists() and not at.is_file():  # /dev/stdout, for one
        at.write_text(text)
        return
    beside = at.with_name(at.name + ".new")
    try:
        with beside.open("w") as new:
            new.write(text)
            new.flush()
            os.fsync(new.fileno())
        beside.replace(at)
    except OSError:
        beside.unlink(missing_ok=True)
        raise


class Run:
    """The moments of one run, and what becomes of their futures. The result is written after each step, so that a run
    which is stopped keeps what it knows."""

    def __init__(self, lab: Lab, case: Case, args, out: Path, done: dict) -> None:
        self.lab, self.case, self.args, self.out, self.done = lab, case, args, out, done
        self.moments: dict[int, Moment] = {}
        self.held: list[Moment] = []
        self.gate = asyncio.Semaphore(args.parallel)

    def write(self) -> bool:
        try:
            put(json.dumps(self.done, indent=1) + "\n", self.out)
        except OSError as error:
            say(f"the result is not written: {error}")
            return False
        return True

    def hold(self, moment: Moment) -> None:
        """This moment stays in the cluster when the run ends."""
        self.held.append(moment)
        self.done.setdefault("held", []).append(self.lab.held(moment))
        self.write()

    async def live_through(self, tries: list[tuple[str, int]]) -> None:
        """These futures, after a look at every moment that they begin at: is it one instant?"""
        for n in sorted({n for _, n in tries}):
            await self.lab.in_time(self.lab.check(self.moments[n]), LONGEST)
            self.done["instants"].append(about(self.moments[n], n))
            self.write()
        async with Board(tries) as board:
            if self.args.then is None:
                await asyncio.gather(*(self.one(board, row, self.moments[n]) for row, (_, n) in enumerate(tries)))
            else:
                rows: dict[tuple[str, int], list[int]] = {}
                for row, (word, n) in enumerate(tries):
                    rows.setdefault((word.split("-")[0], n), []).append(row)
                for (first, n), those in rows.items():  # one after another: what a second moment holds in the pool is a lot
                    await self.again(board, first, n, those)
        if self.args.then is None:
            for n in sorted({n for _, n in tries}):
                await self.why(self.moments[n], n)
                if self.args.halfway and (words := list(dict.fromkeys(word for word, at in tries if at == n and "X" in word))):
                    await self.halfway(self.moments[n], n, words)

    async def again(self, board: Board, first: str, n: int, rows: list[int]) -> None:
        """The futures in which the power goes a second time, after this first cut."""
        say(f"moment {n}, {report.servers(first)}: {self.args.then:g} s after it came back, the power goes again")
        try:
            second = await self.lab.in_time(self.lab.cut_again(self.moments[n], first, self.args.then, self.args.careless), LONGEST + self.args.then)
        except Exception as error:
            for row in rows:
                self.over(board, row, failed(error))
            return
        self.done["instants"].append(about(second, n, first))
        await asyncio.gather(*(self.one(board, row, second) for row in rows))
        await self.why(second, n, first + "-")
        if not self.args.keep:
            await self.lab.forget(second)

    async def one(self, board: Board, row: int, moment: Moment) -> None:
        await self.future(board.tries[row][0], moment, lambda doing: board.now(row, doing), lambda result: self.over(board, row, result), keep=self.args.keep)

    async def future(self, word: str, moment: Moment, now: Callable[[str], None], over: Callable[[dict], None], hurry: bool = False, keep: bool = False) -> None:
        """One future. Whatever goes wrong with it is its own affair, and the others go on."""
        network = None
        async with self.gate:
            now("the machines are made")
            try:
                network = await self.lab.network(word)
                result = await self.lab.in_time(live(self.lab, self.case, moment, word, network, now, hurry), LONGEST)
                report.told(result)  # an answer that lacks something is found out here
            except Exception as error:
                result = failed(error)
            over(result)
            if network and not keep:
                await self.lab.drop(network)

    async def why(self, moment: Moment, n: int, first: str = "") -> None:
        """Finds out why the smallest cut that went wrong at a moment did so. Once in a run: the others go wrong alike."""
        bad = [r["future"] for r in self.done["results"] if r["moment"] == n and r["future"].startswith(first) and report.outcome(r) in ("lost", "broken")]
        word = min(bad, key=lambda word: word.count("X"), default="")
        if "X" not in word[-self.case.servers:] or moment.orphans or "why" in self.done:
            return

        async def live(there: Moment, hurry: bool) -> dict:
            ends: list[dict] = []
            await self.future(word, there, lambda doing: None, ends.append, hurry)
            return ends[0]
        say(f"moment {n}, {report.servers(word)}: what had been written there and not flushed?")
        self.done["why"] = why = {"future": word, "moment": n}
        try:
            await self.lab.in_time(Inquiry(self.lab, moment, word, live, self.args.times, self.args.parallel).find_out(why), INQUIRY)
        except Exception as error:  # what went wrong at which cut is known all the same
            why["failed"] = failed(error)["why"]
        finally:
            self.write()

    def over(self, board: Board, row: int, result: dict) -> None:
        word, n = board.tries[row]
        self.done["results"].append({"future": word, "moment": n, **result})
        board.end(row, [result])
        self.write()

    async def halfway(self, moment: Moment, n: int, words: list[str]) -> None:
        """The cuts of a moment once more, as if they came while Linux was writing out what the servers had not flushed."""
        say(f"moment {n}: the same power cuts while Linux writes out what had not been flushed")
        about: dict[str, Any] = {"moment": n}
        self.done.setdefault("halfway", []).append(about)
        try:
            files, after = await written_out(self.lab, moment, [name for i, name in enumerate(self.case.nodes) if any(word[i] == "X" for word in words)])
        except Exception as error:
            about["failed"] = failed(error)["why"]
            return
        about["files"] = files
        self.done["planned"] += len(words) * len(after)

        async def each(board: Board, row: int, word: str) -> None:
            ends: list[dict] = []

            def over(part: tuple[int, int], result: dict) -> None:
                ends.append(result)
                self.done["results"].append({"future": word, "moment": n, "written": list(part), **result})
                self.write()
                board.now(row, f"{len(ends)} of {len(after)}: {report.together(ends)}")
            await asyncio.gather(*(self.future(word, replace(moment, disks=moment.disks | disks), lambda doing: None, partial(over, part))
                                   for part, disks in after.items()))
            board.end(row, ends)
        if files:
            async with Board([(word, n) for word in words]) as board:
                await asyncio.gather(*(each(board, row, word) for row, word in enumerate(words)))
        await self.lab.let_go([disk for disks in after.values() for disk in disks.values()])

    async def hunt(self, words: list[str]) -> None:
        """Runs these futures of one moment after another, and keeps the first in which something goes wrong."""
        async for n, moment in freeze_a_cluster(self.lab, self.case, self.args):
            self.moments[n] = moment
            self.done["planned"] += len(words)
            await self.live_through([(word, n) for word in words])
            if not moment.orphans and any(report.outcome(r) in ("lost", "broken") for r in self.done["results"] if r["moment"] == n):
                return self.hold(moment)
            await self.lab.forget(self.moments.pop(n))


async def run(case: Case, args) -> int:
    new = {"added": files(case.add), "careless_ms": args.careless, "disks_back_seconds": args.disks_back, "no_writeback": args.no_writeback}
    before = held_by(args.again, case) if args.again else new
    case = replace(case, lazy=bool(before.get("no_writeback")))  # a server that lost power gets the same kernel again
    twice = args.then is not None
    if before["disks_back_seconds"] and (twice or args.halfway):
        raise ValueError("--then and --halfway do not go with --disks-back")
    every = futures(case.servers, "B" if before["disks_back_seconds"] else "X", twice)
    tries = [one for one in chosen(args.only, every, len(before["held"]) if args.again else args.moments) for _ in range(args.times)]
    name = f"{case.name}-{time.strftime('%m%d-%H%M%S')}-{secrets.token_hex(2)}"  # its label too: two runs must never share it
    out = Path(args.out or f"{name}.json")
    async with virtax.AsyncClient() as client:
        lab = Lab(client, case, Path(args.agent), name, say)
        done = {"run": name, "case": case.name, "image": case.image, "servers": case.servers,
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "virtax": {"build": (await client.cluster.version()).build, "sdk": virtax.__version__},
                "behind": list(case.behind), **{k: before.get(k) for k in new}, "added_after_a_cut": files(dict(args.add)) if args.again else {},
                "then_seconds": args.then, "hunt": args.hunt, "instants": [], "planned": 0 if args.hunt else len(tries), "results": []}
        this = Run(lab, case, args, out, done)
        if not this.write():  # that is better found out now than after the last future
            return 2
        try:
            say(f"{case.name}: {case.servers} servers of {case.image}")
            if args.hunt:
                await this.hunt([word for word, _ in tries])
            else:
                wanted = sorted({n for _, n in tries})
                async for n, moment in go_back(lab, before["held"], wanted, dict(args.add)) if args.again else freeze_a_cluster(lab, case, args):
                    this.moments[n] = moment
                    if args.hold:
                        this.hold(moment)
                await this.live_through(tries)
        finally:
            if not args.keep:
                await lab.sweep(this.held)
            if this.held:
                say(f"the cluster holds {report.count(len(this.held), 'moment')}: go back with --again {out}, or remove with blackout clean {name}")
    done["results"].sort(key=lambda r: (every.index(r["future"]), r["moment"], r.get("written", [])))
    print(report.table(done))
    if this.write():
        say(f"written to {out}")
    return report.exit_code(done)
