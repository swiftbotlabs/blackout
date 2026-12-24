"""Words and tables for people."""
from __future__ import annotations

import json
import re
from pathlib import Path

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
    for when, ended in (" between the two cuts", r.get("ended_between", {})), ("", r.get("ended", {})):
        for name, end in ended.items():
            found.append(f"{name} ended by itself {count(end['ended'], 'time')}{when} ({end['how']}): {telling(end.get('last_words', ''))[:240]}")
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
            return f"not judged: {r.get('why', '')[:240]}"
    return "; BUT ".join([words, *faults(r)]) if r["verdict"] == "kept" else "; ".join([words, *faults(r)])


def count(n: int, what: str) -> str:
    return f"{n} {what}" + "s" * (n != 1)


def listed(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def lost_power(word: str) -> str:
    return ", then at ".join(listed([f"n{i}" for i, c in enumerate(cut, 1) if c != "K"]) or "none" for cut in word.split("-"))


def servers(word: str) -> str:
    return f"power cut at {lost_power(word)}" if set(word) - set("K-") else "no power cut"


def instant(i: dict) -> str:
    return f"moment {i['moment']}" + (f" after {i['after']}" if i["after"] else "")


def cuts(run: dict) -> list[str]:
    """What the checks found: was every moment that this run judges by one instant?"""
    lines = []
    for i in run["instants"]:
        if wrong := i["orphans"]:
            lines.append(f"{instant(i)} is NOT ONE INSTANT: in {len(wrong)} of {count(i['directions_checked'], 'direction')} between machines "
                         "something had been received that was not sent yet")
        elif not i["directions_checked"]:
            lines.append(f"{instant(i)} is NOT CHECKED: no machine had received anything from another one")
    if not lines and run["instants"]:
        checked = sum(i["directions_checked"] for i in run["instants"])
        lines = [("one instant" if len(run["instants"]) == 1 else f"each of {len(run['instants'])} moments is one instant")
                 + f": in {count(checked, 'direction')} between machines, all that had been received had been sent"]
    return lines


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
    out = [f"{run['case']}  ({count(run['servers'], 'server')}, {run['image']})"]
    for when, added in ("", run["added"]), (" for the servers that lose power", run["added_after_a_cut"]):
        out += [f"  {inside}{when}: {file['file']}, sha256 {file['sha256'][:12]}" for inside, file in added.items()]
    if (then := run.get("then_seconds")) is not None:
        known = [r["acked"] for r in run["results"] if "acked" in r] or [0]
        out.append(f"  the power goes twice, {then:g} s after it came back, with {min(known)} to {max(known)} acknowledged writes by then")
    else:
        after = [acked[m] for m in sorted(acked)] or ["?"]
        out.append(f"  frozen after {listed(after) if len(after) <= 5 else f'{after[0]} to {after[-1]}'} acknowledged writes"
                   + (f", at {len(acked)} moments of one run" if len(acked) > 1 else ""))
    if run.get("hunt"):
        out.append(f"  a hunt through {len(run['instants'])} of up to {run['hunt']} moments: "
                   + ("something went wrong at the last one, and it is held" if run.get("held") else "nothing went wrong at any of them"))
    if run.get("no_writeback"):
        out.append("  the kernels wrote nothing to disk by themselves: what the database had not flushed is gone after a power cut")
    if back := run["disks_back_seconds"]:
        out.append(f"  a server that loses power also finds its disk {back:g} s back in time")
    rows = {w: rs for w, rs in groups.items() if len(groups) <= 16 or worst(rs) != "kept"}  # what went well can be many
    width = max((len(servers(w)) for w in rows), default=0)
    out += [f"  {w}  {servers(w):<{width}}  {together(rs)}" for w, rs in rows.items()]
    if rest := len(groups) - len(rows):
        out.append(f"  {'the other' if rows else 'all'} {rest} futures kept all, each time")
    if (lived := len(run["results"])) < run["planned"]:
        out.append(f"  the run ended early: {lived} of {run['planned']} futures were lived through")
    out += [f"  {line}" for line in cuts(run)]
    if woke := [r for r in [*run["results"], *run["instants"]] if "alone_ms" in r]:
        out.append(f"  servers that kept running were held still until all were awake, for at most {max(r['held_ms'] for r in woke) / 1000:.1f} s,"
                   f" and had had at most {max(r['alone_ms'] for r in woke)} ms of processor time before that")
    ends = {w: worst(rs) for w, rs in groups.items()}
    for what, words in (("lost", "smallest cuts that lose data"), ("broken", "smallest cuts it does not recover from")):
        if those := smallest([w for w, end in ends.items() if end == what]):
            out.append(f"  {words}: " + "; ".join(lost_power(w) if set(w) != {"K"} else "none at all" for w in those))
    if exit_code(run) == 0:
        out.append("  no cut lost an acknowledged write, and the cluster recovered from each")
    return "\n".join(map(plain, out))


def read(file: str) -> dict:
    """What a run wrote, also one that was stopped halfway."""
    try:
        run = json.loads(Path(file).read_text())
        table(run)  # that it lacks something is found out here
    except (LookupError, TypeError, AttributeError, ValueError) as error:
        raise ValueError(f"{file} is not a result of blackout: {type(error).__name__}: {error}") from None
    return run


def exit_code(run: dict) -> int:
    """0 all well, 1 something was lost or did not recover, 2 not judged in full."""
    ends = {outcome(r) for r in run["results"]}
    sound = all(i["directions_checked"] and not i["orphans"] for i in run["instants"])
    if "unknown" in ends or not sound or not run["instants"] or len(run["results"]) < run["planned"]:
        return 2
    return 0 if ends == {"kept"} else 1
