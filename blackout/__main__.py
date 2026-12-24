from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
from pathlib import Path

import virtax

from . import __doc__ as about
from . import report
from .board import say
from .case import load
from .lab import LabError, sweep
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
    r.add_argument("--only", metavar="WORDS", help="only these futures, such as XKK,XXX")
    r.add_argument("--parallel", type=at_least_one, default=1, metavar="N", help="futures alive at the same time (1)")
    r.add_argument("--moments", type=at_least_one, default=1, metavar="N", help="freeze the running cluster this often, and live through every future of each moment (1)")
    r.add_argument("--between", type=float, default=5, metavar="SECONDS", help="how long it runs on between two moments (5)")
    r.add_argument("--times", type=at_least_one, default=1, metavar="N", help="live through each future of a moment this often: the same cut can end in more than one way (1)")
    r.add_argument("--add", type=added, action="append", default=[], metavar="INSIDE=FILE", help="put this file in the servers' image, in place of what the case adds there: another build of the database, say")
    r.add_argument("--disks-back", type=float, metavar="SECONDS", help="a server that loses power also finds its disk as it was this long before, as when the virtax worker under it fails; such a server is marked B, not X")
    r.add_argument("--careless", type=int, metavar="MS", help="capture the machines one after another, this long apart, while they run: the check of the cut has to object")
    r.add_argument("--keep", action="store_true", help="leave the futures running, to look inside")
    r.add_argument("--out", metavar="FILE", help="where to write the result as JSON")
    r.add_argument("--agent", default=str(HERE / "build" / "blackout-agent"), help=argparse.SUPPRESS)
    c = sub.add_parser("clean", help="remove what earlier runs left in the cluster")
    c.add_argument("--images", action="store_true", help="the prepared images too; the next run makes them again")
    s = sub.add_parser("show", help="print the table of a result")
    s.add_argument("result")
    return top.parse_args()


async def clean(images: bool) -> int:
    async with virtax.AsyncClient() as client:
        say(f"removed {await sweep(client, None, say, images)} things that earlier runs left")
    return 0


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
            print(report.table(json.loads(Path(args.result).read_text())))
        elif args.what == "clean":
            asyncio.run(clean(args.images))
        else:
            sys.exit(asyncio.run(stopping(run(load(args.case, dict(args.add)), args))))
    except (LabError, ValueError, OSError, virtax.VirtaxError) as error:
        sys.exit(f"blackout: {error}")
    except (KeyboardInterrupt, asyncio.CancelledError):
        sys.exit(130)


if __name__ == "__main__":
    main()
