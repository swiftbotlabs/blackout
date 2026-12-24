import asyncio
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blackout import report
from blackout.board import Board
from blackout.case import chosen, futures, load, smallest

CASES = Path(__file__).parent.parent / "cases"


class Cases(unittest.TestCase):
    def test_every_case_loads_and_fills(self):
        for path in CASES.glob("*.toml"):
            with mock.patch.object(Path, "is_file", return_value=True):
                case = load(path, {"/usr/local/bin/virtax-control": Path("a-release")})
            text = " ".join([case.fill(t, "n1") for t in [case.urls, *case.command, *case.files.values()]])
            for left in ("{each", "{ip}", "{name}", "<ip>", "<name>"):
                self.assertNotIn(left, text, path.name)
            self.assertIn("10.200.0.1", text, path.name)
            if case.driver == "http":
                self.assertIn("{record", case.calls["write"], path.name)

    def test_the_http_driver_has_to_know_its_calls(self):
        with tempfile.TemporaryDirectory() as at:
            case = Path(at) / "c.toml"
            text = (CASES / "etcd-default.toml").read_text()
            case.write_text(re.sub("(?m)^copy = .*$", "", text))
            with self.assertRaisesRegex(ValueError, "needs to know how to copy"):
                load(case)
            case.write_text(text)
            self.assertEqual(load(case).calls["setup"][0]["call"][:4], "POST")

    def test_a_file_to_add_is_found_beside_the_case(self):
        with tempfile.TemporaryDirectory() as at:
            case = Path(at) / "c.toml"
            text = (CASES / "etcd-default.toml").read_text().replace("[client]", '[database.add]\n"/bin/mine" = "mine"\n\n[client]')
            case.write_text(text)
            with self.assertRaisesRegex(ValueError, "no such file to add"):
                load(case)
            (Path(at) / "mine").write_text("x")
            self.assertEqual(load(case).add["/bin/mine"].read_text(), "x")

    def test_a_case_takes_no_file_from_elsewhere(self):
        with tempfile.TemporaryDirectory() as at:
            (Path(at) / "cases").mkdir()
            (Path(at) / "key").write_text("secret")
            (Path(at) / "cases" / "link").symlink_to("../key")
            case, text = Path(at) / "cases" / "c.toml", (CASES / "etcd-default.toml").read_text()
            for file in ("../key", f"{at}/key", "link", "/proc/self/environ"):
                case.write_text(text.replace("[client]", f'[database.add]\n"/bin/mine" = "{file}"\n\n[client]'))
                with self.assertRaisesRegex(ValueError, "not in the case's folder"):
                    load(case)

    def test_a_case_says_what_it_needs(self):
        with self.assertRaisesRegex(ValueError, "needs --add /usr/local/bin/virtax-control=FILE"):
            load(CASES / "virtax-control.toml")
        self.assertEqual(load(CASES / "virtax-control.toml", made=True).add, {})
        given = load(CASES / "virtax-control.toml", {"/usr/local/bin/virtax-control": Path(__file__)})
        self.assertEqual(given.add, {"/usr/local/bin/virtax-control": Path(__file__)})

    def test_a_name_that_is_a_path_is_refused(self):
        with tempfile.TemporaryDirectory() as at:
            case = Path(at) / "c.toml"
            case.write_text((CASES / "etcd-default.toml").read_text().replace('name = "etcd-default"', 'name = "../../x"'))
            with self.assertRaisesRegex(ValueError, "the name of a case"):
                load(case)

    def test_futures_are_all_and_smallest_first(self):
        f = futures(3)
        self.assertEqual(f, ["KKK", "XKK", "KXK", "KKX", "XXK", "XKX", "KXX", "XXX"])
        self.assertEqual(len(set(futures(5))), 32)
        self.assertEqual(futures(2, "B"), ["KK", "BK", "KB", "BB"])

    def test_only_names_futures_and_moments(self):
        every = futures(2)
        self.assertEqual(chosen(None, every, 1), [(word, 1) for word in every])
        self.assertEqual(chosen("XK,XX@2", every, 3), [("XK", 1), ("XK", 2), ("XK", 3), ("XX", 2)])
        for wrong in ("XXX", "XX@0", "XX@4", "XX@", "", "XX@²"):
            with self.assertRaisesRegex(ValueError, "no such"):
                chosen(wrong or ",", every, 3)

    def test_smallest(self):
        self.assertEqual(smallest(["XXK", "XXX"]), ["XXK"])
        self.assertEqual(smallest(["KKX", "XXK", "KXX"]), ["KKX", "XXK"])


SAME = {"lacks": 0, "more": 0}


