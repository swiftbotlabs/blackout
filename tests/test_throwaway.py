"""throwaway/run.sh says that it went well only for runs that happened and ended as they have to: every way to miss that must be seen."""
import contextlib
import copy
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "throwaway"))
import check  # noqa: E402

DEFAULT = json.loads((HERE / "results/nats-one-moment.json").read_text())
ALWAYS = copy.deepcopy(DEFAULT)
ALWAYS.update(why=None, results=[copy.deepcopy(DEFAULT["results"][0]) | {"future": r["future"]} for r in DEFAULT["results"]])


class Verdict(unittest.TestCase):
    def go(self, change=None):
        runs = [copy.deepcopy(run) | {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")} for run in (DEFAULT, ALWAYS)]
        if change:
            change(*runs)
        with tempfile.TemporaryDirectory() as at, contextlib.redirect_stdout(io.StringIO()) as said:
            files = [Path(at) / name for name in ("default.json", "always.json")]
            for file, run in zip(files, runs):
                file.write_text(json.dumps(run))
            return check.main([str(file) for file in files]), said.getvalue()

    def test_a_run_as_it_has_to_be_passes(self):
        code, said = self.go()
        self.assertEqual(code, 0)
        self.assertNotRegex(said, "(?m)^  NO ")
        self.assertIn("LOST 2148 of 4864", said)

    def test_everything_else_does_not(self):
        def of(run, future):
            return next(r for r in run["results"] if r["future"] == future)

        def nothing_lost(d, a):
            of(d, "XXX").update(of(d, "KKK"), future="XXX")

        def lost_without_a_cut(d, a):
            of(d, "KKK").update(verdict="lost", lost=3, lost_span_seconds=1.0)

        old = (datetime.now(timezone.utc) - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for name, change in {
            "a future is missing": lambda d, a: d["results"].pop(3),
            "a future is there twice": lambda d, a: d["results"].append(d["results"][0]),
            "a future was not judged": lambda d, a: of(d, "XKK").update(verdict="failed", why="no room"),
            "a future of the second run was not judged": lambda d, a: of(a, "XXK").update(verdict="failed", why="no room"),
            "hardly any write was confirmed": lambda d, a: of(a, "XXX").update(acked=12),
            "it was not one instant": lambda d, a: d["instants"][0]["orphans"].append({"from": "n1", "to": "n2"}),
            "nobody checked the instant": lambda d, a: a["instants"][0].update(directions_checked=0),
            "nothing was frozen": lambda d, a: a.update(instants=[]),
            "nothing was lost where it has to be": nothing_lost,
            "something was lost without a power cut": lost_without_a_cut,
            "the flush does not help": lambda d, a: d["why"]["flushed"][0].update(verdict="lost", lost=5, lost_span_seconds=1.0),
            "the flush was not tried": lambda d, a: d.update(why=None),
            "NATS that flushes loses something": lambda d, a: of(a, "XXX").update(verdict="lost", lost=1, lost_span_seconds=1.0),
            "NATS that flushes takes no writes any more": lambda d, a: of(a, "KXX").update(takes_writes=False, why="no leader"),
            "the results are old ones": lambda d, a: d.update(at=old),
        }.items():
            with self.subTest(name):
                code, said = self.go(change)
                self.assertEqual(code, 1)
                self.assertRegex(said, "(?m)^  NO ")

    def test_without_the_word_it_changes_nothing(self):
        there = (HERE / "throwaway-results").exists(), (HERE / ".cluster").exists()  # they are, when run.sh itself runs these tests
        done = subprocess.run([str(HERE / "throwaway/run.sh")], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 2)
        self.assertIn("a server that you throw away afterwards", done.stdout)
        self.assertEqual(((HERE / "throwaway-results").exists(), (HERE / ".cluster").exists()), there)

    def test_what_it_installs_is_pinned(self):
        text = (HERE / "throwaway/cluster.sh").read_text()
        version = re.search(r"^VERSION=(\S+)$", text, re.M)[1]
        self.assertRegex(text, r"(?m)^SUM=[0-9a-f]{64} ")
        for line in (HERE / "throwaway/constraints.txt").read_text().splitlines()[1:]:
            self.assertRegex(line, r"^[\w-]+==[\d.]+$")
        self.assertIn(f"virtax=={version}\n", (HERE / "throwaway/constraints.txt").read_text())


if __name__ == "__main__":
    unittest.main()
