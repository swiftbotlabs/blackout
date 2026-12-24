from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import time
from pathlib import Path

import virtax

from . import report
from .board import Board, say
from .case import CLIENT, FOLLOWER, Case, futures, load
from .lab import Lab, LabError, sweep

HERE = Path(__file__).resolve().parent.parent


async def warm(lab: Lab, case: Case, source) -> None:
    """Waits until the cluster acknowledges writes, lets it run for the case's time, and brings about what the case wants
    to be so at the freeze."""
    client = source.machines[CLIENT]
    for _ in range(120):
        state = await lab.ask(client, "load", "state")
        if state["acked"] >= 20:
            break
        await lab.stay_up(source)
        await asyncio.sleep(1)
    else:
        raise LabError(f"the cluster acknowledged nothing: {state}")
    say(f"the cluster takes writes; letting it run {case.warm_seconds:g} s")
    await asyncio.sleep(case.warm_seconds)
    if case.behind:
        others = [n for n in [*case.nodes, CLIENT] if n not in case.behind]
        await lab.connect(source, {n: others for n in case.behind})
        say(f"{', '.join(case.behind)} cut off from the rest for {case.behind_seconds:g} s, so it is behind at the freeze")
        await asyncio.sleep(case.behind_seconds)
    if case.stalled:
        leader = await lab.ask(client, "load", "leader") if FOLLOWER in case.stalled else None
        followers = (n for n in case.nodes if n != leader and n not in case.stalled)
        lab.stalled = [next(followers) if n == FOLLOWER else n for n in case.stalled]
        await asyncio.gather(*(lab.ask(source.machines[n], "node", "stall", True) for n in lab.stalled))
        say(f"{', '.join(lab.stalled)} held still for {case.stalled_seconds:g} s, so the others wait for it at the freeze" + (f"; {leader} leads" if leader else ""))
        await asyncio.sleep(case.stalled_seconds)


async def live(lab: Lab, case: Case, points, word: str, network, now) -> dict:
    """Lives through one future and judges it by the ledger of its own client."""
    t0 = time.monotonic()
    cluster, back = await lab.future(points, word, network)
    try:
        started = time.monotonic() - t0
        kept = [n for n, c in zip(case.nodes, word) if c == "K"]
        wrong, checked = await lab.crossings(cluster, [*kept, CLIENT])
        at_cut = await lab.ask(cluster.machines[CLIENT], "load", "stop")
        await asyncio.gather(*(lab.ask(cluster.machines[n], "node", "stall", False) for n in lab.stalled if n in kept))
        await lab.connect(cluster)  # the servers that kept running go on together
        if "K" * len(word) != word:
            now("the servers that lost power boot")
        cluster.machines |= await back  # and those that lost power come back when they have booted
        away = time.monotonic() - t0
        await lab.connect(cluster)
    finally:
        back.cancel()
    now("the client reads everything back")
    verdict = await lab.ask(cluster.machines[CLIENT], "load", "check",
                            {"seconds": case.answer_within, "settle": case.settle_seconds})
    servers = await lab.servers(cluster)
    result = {"future": word, **verdict, "ended": {n: s for n, s in servers.items() if s["ended"]}, "unknown_at_cut": at_cut["unknown"],
              "forked_seconds": round(started, 2), "all_back_seconds": round(away, 2), "orphans": wrong, "directions_checked": checked}
    if report.outcome(result) != "kept":  # the first thing to ask is what the servers said
        result["servers_said"] = {n: s.get("says", "") for n, s in servers.items()}
    return result


def added(text: str) -> tuple[str, Path]:
    inside, equals, file = text.partition("=")
    if not (inside.startswith("/") and equals):
        raise argparse.ArgumentTypeError("say /PATH/IN/THE/IMAGE=FILE")
    return inside, Path(file).expanduser()


