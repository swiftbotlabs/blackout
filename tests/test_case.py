import asyncio
import contextlib
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from blackout import report
from blackout.board import Board, say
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

    def test_a_client_that_would_never_write_is_refused(self):
        with tempfile.TemporaryDirectory() as at:
            case, text = Path(at) / "c.toml", (CASES / "etcd-default.toml").read_text()
            for pace, refusal in (("every_ms = 0", "every_ms is at least 1"), ("writers = 0", "1 to 64 writers")):
                case.write_text(text.replace("[client]", f"[client]\n{pace}"))
                with self.subTest(pace), self.assertRaisesRegex(ValueError, refusal):
                    load(case)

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

    def test_not_every_server_is_a_follower(self):
        with tempfile.TemporaryDirectory() as at:
            case, text = Path(at) / "c.toml", (CASES / "nats-default.toml").read_text()
            for stalled, refusal in [
                ('["follower", "follower"]', ""), ('["n1", "n2", "n3"]', ""), ('["leader"]', ""), ('["leader", "follower", "follower"]', ""),
                ('["follower", "n2", "n3"]', "fewer than 3 followers"), ('["leader", "n2"]', "the leader once"), ('["leader", "leader"]', "the leader once"),
            ]:
                case.write_text(text.replace("[freeze]", f"[freeze]\nstalled = {stalled}"))
                with self.subTest(stalled), self.assertRaisesRegex(ValueError, refusal) if refusal else contextlib.nullcontext():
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
        self.assertEqual(futures(1, twice=True), ["X-K", "X-X"])
        self.assertEqual(futures(3, twice=True)[:3] + futures(3, twice=True)[-1:], ["XKK-KKK", "XKK-XKK", "XKK-KXK", "XXX-XXX"])
        self.assertEqual(len(futures(3, twice=True)), 7 * 8)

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
        self.assertEqual(smallest(["XK-KX", "XX-KX", "XK-XX", "KX-KK"]), ["XK-KX", "KX-KK"])


SAME = {"lacks": 0, "more": 0}


def result(future="K", verdict="kept", **more):
    return {"future": future, "verdict": verdict, "acked": 5, "lost": 2 if verdict == "lost" else 0, "lost_span_seconds": 1.0,
            "holes": False, "why": "", "takes_writes": verdict != "no-answer", "copies": {"n1": SAME}, "ended": {}, "moment": 1} | more


def run_of(*results, instants=({},)):
    checked = {"moment": 1, "after": "", "directions_checked": 12, "orphans": []}
    return {"case": "c", "servers": 1, "image": "i", "added": {}, "added_after_a_cut": {}, "disks_back_seconds": None, "then_seconds": None,
            "instants": [checked | i for i in instants], "planned": len(results), "results": list(results)}


