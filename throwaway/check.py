"""Did the two runs really happen, and did they end as they have to? python throwaway/check.py DEFAULT.json ALWAYS.json

It looks at what blackout recorded, not at whether a command ended well. A run counts only if all eight futures were judged from one instant
that was checked. Then NATS as it comes has to lose confirmed writes when all three servers lose power, and none without a power cut or
with everything flushed first. The same NATS, told to flush each write, has to lose none in any cut. If one of these is not so, or cannot be
said, this ends with 1.
"""
import sys
from datetime import datetime, timezone

from blackout import report

FUTURES = {"KKK", "XKK", "KXK", "KKX", "XXK", "XKX", "KXX", "XXX"}


def whole(run: dict) -> list[str]:
    """What keeps this run from counting at all."""
    wrong = []
    if sorted(r["future"] for r in run["results"]) != sorted(FUTURES) or run["planned"] != 8:
        wrong.append(f"{len(run['results'])} futures instead of the eight")
    wrong += [f"{r['future']} was not judged: {report.told(r)}" for r in run["results"] if report.outcome(r) == "unknown"]
    wrong += [f"{r['future']} has only {r.get('acked', 0)} confirmed writes to look for" for r in run["results"] if r.get("acked", 0) < 500]
    if len(run["instants"]) != 1 or not run["instants"][0]["directions_checked"] or run["instants"][0]["orphans"]:
        wrong.append("the servers were not frozen at one instant, or that was not checked")
    age = datetime.now(timezone.utc) - datetime.fromisoformat(run["at"])
    if not 0 <= age.total_seconds() < 3 * 3600:
        wrong.append(f"the run is of {run['at']}, not of this run")
    return wrong


def checks(default: dict, always: dict) -> list[tuple[bool, str]]:
    of = {r["future"]: r for r in default["results"]}
    why = default.get("why") or {}
    again = why.get("flushed") or []
    all_kept = [r["future"] for r in always["results"] if report.outcome(r) == "kept"]
    return [
        (not (w := whole(default)), "NATS as it comes: eight futures of one instant, all judged" + (f". {'; '.join(w)}" if w else "")),
        (not (w := whole(always)), "NATS that flushes each write: eight futures of one instant, all judged" + (f". {'; '.join(w)}" if w else "")),
        ("KKK" in of and report.outcome(of["KKK"]) == "kept", f"As it comes, without a power cut: {report.told(of['KKK']) if 'KKK' in of else 'not run'}"),
        ("XXX" in of and of["XXX"].get("lost", 0) > 0, f"As it comes, power cut at all three: {report.told(of['XXX']) if 'XXX' in of else 'not run'}"),
        (why.get("future") == "XXX" and bool(again) and all(report.outcome(r) == "kept" for r in again), f"The same cut with all files flushed first: {report.together(again) if again else 'not run'}"),
        (len(all_kept) == 8, f"Flushing each write: nothing lost in {len(all_kept)} of 8 futures"),
    ]


def main(files: list[str]) -> int:
    default, always = map(report.read, files)
    found = checks(default, always)
    print("blackout on a virtax cluster on this server\n")
    print("Each row is one of eight futures of the same frozen instant. X: the server lost its power and booted again from its disk alone. K: it kept its power.\n")
    for name, run in (("NATS as it comes", default), ("NATS that flushes each write", always)):
        print(f"{name}, virtax {run['virtax']['sdk']}, {run['at']}\n\n{report.table(run)}\n")
    print("What has to be so")
    print("\n".join(f"  {'yes' if good else 'NO '}  {words}" for good, words in found))
    good = all(good for good, _ in found)
    print("\n" + ("IT WENT AS IT HAS TO" if good else "IT DID NOT GO AS IT HAS TO"))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
