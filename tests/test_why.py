import asyncio
import contextlib
import importlib.util
import unittest

if importlib.util.find_spec("virtax"):
    from blackout.why import FEW, fewest, narrow


class Disk:
    """A database on it is well when each of these sets has a file that was flushed."""

    def __init__(self, *needs):
        self.needs, self.rounds, self.futures, self.together = [set(n) for n in needs], 0, 0, 0

    async def flushed(self, steps):
        self.rounds += 1
        sofar, after = set(), []
        for step in steps:
            sofar |= set(step)
            after.append(frozenset(sofar))
        return after

    async def kept(self, disks):
        self.futures += 1
        self.together += 1
        self.most = max(getattr(self, "most", 0), self.together)
        await asyncio.sleep(0)
        self.together -= 1
        return all(need & disks for need in self.needs)


def look(disk, files, at_once=1, search=None):
    found, disks = asyncio.run((search or narrow)(files, disk.flushed, disk.kept, at_once))
    return found, set(disks)


@unittest.skipUnless(importlib.util.find_spec("virtax"), "needs the virtax SDK")
class Fewest(unittest.TestCase):
    def test_what_is_found_is_enough_and_nothing_of_it_can_be_left_out(self):
        files = [f"/data/{c}" for c in "abcdefg"]
        for needed in ("a", "g", "d", "ag", "bcf", "abcdefg"):
            for at_once in (1, 2, 8):
                with self.subTest(needed=needed, at_once=at_once):
                    disk = Disk(*({f"/data/{c}"} for c in needed))
                    found, flushed = look(disk, files, at_once)
                    self.assertEqual((sorted(found), flushed), ([f"/data/{c}" for c in needed], set(found)))
                    self.assertLessEqual(disk.rounds, len(needed) + 1)

    def test_one_of_two_that_would_each_do_is_enough(self):
        for at_once in (1, 3):
            self.assertEqual(look(Disk({"/a", "/c"}), ["/a", "/b", "/c"], at_once), (["/a"], {"/a"}))

    def test_one_at_a_time_halves_what_is_left(self):
        disk = Disk({"/e"})
        self.assertEqual(look(disk, [f"/{c}" for c in "abcdefgh"])[0], ["/e"])
        self.assertEqual((disk.most, disk.futures), (1, 3 + 1))  # which of eight, and that none before it is needed too
        disk = Disk({"/e"})
        look(disk, [f"/{c}" for c in "abcdefgh"], at_once=8)
        self.assertEqual((disk.most, disk.futures), (7, 7 + 4))

    def test_of_many_files_first_the_folders(self):
        logs, rest = [f"/data/wal/{i}" for i in range(30)], [f"/data/rest/{i}" for i in range(30)]
        disk = Disk(*({log} for log in logs))
        found, flushed = look(disk, [*rest, "/data/id", *logs])
        self.assertEqual((sorted(found), flushed), (sorted(logs), set(logs)))
        self.assertLessEqual(disk.futures, 12)
        disk = Disk({"/data/new/id"})
        self.assertEqual(look(disk, [*logs, "/data/new/other", "/data/new/id"])[0], ["/data/new/id"])
        self.assertEqual(look(Disk({"/data/id"}), [*logs, "/data/id"])[0], ["/data/id"])
        self.assertGreater(len(logs), FEW)

    def test_many_files_of_one_folder_are_told_apart_too(self):
        logs = [f"/data/wal/{i}" for i in range(29)]
        for needed in [logs[13]], [logs[28], logs[0]], logs[3:7], logs:
            for at_once in (1, 8):
                with self.subTest(needed=needed, at_once=at_once):
                    found, flushed = look(Disk(*({log} for log in needed)), logs, at_once)
                    self.assertEqual((sorted(found), flushed), (sorted(needed), set(needed)))

    def test_of_many_folders_first_those_that_they_are_in(self):
        tables = [f"/data/db/{day}/{hour}/{n}" for day in range(10) for hour in range(8) for n in range(3)]
        disk = Disk({"/data/db/7/3/1"})
        steps, flushed = [], disk.flushed

        async def counted(groups):
            steps.append(len(groups))
            return await flushed(groups)
        disk.flushed = counted
        for of in tables, tables[:8 * 24]:  # ten days are too many to be told apart at once
            self.assertEqual(look(disk, ["/data/id", *of], at_once=4)[0], ["/data/db/7/3/1"])
        self.assertLessEqual(max(steps), 1 + FEW)

    def test_a_future_that_was_not_judged_ends_the_search_when_the_others_have_ended(self):
        for bad, ends in (2, True), (7, False):  # the seventh says nothing that the fifth did not
            disk = Disk({"/e"})

            async def kept(disks, disk=disk, bad=bad):
                if len(disks) == bad:
                    raise ValueError("it broke off")
                return await disk.kept(disks)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "it broke off") if ends else contextlib.nullcontext():
                asyncio.run(narrow([f"/{c}" for c in "abcdefgh"], disk.flushed, kept, 8))
            self.assertEqual(disk.together, 0)

    def test_a_single_group_is_the_answer(self):
        disk = Disk({"/a"})
        self.assertEqual(look(disk, [["/a", "/b"]], search=fewest), ([["/a", "/b"]], {"/a", "/b"}))
        self.assertEqual((disk.rounds, disk.futures), (1, 0))


if __name__ == "__main__":
    unittest.main()
