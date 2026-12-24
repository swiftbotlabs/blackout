"""One run: a cluster boots, takes writes and is frozen; then every future of that instant is lived through. Or the
cluster is one that an earlier run froze and held."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from pathlib import Path
from typing import AsyncIterator, Callable

import virtax

from . import report
from .board import Board, say
from .case import CLIENT, FOLLOWER, Case, chosen, futures
from .lab import Lab, LabError, Moment, Running


LONGEST = 15 * 60  # seconds that one future gets


async def until_it_writes(lab: Lab, source: Running) -> None:
    for _ in range(120):
        state = await lab.ask(source.machines[CLIENT], "load", "state")
        if state["acked"] >= 20:
            return
        await lab.stay_up(source)
        await asyncio.sleep(1)
    raise LabError(f"the cluster acknowledged nothing: {state}")


async def bring_about(lab: Lab, case: Case, source: Running) -> list[str]:
    """Makes true what the case wants to be so at the freeze: servers that are behind, servers that are held still.
    Returns those held still."""
    if case.behind:
        await lab.cut_off(source, list(case.behind))
        say(f"{', '.join(case.behind)} cut off from the rest for {case.behind_seconds:g} s, so it is behind at the freeze")
        await asyncio.sleep(case.behind_seconds)
    if not case.stalled:
        return []
    leader = await lab.ask(source.machines[CLIENT], "load", "leader") if FOLLOWER in case.stalled else None
    followers = (n for n in case.nodes if n != leader and n not in case.stalled)
    stalled = [next(followers) if n == FOLLOWER else n for n in case.stalled]
    await lab.stall(source, stalled, True)
    say(f"{', '.join(stalled)} held still for {case.stalled_seconds:g} s, so the others wait for it at the freeze" + (f"; {leader} leads" if leader else ""))
    await asyncio.sleep(case.stalled_seconds)
    return stalled


async def freeze(lab: Lab, case: Case, source: Running, careless_ms: int | None, disks_back: float | None) -> Moment:
    stalled = await bring_about(lab, case, source)
    earlier = {}
    if disks_back:
        earlier = await lab.copy_disks(source)
        say(f"the servers' disks are kept as they are now, {disks_back:g} s before the freeze")
        await asyncio.sleep(disks_back)
    before = await lab.ask(source.machines[CLIENT], "load", "state")
    moment = await lab.freeze(source, careless_ms)
    moment.disks |= earlier
    moment.stalled = stalled
    say(f"frozen: all paused after {moment.times.get('all_paused_after_ms', 0):.0f} ms; {before['acked']} writes acknowledged just before")
    if before["unknown"] > case.writers:
        say(f"{before['unknown']} writes got no answer or were refused, the last one so: {before.get('last_refusal', '')[:300]}")
    await lab.stall(source, stalled, False)
    if case.behind:
        await lab.cut_off(source, [])
    return moment


async def live(lab: Lab, case: Case, moment: Moment, word: str, network: virtax.Network, now: Callable[[str], None]) -> dict:
    """Lives through one future and judges it by the ledger of its own client."""
    cluster = await lab.fork(moment, word, network)  # they find each other by themselves, and go on
    kept = list(cluster.machines)
    if len(kept) <= case.servers:
        now("the servers that lost power boot")
        await lab.boot_again(moment, word, cluster)
    now("the client reads everything back")
    at_cut = await lab.ask(cluster.machines[CLIENT], "load", "stop")
    verdict = await lab.ask(cluster.machines[CLIENT], "load", "check", {"seconds": case.answer_within, "settle": case.settle_seconds})
    servers = await lab.servers(cluster)
    for n in set(servers) & set(kept):  # a fork remembers how often its source had ended before the cut
        servers[n]["ended"] -= moment.ended[n]
    wrong, checked = await lab.crossings(Running(network, {n: cluster.machines[n] for n in kept}))
    result = {**verdict, "ended": {n: s for n, s in servers.items() if s["ended"]}, "unknown_at_cut": at_cut["unknown"],
              "apart_ms": await lab.apart(cluster, kept), "orphans": wrong, "directions_checked": checked}
    if report.outcome(result) != "kept":  # the first thing to ask is what the servers said
        result["servers_said"] = {n: s.get("says", "") for n, s in servers.items()}
    return result


async def freeze_a_cluster(lab: Lab, case: Case, args) -> AsyncIterator[Moment]:
    """Starts the cluster and freezes it as often as asked."""
    source = await lab.boot()
    await until_it_writes(lab, source)
    say(f"the cluster takes writes; letting it run {case.warm_seconds:g} s")
    await asyncio.sleep(case.warm_seconds)
    for n in range(args.moments):
        if n:
            await asyncio.sleep(args.between)
        yield await freeze(lab, case, source, args.careless, args.disks_back)
    await lab.drop(source.network)


async def go_back(lab: Lab, held: list[dict], add: dict[str, Path]) -> AsyncIterator[Moment]:
    """The moments that an earlier run held."""
    for n, moment in enumerate(held, 1):
        say(f"back to moment {n} of {len(held)}" + (f"; servers that lose power come back with another {' and '.join(add)}" if add else ""))
        yield await lab.back_to(moment, {inside: file.read_bytes() for inside, file in add.items()})


def held_by(file: str, case: Case) -> dict:
    """The result of an earlier run of this case, with the moments it held."""
    result = json.loads(Path(file).read_text())
    if (result["case"], result["servers"]) != (case.name, case.servers):
        raise ValueError(f"{file} is a result of {result['case']} with {result['servers']} servers")
    if not result.get("held"):
        raise ValueError(f"{file} holds no moments: run the case with --hold")
    return result


async def run(case: Case, args) -> int:
    before = held_by(args.again, case) if args.again else {"careless_ms": args.careless, "disks_back_seconds": args.disks_back}
    twice = args.then is not None
    if twice and (before["careless_ms"] or before["disks_back_seconds"]):
        raise ValueError("--then goes neither with --careless nor with --disks-back")
    every = futures(case.servers, "B" if before["disks_back_seconds"] else "X", twice)
    tries = [one for one in chosen(args.only, every, len(before["held"]) if args.again else args.moments) for _ in range(args.times)]
    name = f"{case.name}-{time.strftime('%m%d-%H%M%S')}-{secrets.token_hex(2)}"  # its label too: two runs must never share it
    out = Path(args.out or f"{name}.json")
    async with virtax.AsyncClient() as client:
        lab = Lab(client, case, Path(args.agent), name, say)
        done = {"run": name, "case": case.name, "image": case.image, "servers": case.servers,
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "virtax": {"build": (await client.cluster.version()).build, "sdk": virtax.__version__},
                "behind": list(case.behind), "careless_ms": before["careless_ms"], "disks_back_seconds": before["disks_back_seconds"],
                "then_seconds": args.then, "freezes": [], "planned": len(tries), "results": []}
        if args.again:
            done["crossed_before"] = report.crossed(before)
        moments: list[Moment] = []
        later: dict[tuple[str, int], Moment | Exception] = {}  # where the power goes again: in which future of which moment

        def write() -> None:
            out.write_text(json.dumps(done, indent=1) + "\n")

        write()  # a file that cannot be written is found out now and not after the first future
        try:
            say(f"{case.name}: {case.servers} servers of {case.image}")
            async for moment in go_back(lab, before["held"], dict(args.add)) if args.again else freeze_a_cluster(lab, case, args):
                moments.append(moment)
                done["freezes"].append({"stalled": moment.stalled, **{k: round(v, 1) for k, v in moment.times.items()}})
                if args.hold:
                    done.setdefault("held", []).append(lab.held(moment))
                    write()
            for first, n in dict.fromkeys((word.split("-")[0], n) for word, n in tries) if twice else ():
                say(f"{first}, moment {n}: {report.servers(first)}; {args.then:g} s after it came back the power goes again")
                try:
                    later[first, n] = await lab.cut_again(moments[n - 1], first, args.then)
                except (LabError, virtax.VirtaxError) as error:
                    later[first, n] = error

            gate = asyncio.Semaphore(args.parallel)

            async def one(row: int, word: str, moment: int) -> None:
                async with gate:
                    board.now(row, "the machines are made")
                    network = None
                    first, _, cut = word.rpartition("-")
                    try:
                        at = later[first, moment] if first else moments[moment - 1]
                        if isinstance(at, Exception):
                            raise at
                        async with asyncio.timeout(LONGEST):
                            network = await lab.network(word)
                            result = await live(lab, case, at, cut, network, lambda doing: board.now(row, doing))
                        report.told(result)  # an answer that lacks something is found out here
                    except Exception as error:  # whatever it was, it is this future's alone; the others go on
                        expected = isinstance(error, (LabError, virtax.VirtaxError))
                        result = {"verdict": "failed", "why": str(error) if expected else f"{type(error).__name__}: {error}"}
                    result = {"future": word, "moment": moment, **result}
                    board.end(row, result)
                    done["results"].append(result)
                    write()  # after each, so a stopped run keeps what it knows
                    if network and not args.keep:
                        await lab.drop(network)
            async with Board(tries) as board:
                await asyncio.gather(*(one(row, *what) for row, what in enumerate(tries)))
        finally:
            if not args.keep:
                await lab.sweep(moments if args.hold else [])
    done["results"].sort(key=lambda r: (every.index(r["future"]), r["moment"]))
    write()
    print(report.table(done))
    say(f"written to {out}")
    if args.hold:
        say(f"the cluster holds {report.count(len(moments), 'moment')}: go back with --again {out}, or remove with blackout clean {name}")
    return report.exit_code(done)