async def run(args) -> int:
    case = load(args.case, dict(args.add))
    words = every = futures(case.servers, "B" if args.disks_back else "X")
    if args.only:
        words = args.only.split(",")
        if bad := set(words) - set(every):
            raise SystemExit(f"no such future: {', '.join(sorted(bad))}; there are {', '.join(every)}")
    name = f"{case.name}-{time.strftime('%m%d-%H%M%S')}"
    async with virtax.AsyncClient() as client:
        lab = Lab(client, case, Path(args.agent), name, say)
        try:
            say(f"{case.name}: {case.servers} servers of {case.image}")
            source = await lab.boot()
            await warm(lab, case, source)
            if args.disks_back:
                await lab.keep_disks(source)
                say(f"the servers' disks are kept as they are now, {args.disks_back:g} s before the freeze")
                await asyncio.sleep(args.disks_back)
            before = await lab.ask(source.machines[CLIENT], "load", "state")
            points, times = await lab.freeze(source, gap_ms=args.careless)
            say(f"frozen: all paused after {times.get('all_paused_after_ms', 0):.0f} ms; {before['acked']} writes acknowledged just before")
            if before["unknown"] > case.writers:
                say(f"{before['unknown']} writes got no answer or were refused, the last one so: {before.get('last_refusal', '')[:300]}")
            await lab.drop(source.network)
            done = {"case": case.name, "image": case.image, "servers": case.servers, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "virtax": {"build": (await client.cluster.version()).build, "sdk": virtax.__version__},
                    "behind": list(case.behind), "stalled": lab.stalled, "careless_ms": args.careless,
                    "disks_back_seconds": args.disks_back, "freeze": {k: round(v, 1) for k, v in times.items()}, "results": []}
            out = Path(args.out or f"{name}.json")
            gate = asyncio.Semaphore(args.parallel)
            tries = [w for w in words for _ in range(args.times)]

            async def one(row: int, word: str) -> None:
                async with gate:
                    board.now(row, "the machines are made")
                    network = None
                    try:
                        network = await lab.network(word)
                        result = await live(lab, case, points, word, network, lambda doing: board.now(row, doing))
                    except (LabError, virtax.VirtaxError) as error:
                        result = {"future": word, "verdict": "failed", "why": str(error)}
                    board.end(row, result)
                    done["results"].append(result)
                    out.write_text(json.dumps(done, indent=1) + "\n")  # after each, so a stopped run keeps what it knows
                    if network and not args.keep:
                        await lab.drop(network.id)
            async with Board(tries) as board:
                await asyncio.gather(*(one(i, w) for i, w in enumerate(tries)))
        finally:
            if not args.keep:
                await lab.sweep()
    done["results"].sort(key=lambda r: words.index(r["future"]))
    out.write_text(json.dumps(done, indent=1) + "\n")
    print(report.table(done))
    say(f"written to {out}")
    return report.exit_code(done)


async def stopping(work) -> int:
    """A run that is told to stop, or whose terminal is closed, first removes what it made, as it does on Ctrl-C."""
    task = asyncio.ensure_future(work)
    for sign in (signal.SIGTERM, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(sign, task.cancel)
    return await task


async def clean(images: bool) -> None:
    async with virtax.AsyncClient() as client:
        say(f"removed {await sweep(client, None, say, images)} things that earlier runs left")


def main() -> None:
    top = argparse.ArgumentParser(prog="blackout", description=__import__("blackout").__doc__)
    sub = top.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run", help="run a case")
    r.add_argument("case")
    r.add_argument("--only", help="only these futures, such as XKK,XXX")
    r.add_argument("--parallel", type=int, default=1, help="futures alive at the same time (1)")
    r.add_argument("--times", type=int, default=1, help="live through each future this often: the same cut can end in more than one way (1)")
    r.add_argument("--add", type=added, action="append", default=[], metavar="INSIDE=FILE", help="put this file in the servers' image, in place of what the case adds there: another build of the database, say")
    r.add_argument("--careless", type=int, metavar="MS", help="capture the machines one after another, this long apart, while they run: the check of the cut has to object")
    r.add_argument("--disks-back", type=float, metavar="SECONDS", help="a server that loses power also finds its disk as it was this long before, as when the virtax worker under it fails; such a server is marked B, not X")
    r.add_argument("--keep", action="store_true", help="leave the futures running, to look inside")
    r.add_argument("--out", help="where to write the result as JSON")
    r.add_argument("--agent", default=str(HERE / "build" / "blackout-agent"))
    c = sub.add_parser("clean", help="remove what earlier runs left in the cluster")
    c.add_argument("--images", action="store_true", help="the prepared images too; the next run makes them again")
    s = sub.add_parser("show", help="print the table of a result")
    s.add_argument("result")
    args = top.parse_args()
    if args.what == "clean":
        asyncio.run(clean(args.images))
        return
    if args.what == "show":
        print(report.table(json.loads(Path(args.result).read_text())))
        return
    try:
        sys.exit(asyncio.run(stopping(run(args))))
    except (LabError, ValueError, OSError, virtax.VirtaxError) as error:
        sys.exit(f"blackout: {error}")
    except (KeyboardInterrupt, asyncio.CancelledError):
        sys.exit(130)


if __name__ == "__main__":
    main()