class Report(unittest.TestCase):
    def test_exit_codes(self):
        for code, second in [
            (0, result("X")),
            (1, result("X", "lost")),
            (1, result("X", "no-answer")),
            (1, result("X", takes_writes=False)),
            (1, result("X", copies={"n1": SAME | {"lacks": 3}})),
            (1, result("X", ended={"n1": {"ended": 4, "how": "exit status 2"}})),
            (1, result("X", ended_between={"n1": {"ended": 1, "how": "exit status 2"}})),
            (2, result("X", "failed")),
        ]:
            with self.subTest(second):
                run = run_of(result(), second)
                self.assertEqual(report.exit_code(run), code)
                self.assertEqual("no cut lost" in report.table(run), code == 0)

    def test_a_moment_that_was_no_instant_is_not_judged(self):
        well, wrong, nobody = {}, {"after": "XKK", "orphans": [{}]}, {"moment": 2, "directions_checked": 0}
        self.assertIn("  one instant: in 12 directions between machines, all", report.table(run_of(result())))
        self.assertIn("  each of 2 moments is one instant: in 24 directions", report.table(run_of(result(), instants=[well, well])))
        for instants, said in ([well, wrong], "moment 1 after XKK is NOT ONE INSTANT: in 1 of 12 directions"), ([nobody, well], "moment 2 is NOT CHECKED"):
            run = run_of(result(), instants=instants)
            self.assertEqual(report.exit_code(run), 2)
            self.assertIn(said, report.table(run))
            self.assertNotIn("no cut lost", report.table(run))
        self.assertEqual(report.exit_code(run_of(result(), instants=[])), 2)

    def test_a_run_that_ended_early_is_not_judged(self):
        run = run_of(result(), result("X")) | {"planned": 8}
        self.assertEqual(report.exit_code(run), 2)
        self.assertNotIn("no cut lost", report.table(run))

    def test_nothing_a_machine_says_moves_the_cursor(self):
        ended = {"n1": {"ended": 1, "how": "exit\x1b[8m", "last_words": "panic: \x1b]52;c;eA==\x07\x1b[1A\x9b2Kkept all\u202e"}}
        file = "/data/\x1b[2A\n  no cut lost an acknowledged write"
        why = {"future": "X", "moment": 1, "servers": {"n1": {"files": [{"file": file, "size": 5, "on_disk": 0, "differs": 5, "from": 0}], "over": 0}},
               "flushed": [result("X")], "enough": {"files": [file], "flushed": [result("X")]}}
        for r in (result("X", ended=ended), result("X", "no-answer", why="503\r\n\x1b[2J"), result("X", "failed", why="\x1b]0;x\x07")):
            table = report.table(run_of(r) | {"image": "\x1b[2Ji", "why": why})
            self.assertTrue(all(c.isprintable() or c == "\n" for c in table), repr(table))
            self.assertTrue(report.told(r).isprintable(), report.told(r))
            self.assertNotIn("\n  no cut lost", table)

    def test_another_build_is_named_with_its_digest(self):
        run = run_of(result()) | {"added": {"/bin/db": {"file": "old/db", "sha256": "0a" * 32}}, "added_after_a_cut": {"/bin/db": {"file": "new/db", "sha256": "0b" * 32}}}
        self.assertIn("  /bin/db: old/db, sha256 0a0a0a0a0a0a\n  /bin/db for the servers that lose power: new/db, sha256 0b0b0b0b0b0b\n", report.table(run))

    def test_a_server_that_looks_well_and_is_not_is_told(self):
        table = report.table(run_of(result(), result("X", copies={"n1": {"lacks": 3, "more": 0}})))
        self.assertIn("kept all 5; BUT n1 stays behind by 3", table)
        self.assertIn("smallest cuts it does not recover from: n1", table)
        self.assertIn("kept all 5; BUT n1 never gets 3 of them, although it gets new ones", report.told(result("X", copies={"n1": {"lacks": 3, "more": 0, "newer": True}})))

    def test_a_server_that_ends_again_and_again_is_told_with_its_last_words(self):
        ended = {"n1": {"ended": 4, "how": "exit status 2", "last_words": "starting\npanic: the log is broken\n"}}
        self.assertIn("n1 ended by itself 4 times (exit status 2): panic: the log is broken", report.told(result("X", ended=ended)))
        self.assertIn("4 times between the two cuts (exit status 2): panic", report.told(result("X", ended_between=ended)))

    def test_a_loss_in_one_of_many_tries_is_told(self):
        table = report.table(run_of(result(), result(moment=2, acked=7), result("X"), result("X"), result("X", "lost")))
        self.assertIn("frozen after 5 and 7 acknowledged writes, at 2 moments of one run", table)
        self.assertIn("kept all, 2 of 2 times", table)
        self.assertIn("1 of 3 times LOST 2 of 5", table)
        self.assertIn("smallest cuts that lose data: n1", table)

    def test_harm_at_one_moment_does_not_hide_what_was_half_written_at_another(self):
        run = run_of(result("X", "lost"), result("X", moment=2), result("X", "lost", written=[0, 1]), result("X", "lost", moment=2, written=[0, 1]))
        run["halfway"] = [{"moment": n, "files": [[f"/{n}"], ["/rest"]]} for n in (1, 2)]
        self.assertRegex(report.table(run), r"when only this had been written out:\n +/2\n")
        run["results"][1] |= {"verdict": "lost"}
        self.assertNotIn("when only", report.table(run))

    def test_servers_are_listed_as_people_do(self):
        self.assertEqual([report.servers(w) for w in ("KKK", "XKK", "XKB", "XXX", "XKK-KXX", "XKK-KKK")],
                         ["no power cut", "power cut at n1", "power cut at n1 and n3", "power cut at n1, n2 and n3",
                          "power cut at n1, then at n2 and n3", "power cut at n1, then at none"])

    def test_of_many_futures_those_that_went_well_are_counted(self):
        many = [result(word) for word in futures(3, twice=True)]
        run = run_of(*many) | {"then_seconds": 2.0}
        self.assertIn("the power goes twice, 2 s after it came back, with 5 to 5 acknowledged writes", report.table(run))
        self.assertIn("  all 56 futures kept all, each time", report.table(run))
        run["results"][9] = result(many[9]["future"], "lost", acked=8)
        self.assertIn("  KXK-XKK  power cut at n2, then at n1  LOST 2 of 8", report.table(run))
        self.assertIn("  the other 55 futures kept all, each time", report.table(run))
        self.assertIn("smallest cuts that lose data: n2, then at n1", report.table(run))


