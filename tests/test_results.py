"""The tables in both READMEs say what the files in results/ say: a number that is not in the file its row names fails here."""
import fnmatch
import json
import re
import statistics
import unittest
from pathlib import Path

from blackout import report

HERE = Path(__file__).resolve().parent.parent
README = (HERE / "README.md").read_text()
MORE = (HERE / "results/README.md").read_text()
ROWS = [line.strip("|").split("|") for line in (README + MORE).splitlines() if re.search(r"^\|.*\| \[file\]\([^)]*\) \|$", line)]
REAL = [row for row in ROWS if "/real-cuts/" in row[-1]]  # what tests/live_worker.py wrote
ROWS = [row for row in ROWS if row not in REAL]


def numbers(text):
    """The numbers of a row, without those in links and code, and without that of a server's name."""
    words = re.sub(r"\]\([^)]*\)|`[^`]*`|#\d+", "", text)
    return {int(n.replace(",", "")) for n in re.findall(r"(?<![\w.])\d[\d,]*", words)}


def facts(run):
    """Every number that a row may say of a run."""
    held = {i["moment"]: {int(name[1:]) - 1 for name in i["stalled"]} for i in run["instants"] if not i["after"]}
    waited_for = [r for r in run["results"] if any(r["future"][n] != "K" for n in held[r["moment"]])]
    futures, moments = len(report.by_future(run)), len({r["moment"] for r in run["results"]})
    known = {futures, moments, len(run["results"]) // futures // moments, sum(i["directions_checked"] for i in run["instants"])}
    for tries in (run["results"], waited_for, [r for r in run["results"] if r not in waited_for], *report.by_future(run).values()):
        ends = [report.outcome(r) for r in tries]
        known |= {len(ends), *map(ends.count, ends)}
    for r in run["results"]:
        known |= {r.get("acked", 0), r.get("lost", 0), round(r.get("lost_span_seconds") or 0)}
        known |= {own[what] for own in r.get("copies", {}).values() for what in ("lacks", "more") if own[what]}
    return known


class Results(unittest.TestCase):
    def test_the_table_says_what_the_files_say(self):
        self.assertTrue(ROWS)
        for what, futures, happened, *_, file in ROWS:
            with self.subTest(what.strip()):
                run = report.read(str(HERE / "results" / re.search(r"[\w.-]+\.json", file)[0]))
                self.assertLessEqual(numbers(futures + happened), facts(run))
                if version := re.search(r"\d+\.\d+\.\d+", what.partition("virtax")[0]):
                    self.assertIn(version[0], run["image"])
                self.assertIn(report.exit_code(run), (0, 1))  # every future was judged
                self.assertEqual("**" in happened, report.exit_code(run) == 1)  # bold is what loses or breaks something

    def test_the_table_of_real_power_cuts_says_what_the_files_say(self):
        self.assertTrue(REAL)
        for what, happened, file in REAL:
            with self.subTest(what.strip()):
                result = json.loads((HERE / re.search(r"\(([^)]*)\)", file)[1]).read_text())["result"]
                known = {result["acked"], result.get("lost", 0), round(result.get("lost_span_seconds") or 0)}
                known |= {n for own in result["copies"].values() for n in own.values()}
                self.assertLessEqual(numbers(happened), known)
                self.assertEqual("**" in happened, bool(report.faults(result)) or result["verdict"] != "kept")

    def test_what_had_to_be_flushed_is_what_the_files_say(self):
        """A file named in that column is one that blackout found had to be flushed, or of those not flushed when all
        of them were enough. A run that found such files names them."""
        rows = [row for row in ROWS if len(row) == 5]
        self.assertTrue(rows)
        for what, _, _, flushed, file in rows:
            with self.subTest(what.strip()):
                why = report.read(str(HERE / "results" / re.search(r"[\w.-]+\.json", file)[0])).get("why") or {}
                named = re.findall(r"`([^`]+)`", flushed)
                enough = (why.get("enough") or {}).get("files", [])
                every = [f["file"] for own in why.get("servers", {}).values() for f in own["files"]]
                all_did = bool(why.get("flushed")) and {report.outcome(r) for r in why["flushed"]} == {"kept"}
                self.assertEqual(bool(named), bool(enough or all_did and every))
                for name in named:
                    among = enough or every
                    self.assertTrue(any(f.endswith("/" + name) or fnmatch.fnmatch(f, "*/" + name) for f in among), name)

    def test_the_table_of_freezes_says_what_the_file_says(self):
        result = json.loads((HERE / "results/freeze/etcd.json").read_text())
        both = README + MORE
        table = both[both.index("| How they are frozen |"):].splitlines()[2:]
        for way, row in zip(result["ways"], table, strict=False):
            those = [f for f in result["freezes"] if f["way"] == way]
            self.assertTrue(all(f["directions_checked"] for f in those))
            self.assertIn(f"| {sum(not f['orphans'] for f in those)} of {len(those)} |", row)
            if stood := [f["stood_still_ms"] / 1000 for f in those if f["stood_still_ms"]]:
                self.assertIn(f"{statistics.median(stood):.1f} s, at most {max(stood):.1f} s", row)

    def test_the_first_table_is_what_the_tool_prints(self):
        shown = README[README.index("This is what a run looks like"):].split("```")[1].splitlines()[2:]
        self.assertEqual(report.table(report.read(str(HERE / "results/nats-one-moment.json"))).splitlines(), shown)

    def test_the_run_with_two_of_three_nats_servers_is_what_the_tool_prints(self):
        shown = README[README.index("### Two of three NATS servers"):].split("```")[1].strip("\n").splitlines()
        self.assertEqual(report.table(report.read(str(HERE / "results/nats-default.json"))).splitlines()[:len(shown)], shown)
        self.assertGreater(len(shown), 10)

    def test_no_result_is_left_out(self):
        told, _, commands = MORE.partition("## The command behind each file")
        there = {file.name for file in (HERE / "results").glob("*.json")}
        self.assertEqual(set(re.findall(r"\]\((?:results/)?([\w.-]+json)\)", README + told)), there)
        self.assertEqual(re.findall(r"\]\(([\w.-]+json)\)", commands), sorted(there))
