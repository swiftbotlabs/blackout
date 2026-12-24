"""One run: a cluster boots, takes writes and is frozen; then every future of that instant is lived through."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from pathlib import Path
from typing import Callable

import virtax

from . import report
from .board import Board, say
from .case import CLIENT, FOLLOWER, Case, futures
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
    ended = {n: s["ended"] for n, s in (await lab.servers(source)).items()}
    before = await lab.ask(source.machines[CLIENT], "load", "state")
    moment = await lab.freeze(source, careless_ms)
    moment.stalled, moment.earlier, moment.ended = stalled, earlier, ended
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
    result = {"future": word, **verdict, "ended": {n: s for n, s in servers.items() if s["ended"]}, "unknown_at_cut": at_cut["unknown"],
              "apart_ms": await lab.apart(cluster, kept), "orphans": wrong, "directions_checked": checked}
    if report.outcome(result) != "kept":  # the first thing to ask is what the servers said
        result["servers_said"] = {n: s.get("says", "") for n, s in servers.items()}
    return result


async def run(case: Case, args) -> int:
    words = every = futures(case.servers, "B" if args.disks_back else "X")
    if args.only:
        words = args.only.split(",")
        if bad := set(words) - set(every):
            raise ValueError(f"no such future: {', '.join(sorted(bad))}; there are {', '.join(every)}")
    name = f"{case.name}-{time.strftime('%m%d-%H%M%S')}-{secrets.token_hex(2)}"  # its label too: two runs must never share it
    out = Path(args.out or f"{name}.json")
    async with virtax.AsyncClient() as client:
        lab = Lab(client, case, Path(args.agent), name, say)
        done = {"case": case.name, "image": case.image, "servers": case.servers, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "virtax": {"build": (await client.cluster.version()).build, "sdk": virtax.__version__},
                "behind": list(case.behind), "careless_ms": args.careless, "disks_back_seconds": args.disks_back, "freezes": [], "results": []}

        def write() -> None:
            out.write_text(json.dumps(done, indent=1) + "\n")

        write()  # a file that cannot be written is found out now and not after the first future
        try:
            say(f"{case.name}: {case.servers} servers of {case.image}")
            source = await lab.boot()
            await until_it_writes(lab, source)
            say(f"the cluster takes writes; letting it run {case.warm_seconds:g} s")
            await asyncio.sleep(case.warm_seconds)
            moments = []
            for n in range(args.moments):
                if n:
                    await asyncio.sleep(args.between)
                moments.append(await freeze(lab, case, source, args.careless, args.disks_back))
                done["freezes"].append({"stalled": moments[n].stalled, **{k: round(v, 1) for k, v in moments[n].times.items()}})
            await lab.drop(source.network)

            gate = asyncio.Semaphore(args.parallel)
            tries = [(word, n) for word in words for n in range(args.moments) for _ in range(args.times)]
            done["planned"] = len(tries)

            async def one(row: int, word: str, n: int) -> None:
                async with gate:
                    board.now(row, "the machines are made")
                    network = None
                    try:
                        async with asyncio.timeout(LONGEST):
                            network = await lab.network(word)
                            result = await live(lab, case, moments[n], word, network, lambda doing: board.now(row, doing))
                        report.told(result)  # an answer that lacks something is found out here
                    except Exception as error:  # whatever it was, it is this future's alone; the others go on
                        expected = isinstance(error, (LabError, virtax.VirtaxError))
                        result = {"future": word, "verdict": "failed", "why": str(error) if expected else f"{type(error).__name__}: {error}"}
                    result["moment"] = n + 1
                    board.end(row, result)
                    done["results"].append(result)
                    write()  # after each, so a stopped run keeps what it knows
                    if network and not args.keep:
                        await lab.drop(network)
            async with Board([(word, n + 1) for word, n in tries]) as board:
                await asyncio.gather(*(one(row, word, n) for row, (word, n) in enumerate(tries)))
        finally:
            if not args.keep:
                await lab.sweep()
    done["results"].sort(key=lambda r: (words.index(r["future"]), r["moment"]))
    write()
    print(report.table(done))
    say(f"written to {out}")
    return report.exit_code(done)