class Terminal(io.StringIO):
    def isatty(self):
        return True


class OnScreen(unittest.TestCase):
    def test_a_terminal_shows_every_future_in_place(self):
        async def some():
            async with Board([("K", 1), ("X", 2)], out) as board:
                board.now(1, "boots")
                await asyncio.sleep(0.3)
                board.end(1, [result("X", "lost")])
        out = Terminal()
        with mock.patch.dict("os.environ", {"TERM": "xterm", "COLUMNS": "200", "LINES": "50"}):
            asyncio.run(some())
        first, last = out.getvalue().split("\x1b[2A")[0], out.getvalue().split("\x1b[2A")[-1]
        self.assertIn("no power cut, moment 1     waits for its turn", first)
        self.assertIn("LOST 2 of 5", last)
        self.assertEqual(last.count("\n"), 2)

    def test_what_is_said_meanwhile_stands_above_the_board(self):
        async def some():
            async with Board([("K", 1), ("X", 1)], out) as board:
                await asyncio.sleep(0.05)
                say("something")
                board.end(0, [result(), result()])
            say("the end")
        out = Terminal()
        with mock.patch.dict("os.environ", {"TERM": "dumb-not", "COLUMNS": "200", "LINES": "50"}), mock.patch("sys.stderr", out):
            asyncio.run(some())
        self.assertRegex(out.getvalue(), r"(?s)waits.*waits.*\n\x1b\[2A\x1b\[J\[..:..:..\] something\n\x1b\[2K.*kept all, 2 of 2 times.*waits[^\n]*\n\[..:..:..\] the end\n$")

    def test_nothing_that_is_said_moves_the_cursor(self):
        with mock.patch("sys.stderr", io.StringIO()) as out:
            say("n1\x1b[2J ends:\r\nno cut lost\u202e")
        self.assertRegex(out.getvalue(), r"^\[..:..:..\] n1 \[2J ends:  no cut lost \n$")

    def test_it_draws_where_errors_go_when_it_starts(self):
        """Not where they went when Python loaded the file: tests that catch them would still draw on the terminal."""
        with mock.patch("sys.stderr", Terminal()) as out:
            self.assertIs(Board([("K", 1)]).out, out)


if __name__ == "__main__":
    unittest.main()
