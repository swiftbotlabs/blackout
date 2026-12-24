from __future__ import annotations

import argparse
import asyncio
import signal
import sys
from pathlib import Path

import virtax

from . import __doc__ as about
from . import report
from .board import say
from .case import load
from .clean import IMAGES, left, sweep
from .lab import LabError
from .run import run

HERE = Path(__file__).resolve().parent.parent


def added(text: str) -> tuple[str, Path]:
    inside, equals, file = text.partition("=")
    if not (inside.startswith("/") and equals):
        raise argparse.ArgumentTypeError("say /PATH/IN/THE/IMAGE=FILE")
    return inside, Path(file).expanduser()


def at_least_one(text: str) -> int:
    if (n := int(text)) < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return n


def arguments() -> argparse.Namespace:
    top = argparse.ArgumentParser(prog="blackout", description=about)
    sub = top.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run", help="run a case")
    r.add_argument("case")
    r.add_argument("--only", metavar="WORDS", help="only these futures, such as XKK,XXX; XKK@2 is XKK of the second moment alone")
    r.add_argument("--parallel", type=at_least_one, default=1, metavar="N", help="futures alive at the same time (1)")
    r.add_argument("--moments", type=at_least_one, default=1, metavar="N", help="freeze the running cluster this often, and run every future of each moment (1)")
    r.add_argument("--between", type=float, default=5, metavar="SECONDS", help="how long it runs on between two moments (5)")
    r.add_argument("--times", type=at_least_one, default=1, metavar="N", help="run each future of a moment this often: the same cut can end in more than one way (1)")
    r.add_argument("--add", type=added, action="append", default=[], metavar="INSIDE=FILE", help="put this file in the servers' image, in place of what the case adds there: another build of the database, say")
    r.add_argument("--disks-back", type=float, metavar="SECONDS", help="a server that loses power also finds its disk as it was this long before, as when the virtax worker under it fails; such a server is marked B, not X")
    r.add_argument("--no-writeback", action="store_true", help="the servers' kernels write nothing to disk by themselves, so that what the database did not flush is gone after a power cut, and not only its last half minute")
    r.add_argument("--halfway", action="store_true", help="cut the power also while Linux is halfway through writing out what the servers had not flushed: one file after another, once from the first to the last and once the other way round")
    r.add_argument("--careless", type=int, metavar="MS", help="capture the machines one after another, this long apart, while they run: the check of that moment has to object")
    r.add_argument("--then", type=float, metavar="SECONDS", help="the power goes a second time, this long after the servers that had lost it started again: XKK-KXX is the future in which the first server loses it, and then the two others")
    r.add_argument("--hold", action="store_true", help="leave the frozen moments in the cluster when the run ends, for --again")
    r.add_argument("--hunt", type=at_least_one, metavar="N", help="freeze the running cluster up to this often, run the futures of each moment before the next, and stop at the first in which something goes wrong. That moment stays in the cluster, for --again")
    r.add_argument("--again", metavar="RESULT", help="start no cluster: go back to the moments that the run with this result held. A file given with --add is then what servers that lose power come back with: the fixed build, say, on the disk that the old one left behind")
    r.add_argument("--keep", action="store_true", help="leave the futures running, to look inside, but not those that look for a missing flush or go with --halfway")
    r.add_argument("--out", metavar="FILE", help="where to write the result as JSON")
    r.add_argument("--agent", default=str(HERE / "build" / "blackout-agent"), help=argparse.SUPPRESS)
    c = sub.add_parser("clean", help="show what runs left in the cluster, and remove it")
    c.add_argument("runs", nargs="*", metavar="RUN", help="only what these runs left (all)")
    c.add_argument("--images", action="store_true", help="the prepared images too; the next run makes them again")
    c.add_argument("--yes", action="store_true", help="do not ask first")
    s = sub.add_parser("show", help="print the table of a result")
    s.add_argument("result")
    args = top.parse_args()
    if args.what == "run" and args.then is not None and args.then < 0:
        top.error("--then takes 0 seconds or more")
    if args.what == "run" and args.halfway and (args.disks_back or args.then is not None):
        top.error("--halfway does not go with --disks-back and --then")
    if args.what == "run" and args.again and (args.moments > 1 or args.careless or args.disks_back or args.hold or args.no_writeback):
        top.error("--again freezes nothing, so --moments, --careless, --disks-back, --no-writeback and --hold say nothing there")
    if args.what == "run" and args.hunt and (args.moments > 1 or args.again or args.hold or args.keep or args.careless or args.then is not None):
        top.error("--hunt decides by itself which moments there are and which one stays, so it does not go with --moments, --again, --hold, --keep, --careless and --then")
    return args


async def clean(runs: list[str], images: bool, yes: bool) -> int:
    async with virtax.AsyncClient() as client:
        there = await left(client)
        if missing := set(runs) - set(there):
            raise ValueError(f"nothing is left of {', '.join(sorted(missing))}")
        going = {run: what for run, what in there.items() if (images if run == IMAGES else not runs or run in runs)}
        if not images and (stay := there.get(IMAGES)):
            say(f"{stay.total()} prepared images stay; --images removes them too")
        if not going:
            say("nothing is left of any run")
            return 0
        for run, what in going.items():
            print(f"  {run}: " + ", ".join(f"{n} {kind}" for kind, n in what.items()), flush=True)
        if not yes:
            if not sys.stdin.isatty():
                raise ValueError("say --yes to remove this")
            if input("Remove all of it? A run that is still going on would break. [y/N] ").strip().lower() not in ("y", "yes"):
                return 0
        return 0 if await sweep(client, set(going), say) else 1


async def stopping(work) -> int:
    """A run that is told to stop, or whose terminal is closed, first removes what it made, as it does on Ctrl-C."""
    task = asyncio.ensure_future(work)
    for sign in (signal.SIGTERM, signal.SIGHUP):
        asyncio.get_running_loop().add_signal_handler(sign, task.cancel)
    return await task


def main() -> None:
    args = arguments()
    try:
        if args.what == "show":
            print(report.table(report.read(args.result)))
        elif args.what == "clean":
            sys.exit(asyncio.run(clean(args.runs, args.images, args.yes)))
        else:
            sys.exit(asyncio.run(stopping(run(load(args.case, dict(args.add), made=bool(args.again)), args))))
    except (LabError, ValueError, OSError, virtax.VirtaxError) as error:
        say(f"blackout: {error}")
        sys.exit(2)
    except (KeyboardInterrupt, asyncio.CancelledError):
        sys.exit(130)


if __name__ == "__main__":
    main()
