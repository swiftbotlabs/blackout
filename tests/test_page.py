"""The page docs/index.html shows what results/nats-default.json holds and what `blackout show` prints of it, and nothing else."""
import json
import sys
import unittest
from pathlib import Path

from blackout import report

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "docs"))
import build  # noqa: E402

SHOWN = json.loads((HERE / "docs/runs.js").read_text().removeprefix("const RUN = ").removesuffix(";\n"))
TEXT = (HERE / build.FILE).read_text()
RUN = json.loads(TEXT)


class Page(unittest.TestCase):
    def test_the_page_is_what_build_writes(self):
        runs, html = build.page(build.data())
        self.assertEqual(runs, (HERE / "docs/runs.js").read_text())
        self.assertEqual(html, (HERE / "docs/index.html").read_text())

    def test_every_choice_has_its_own_run(self):
        self.assertEqual(set(SHOWN["futures"]), {f"{moment}-{word}" for moment in (1, 2, 3) for word in build.FUTURES})
        self.assertEqual(len(RUN["results"]), 24)
        for r in RUN["results"]:
            with self.subTest(moment=r["moment"], future=r["future"]):
                there = SHOWN["futures"][f"{r['moment']}-{r['future']}"]
                self.assertEqual((there["acked"], there["lost"], there["seconds"], there["words"]), (r["acked"], r["lost"], r["lost_span_seconds"], report.told(r)))
                self.assertFalse(r["holes"])  # the dots show the lost writes as the last ones
                self.assertEqual(there["verdict"], "lost" if r["lost"] else "kept")  # "agreed again, and took new writes" is said of all that lost nothing

    def test_the_lines_that_are_linked_are_the_record(self):
        lines = TEXT.splitlines()
        for name, there in [*SHOWN["futures"].items(), *((SHOWN["why"]["of"], r) for r in SHOWN["why"]["all"] + SHOWN["why"]["only"])]:
            first, last = there["lines"]
            record = json.loads("\n".join(lines[first - 1:last]).rstrip(","))
            self.assertEqual(record, json.loads(there["raw"]))
            self.assertEqual(name, f"{record.get('moment', 1)}-{record.get('future', 'XXX')}")
            self.assertEqual((record["acked"], record["lost"]), (there["acked"], there["lost"]))

    def test_the_missing_flush_is_what_blackout_found(self):
        why = SHOWN["why"]
        printed = report.table(RUN)
        self.assertEqual(why["of"], f"{RUN['why']['moment']}-{RUN['why']['future']}")
        for line in why["unflushed"]:
            self.assertIn(line, printed)
        self.assertEqual([[r["lost"] for r in why[which]] for which in ("all", "only")], [[0], [0, 0, 0]])
        self.assertEqual(len(why["enough"]), 1)
        self.assertRegex(why["enough"][0], r"/_js_/S-R3F-\w+/msgs/1\.blk$")  # the page calls it the Raft log

    def test_every_power_cut_of_a_worker_is_there(self):
        here = {r["file"]: (g["what"], r) for g in SHOWN["workers"] for r in g["runs"]}
        files = {f"results/real-cuts/{f.name}" for f in (HERE / "results/real-cuts").glob("*.json")}
        self.assertEqual(files - set(here), {"results/real-cuts/etcd-n2-alone.json"})  # one server on the worker, not two
        self.assertEqual(len(here), 49)   # 2 on 0.1.19, 2 with our own repair, then nine each on 0.1.21, 0.1.22, 0.1.23, 0.1.28 and 0.1.30
        for file, (what, shown) in here.items():
            with self.subTest(file):
                run = json.loads((HERE / file).read_text())
                r = run["result"]
                self.assertEqual((shown["acked"], shown["lost"], shown["words"], shown["at"], shown["virtax"], shown["on"]), (r["acked"], r["lost"], report.told(r), run["at"], run["virtax"]["sdk"], ["n2", "n3"]))
                self.assertIn(run["virtax"]["sdk"], what)
                self.assertEqual("repaired" in file, "our own repair" in what)
                self.assertEqual(shown["seconds"], None if r["holes"] else r["lost_span_seconds"])
                if not r["lost"]:  # "agreed again and took new writes"
                    self.assertEqual((report.outcome(r), shown["apart"]), ("kept", []))
                else:  # "on another worker"
                    self.assertEqual([name for name, _ in shown["apart"]], ["n1"])

    def test_the_page_asks_nobody_else(self):
        html = (HERE / "docs/index.html").read_text()
        self.assertIn("default-src 'none'; script-src 'self'", html)
        for file in ("page.js", "page.css"):
            self.assertNotRegex((HERE / "docs" / file).read_text(), r"fetch\(|XMLHttpRequest|innerHTML|@import|url\(http")


if __name__ == "__main__":
    unittest.main()
