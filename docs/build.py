"""Writes what the page docs/index.html shows, from what blackout recorded: python docs/build.py

runs.js gets the 24 futures of results/nats-default.json and the four with files flushed first, each with the words that `blackout show`
has for it, its own lines of the file and their numbers. It also gets what each power cut of a whole virtax worker cost etcd, from
results/real-cuts. The tables in index.html, for a browser without JavaScript, come from there too.
tests/test_page.py fails when any of it says something else than the files.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from blackout import files, report  # noqa: E402

FILE = "results/nats-default.json"
COMMIT = "4adb4fcdff27d8f711e4d286fcab07f3c481c669"  # the links lead to the file as it was there
WORKERS = (("virtax 0.1.19", "etcd-[12].json"), ("0.1.19 with our own repair", "etcd-repaired-*.json"),  # and not etcd-n2-alone: one server on the worker
           ("virtax 0.1.21", "etcd-0.1.21-*.json"), ("virtax 0.1.22", "etcd-0.1.22-*.json"), ("virtax 0.1.23", "etcd-0.1.23-*.json"), ("virtax 0.1.28", "etcd-0.1.28-*.json"),
           ("virtax 0.1.30", "etcd-0.1.30-*.json"))
FUTURES = ("KKK", "XKK", "KXK", "KKX", "XXK", "XKX", "KXX", "XXX")


def records(text: str) -> list[tuple[dict, int, int]]:
    """Every future in the file, with the numbers of its first and last line."""
    lines, found, start = text.splitlines(), [], None
    for n, line in enumerate(lines, 1):
        ahead = len(line) - len(line.lstrip())
        if line.strip() == "{" and lines[n].strip().startswith(('"future"', '"acked"')):
            start = n, ahead
        elif start and ahead == start[1] and line.strip() in ("}", "},"):
            found.append((json.loads("\n".join(lines[start[0] - 1:n]).rstrip(",")), start[0], n))
            start = None
    return found


def shown(record: dict, first: int, last: int, lines: list[str]) -> dict:
    away = len(lines[first - 1]) - len(lines[first - 1].lstrip())
    return {"acked": record["acked"], "lost": record["lost"], "seconds": record["lost_span_seconds"], "verdict": report.outcome(record), "words": report.told(record),
            "apart": [[name, own["more"]] for name, own in record["copies"].items() if own["more"]], "answered": record["answered_after_seconds"], "lines": [first, last], "raw": "\n".join(line[away:] for line in lines[first - 1:last]).rstrip(",")}


def data() -> dict:
    text = (HERE.parent / FILE).read_text()
    run, lines, all_of = json.loads(text), text.splitlines(), records(text)
    futures = {f"{r['moment']}-{r['future']}": shown(r, a, b, lines) for r, a, b in all_of if "future" in r}
    again = [shown(r, a, b, lines) for r, a, b in all_of if "future" not in r]
    why = run["why"]
    return {"file": FILE, "commit": COMMIT, "at": run["at"], "image": run["image"], "virtax": run["virtax"]["sdk"], "futures": futures, "workers": workers(),
            "moments": [{"moment": i["moment"], "paused": i["all_paused_after_ms"], "directions": i["directions_checked"], "wrong": len(i["orphans"])} for i in run["instants"]],
            "why": {"of": f"{why['moment']}-{why['future']}", "unflushed": files.told(why["servers"]), "enough": why["enough"]["files"], "all": again[:len(why["flushed"])], "only": again[len(why["flushed"]):]}}


def workers() -> list[dict]:
    """The power cuts of a whole worker with two of three etcd servers on it, by what ran on the worker."""
    groups = []
    for what, names in WORKERS:
        runs = []
        for file in sorted((HERE.parent / "results/real-cuts").glob(names)):
            run = json.loads(file.read_text())
            r = run["result"]
            runs.append({"file": f"results/real-cuts/{file.name}", "at": run["at"], "virtax": run["virtax"]["sdk"], "image": run["image"], "on": run["on_it"], "acked": r["acked"], "lost": r["lost"],
                         "seconds": None if r["holes"] else r["lost_span_seconds"], "words": report.told(r), "apart": [[name, own["more"]] for name, own in r["copies"].items() if own["more"]]})
        groups.append({"what": what, "runs": runs})
    return groups


def worker_table(groups: list[dict]) -> str:
    rows = [f"<tr><th>{g['what']}</th><td>{', '.join('{:,} of {:,}'.format(r['lost'], r['acked']) for r in g['runs'])}</td></tr>" for g in groups]
    return "<table><tr><th></th><th>confirmed writes lost, run by run</th></tr>\n" + "\n".join(rows) + "</table>"


def table(d: dict) -> str:
    rows = []
    for word in FUTURES:
        cells = "".join(f"<td>{'kept all' if not r['lost'] else 'lost {:,} of'.format(r['lost'])} {r['acked']:,}</td>" for r in (d["futures"][f"{m['moment']}-{word}"] for m in d["moments"]))
        rows.append(f"<tr><th>{report.servers(word)}</th>{cells}</tr>")
    return "<table><tr><th></th>" + "".join(f"<th>moment {m['moment']}</th>" for m in d["moments"]) + "</tr>\n" + "\n".join(rows) + "</table>"


def page(d: dict) -> tuple[str, str]:
    html = (HERE / "index.html").read_text()
    html = re.sub(r"(<!--table-->).*?(<!--/table-->)", lambda m: m[1] + table(d) + m[2], html, flags=re.S)
    html = re.sub(r"(<!--workers-->).*?(<!--/workers-->)", lambda m: m[1] + worker_table(d["workers"]) + m[2], html, flags=re.S)
    return "const RUN = " + json.dumps(d, ensure_ascii=False, indent=0).replace("</", "<\\/") + ";\n", html


if __name__ == "__main__":
    runs, html = page(data())
    (HERE / "runs.js").write_text(runs)
    (HERE / "index.html").write_text(html)