def result(future="K", verdict="kept", **more):
    return {"future": future, "verdict": verdict, "acked": 5, "lost": 2 if verdict == "lost" else 0, "lost_span_seconds": 1.0,
            "holes": False, "why": "", "takes_writes": verdict != "no-answer", "copies": {"n1": SAME}, "ended": {},
            "orphans": [], "directions_checked": 2, "moment": 1} | more


def run_of(*results):
    return {"case": "c", "servers": 1, "image": "i", "disks_back_seconds": None, "results": list(results)}


class Report(unittest.TestCase):
    def test_exit_codes(self):
        for code, second in [
            (0, result("X")),
            (1, result("X", "lost")),
            (1, result("X", "no-answer")),
            (1, result("X", takes_writes=False)),
            (1, result("X", copies={"n1": SAME | {"lacks": 3}})),
            (1, result("X", ended={"n1": {"ended": 4, "how": "exit status 2"}})),
            (2, result("X", "failed")),
            (2, result("X", orphans=[{}])),
        ]:
            with self.subTest(second):
                run = run_of(result(), second)
                self.assertEqual(report.exit_code(run), code)
                self.assertEqual("no cut lost" in report.table(run), code == 0)

    def test_a_cut_that_nobody_checked_is_not_judged(self):
        run = run_of(result("X", directions_checked=0))
        self.assertEqual(report.exit_code(run), 2)
        self.assertIn("NOT CHECKED", report.table(run))

    def test_a_run_that_ended_early_is_not_judged(self):
        run = run_of(result(), result("X")) | {"planned": 8}
        self.assertEqual(report.exit_code(run), 2)
        self.assertNotIn("no cut lost", report.table(run))

    def test_nothing_a_machine_says_moves_the_cursor(self):
        ended = {"n1": {"ended": 1, "how": "exit\x1b[8m", "last_words": "panic: \x1b]52;c;eA==\x07\x1b[1A\x9b2Kkept all\u202e"}}
        for r in (result("X", ended=ended), result("X", "no-answer", why="503\r\n\x1b[2J"), result("X", "failed", why="\x1b]0;x\x07")):
            table = report.table(run_of(r))
            self.assertTrue(all(c.isprintable() or c == "\n" for c in table), repr(table))

    def test_an_inconsistent_cut_is_told(self):
        self.assertIn("NOT ONE INSTANT", report.table(run_of(result(), result("X", orphans=[{}]))))

    def test_a_server_that_looks_well_and_is_not_is_told(self):
        table = report.table(run_of(result(), result("X", copies={"n1": {"lacks": 3, "more": 0}})))
        self.assertIn("kept all 5; BUT n1 stays behind by 3", table)
        self.assertIn("smallest cuts it does not recover from: n1", table)

    def test_a_server_that_ends_again_and_again_is_told_with_its_last_words(self):
        ended = {"n1": {"ended": 4, "how": "exit status 2", "last_words": "starting\npanic: the log is broken\n"}}
        self.assertIn("n1 ended by itself 4 times (exit status 2): panic: the log is broken", report.told(result("X", ended=ended)))

    def test_a_loss_in_one_of_many_tries_is_told(self):
        table = report.table(run_of(result(), result(moment=2, acked=7), result("X"), result("X"), result("X", "lost")))
        self.assertIn("frozen after 5 and 7 acknowledged writes, at 2 moments of one run", table)
        self.assertIn("kept all, 2 of 2 times", table)
        self.assertIn("1 of 3 times LOST 2 of 5", table)
        self.assertIn("smallest cuts that lose data: n1", table)

    def test_servers_are_listed_as_people_do(self):
        self.assertEqual([report.servers(w) for w in ("KKK", "XKK", "XKB", "XXX")],
                         ["no power cut", "power cut at n1", "power cut at n1 and n3", "power cut at n1, n2 and n3"])


class Terminal(io.StringIO):
    def isatty(self):
        return True


class OnScreen(unittest.TestCase):
    def test_a_terminal_shows_every_future_in_place(self):
        async def some():
            async with Board([("K", 1), ("X", 2)], out) as board:
                board.now(1, "boots")
                await asyncio.sleep(0.3)
                board.end(1, result("X", "lost"))
        out = Terminal()
        with mock.patch.dict("os.environ", {"TERM": "xterm", "COLUMNS": "200", "LINES": "50"}):
            asyncio.run(some())
        first, last = out.getvalue().split("\x1b[2A")[0], out.getvalue().split("\x1b[2A")[-1]
        self.assertIn("no power cut, moment 1     waits for its turn", first)
        self.assertIn("LOST 2 of 5", last)
        self.assertEqual(last.count("\n"), 2)


if __name__ == "__main__":
    unittest.main()
