"""Words and tables for people."""
from __future__ import annotations

from .case import smallest_losing


def told(r: dict) -> str:
    match r["verdict"]:
        case "kept":
            return f"kept all {r['acked']}"
        case "lost":
            holes = ", with later writes kept" if r["holes"] else ""
            return f"LOST {r['lost']} of {r['acked']} acknowledged writes, back to {r['lost_span_seconds']:.1f} s before the cut{holes}"
        case "no-answer":
            return f"no answer: {r['why'][:120]}"
    return f"not judged: {r.get('why', '')[:160]}"


def servers(word: str) -> str:
    cut = [f"n{i}" for i, c in enumerate(word, 1) if c == "X"]
    return "power cut at " + ", ".join(cut) if cut else "no power cut"


def line(r: dict) -> str:
    return f"{r['future']}  {servers(r['future'])}: {told(r)}"


def crossed(run: dict) -> tuple[int, int]:
    return (sum(len(r.get("orphans", [])) for r in run["results"]), sum(r.get("directions_checked", 0) for r in run["results"]))


def by_future(run: dict) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in run["results"]:
        groups.setdefault(r["future"], []).append(r)
    return groups


def together(results: list[dict]) -> str:
    """One line for every time a future was lived through: the worst that happened, and how often."""
    if len(results) == 1:
        return told(results[0])
    lost = [r for r in results if r["verdict"] == "lost"]
    other = [r for r in results if r["verdict"] not in ("kept", "lost")]
    parts = []
    if lost:
        parts.append(f"{len(lost)} of {len(results)} times {told(max(lost, key=lambda r: r['lost']))}")
    if other:
        parts.append(f"{len(other)} of {len(results)} times {told(other[0])}")
    return "; ".join(parts) or f"{len(results)} of {len(results)} times {told(results[0])}"


def table(run: dict) -> str:
    groups = by_future(run)
    width = max(len(servers(w)) for w in groups)
    out = [f"{run['case']}  ({run['servers']} servers, {run['image']})"]
    out += [f"  {w}  {servers(w):<{width}}  {together(rs)}" for w, rs in groups.items()]
    wrong, checked = crossed(run)
    out.append(f"  one instant: {checked} directions checked, {wrong} received something its sender had not sent" + ("  <- NOT CONSISTENT" if wrong else ""))
    worst = {w: "lost" if any(r["verdict"] == "lost" for r in rs) else "kept" if all(r["verdict"] == "kept" for r in rs) else "unknown"
             for w, rs in groups.items()}
    if small := smallest_losing(worst):
        out.append("  smallest cuts that lose data: " + "; ".join(servers(w).removeprefix("power cut at ") for w in small))
    elif all(v == "kept" for v in worst.values()):
        out.append("  no cut lost an acknowledged write")
    return "\n".join(out)


def exit_code(run: dict) -> int:
    """0 nothing lost, 1 something lost, 2 not judged in full."""
    verdicts = {r["verdict"] for r in run["results"]}
    if verdicts - {"kept", "lost"} or crossed(run)[0]:
        return 2
    return 1 if "lost" in verdicts else 0
