"""Words and tables for people."""
from __future__ import annotations

import re

from .case import smallest


def plain(text: str) -> str:
    """What a machine said, for a terminal: nothing in it can move the cursor, start another line or turn the text around."""
    return "".join(c if c.isprintable() else " " for c in text)


def telling(words: str) -> str:
    """Of what a server last wrote, the line that most likely says why it ended."""
    lines = [line for raw in re.sub(r"\x1b\[[0-9;]*m", "", words).splitlines() if (line := raw.strip())]
    for sign in ("panic", "fatal", "error", ""):
        for i in reversed(range(len(lines))):
            if sign in lines[i].lower():
                return " ".join(lines[i:i + 2] if lines[i].endswith(":") else lines[i:i + 1])
    return "it wrote nothing"


def faults(r: dict) -> list[str]:
    """What is wrong in a future beside lost writes: the cluster has to work again, and so does every server."""
    found = []
    if r["verdict"] in ("kept", "lost") and not r["takes_writes"]:
        found.append(f"takes no writes any more: {r['why'][:200]}")
    for name, own in r.get("copies", {}).items():
        if own.get("why"):
            found.append(f"{name} does not answer by itself: {own['why'][:100]}")
        elif own["lacks"] and own["more"]:
            found.append(f"{name} never comes to agree: it lacks {own['lacks']} and holds {own['more']} that the cluster does not")
        elif own["lacks"]:
            found.append(f"{name} stays behind by {own['lacks']}")
        elif own["more"]:
            found.append(f"{name} holds {own['more']} that the cluster does not")
    for name, end in r.get("ended", {}).items():
        found.append(f"{name} ended by itself {end['ended']} times ({end['how']}): {telling(end.get('last_words', ''))[:240]}")
    return found


def outcome(r: dict) -> str:
    """lost, then broken, then kept; unknown when the future was not judged."""
    if r["verdict"] == "lost":
        return "lost"
    if r["verdict"] == "no-answer" or r["verdict"] == "kept" and faults(r):
        return "broken"
    return "kept" if r["verdict"] == "kept" else "unknown"


def told(r: dict) -> str:
    return plain(verdict(r))


def verdict(r: dict) -> str:
    match r["verdict"]:
        case "kept":
            words = f"kept all {r['acked']}"
        case "lost":
            holes = ", with later writes kept" if r["holes"] else ""
            words = f"LOST {r['lost']} of {r['acked']} acknowledged writes, back to {r['lost_span_seconds']:.1f} s before the cut{holes}"
        case "no-answer":
            words = f"NO ANSWER any more: {r['why'][:120]}"
        case _:
            return f"not judged: {r.get('why', '')[:160]}"
    return "; BUT ".join([words, *faults(r)]) if r["verdict"] == "kept" else "; ".join([words, *faults(r)])


def count(n: int, what: str) -> str:
    return f"{n} {what}" + "s" * (n != 1)


def listed(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def lost_power(word: str) -> str:
    return ", then at ".join(listed([f"n{i}" for i, c in enumerate(cut, 1) if c != "K"]) or "none" for cut in word.split("-"))


def servers(word: str) -> str:
    return f"power cut at {lost_power(word)}" if set(word) - set("K-") else "no power cut"


def crossed(run: dict) -> tuple[int, int]:
    """How many packets had been received and not sent, and how many directions were checked: also by the run that froze
    the moments which this one only went back to."""
    wrong, checked = run.get("crossed_before", (0, 0))
    return (wrong + sum(len(r.get("orphans", [])) for r in run["results"]),
            checked + sum(r.get("directions_checked", 0) for r in run["results"]))


def by_future(run: dict) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for r in run["results"]:
        groups.setdefault(r["future"], []).append(r)
    return groups


def together(results: list[dict]) -> str:
    """One line for every time a future was lived through: how often each thing happened, the worst of it in full."""
    if len(results) == 1:
        return told(results[0])
    ends = {what: [r for r in results if outcome(r) == what] for what in ("lost", "broken", "unknown", "kept")}
    if len(ends["kept"]) == len(results):
        return f"kept all, {len(results)} of {len(results)} times"
    return "; ".join(f"{len(those)} of {len(results)} times {told(max(those, key=lambda r: r.get('lost', 0)))}"
                     for what, those in ends.items() if those and what != "kept")


def worst(results: list[dict]) -> str:
    found = {outcome(r) for r in results}
    return next(what for what in ("lost", "broken", "unknown", "kept") if what in found)


def table(run: dict) -> str:
    groups = by_future(run)
    acked = {r["moment"]: str(r["acked"]) for r in run["results"] if "acked" in r}
    out = [plain(f"{run['case']}  ({run['servers']} servers, {run['image']})")]
    if (then := run.get("then_seconds")) is not None:
        known = [r["acked"] for r in run["results"] if "acked" in r] or [0]
        out.append(f"  the power goes twice, {then:g} s after it came back, with {min(known)} to {max(known)} acknowledged writes by then")
    else:
        out.append(f"  frozen after {listed([acked[m] for m in sorted(acked)] or ['?'])} acknowledged writes"
                   + (f", at {len(acked)} moments of one run" if len(acked) > 1 else ""))
    if back := run["disks_back_seconds"]:
        out.append(f"  a server that loses power also finds its disk {back:g} s back in time")
    rows = {w: rs for w, rs in groups.items() if len(groups) <= 16 or worst(rs) != "kept"}  # what went well can be many
    width = max((len(servers(w)) for w in rows), default=0)
    out += [f"  {w}  {servers(w):<{width}}  {together(rs)}" for w, rs in rows.items()]
    if rest := len(groups) - len(rows):
        out.append(f"  {'the other' if rows else 'all'} {rest} futures kept all, each time")
    wrong, checked = crossed(run)
    if (lived := len(run["results"])) < run.get("planned", 0):
        out.append(f"  the run ended early: {lived} of {run['planned']} futures were lived through")
    out.append(f"  {checked} directions between machines checked, {wrong} received something its sender had not sent"
               + ("  <- NOT ONE INSTANT" if wrong else "" if checked else "  <- NOT CHECKED: no two machines kept their memory in any future"))
    if apart := [ms for r in run["results"] if (ms := r.get("apart_ms")) is not None]:
        out.append(f"  servers that kept running were without each other for at most {max(apart) / 1000:.1f} s")
    ends = {w: worst(rs) for w, rs in groups.items()}
    for what, words in (("lost", "smallest cuts that lose data"), ("broken", "smallest cuts it does not recover from")):
        if those := smallest([w for w, end in ends.items() if end == what]):
            out.append(f"  {words}: " + "; ".join(lost_power(w) if set(w) != {"K"} else "none at all" for w in those))
    if exit_code(run) == 0:
        out.append("  no cut lost an acknowledged write, and the cluster recovered from each")
    return "\n".join(out)


def exit_code(run: dict) -> int:
    """0 all well, 1 something was lost or did not recover, 2 not judged in full."""
    ends = {outcome(r) for r in run["results"]}
    wrong, checked = crossed(run)
    if "unknown" in ends or wrong or not checked or len(run["results"]) < run.get("planned", 0):
        return 2
    return 0 if ends == {"kept"} else 1
