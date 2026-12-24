"""The README's table says what the files in results/ say: a number that is not in the file its row names fails here."""
import re
import unittest
from pathlib import Path

from blackout import report

HERE = Path(__file__).resolve().parent.parent
README = (HERE / "README.md").read_text()
ROWS = [line.strip("|").split("|") for line in README.splitlines() if line.startswith("|") and "](results/" in line]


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
        for what, futures, happened, file in ROWS:
            with self.subTest(what.strip()):
                run = report.read(str(HERE / re.search(r"results/[\w.-]+", file)[0]))
                words = re.sub(r"\]\([^)]*\)|`[^`]*`", "", futures + happened)  # without links and code
                said = {int(n.replace(",", "")) for n in re.findall(r"(?<![\w.])\d[\d,]*", words)}  # not that of n1
                self.assertLessEqual(said, facts(run))
                if version := re.search(r"\d+\.\d+\.\d+", what.partition("virtax")[0]):
                    self.assertIn(version[0], run["image"])
                self.assertIn(report.exit_code(run), (0, 1))  # every future was judged
                self.assertEqual("**" in happened, report.exit_code(run) == 1)  # bold is what loses or breaks something

    def test_the_first_table_is_what_the_tool_prints(self):
        shown = README.split("```")[1].splitlines()[2:]
        self.assertEqual(report.table(report.read(str(HERE / "results/nats-one-moment.json"))).splitlines(), shown)

    def test_no_result_is_left_out(self):
        named = set(re.findall(r"\]\(results/([\w.-]+json)\)", README))
        self.assertEqual(named, {file.name for file in (HERE / "results").glob("*.json")})
