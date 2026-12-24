import unittest
from pathlib import Path

from blackout import report
from blackout.case import futures, load, smallest_losing

CASES = Path(__file__).parent.parent / "cases"


class Cases(unittest.TestCase):
    def test_every_case_loads_and_fills(self):
        for path in CASES.glob("*.toml"):
            case = load(path)
            text = " ".join([case.fill(t, "n2") for t in [*case.command, *case.files.values()]])
            for left in ("{each", "{ip}", "{name}", "<ip>", "<name>"):
                self.assertNotIn(left, text, path.name)
            self.assertIn("10.200.0.3", text, path.name)

    def test_futures_are_all_and_smallest_first(self):
        f = futures(3)
        self.assertEqual(f, ["KKK", "XKK", "KXK", "KKX", "XXK", "XKX", "KXX", "XXX"])
        self.assertEqual(len(set(futures(5))), 32)

    def test_smallest_losing(self):
        v = dict.fromkeys(futures(3), "kept") | {"XXK": "lost", "XXX": "lost"}
        self.assertEqual(smallest_losing(v), ["XXK"])


class Report(unittest.TestCase):
    def run_of(self, *verdicts, orphans=()):
        return {"case": "c", "servers": 1, "image": "i", "results": [
            {"future": w, "verdict": v, "acked": 5, "lost": 2, "lost_span_seconds": 1.0, "holes": False, "why": "", "orphans": list(orphans), "directions_checked": 2}
            for w, v in zip(futures(1), verdicts)]}

    def test_exit_codes(self):
        self.assertEqual(report.exit_code(self.run_of("kept", "kept")), 0)
        self.assertEqual(report.exit_code(self.run_of("kept", "lost")), 1)
        self.assertEqual(report.exit_code(self.run_of("kept", "no-answer")), 2)
        self.assertEqual(report.exit_code(self.run_of("kept", "kept", orphans=[{}])), 2)

    def test_table_never_calls_a_partial_run_clean(self):
        self.assertNotIn("no cut lost", report.table(self.run_of("kept", "no-answer")))
        self.assertIn("NOT CONSISTENT", report.table(self.run_of("kept", "kept", orphans=[{}])))

    def test_a_loss_in_one_of_many_tries_is_told(self):
        run = self.run_of("kept", "kept")
        run["results"].append(run["results"][1] | {"verdict": "lost"})
        self.assertIn("1 of 2 times LOST", report.table(run))
        self.assertIn("smallest cuts that lose data: n1", report.table(run))


if __name__ == "__main__":
    unittest.main()
