import unittest
from base64 import b64encode
from posixpath import commonpath

from blackout.files import amount, compare, grouped, named, short, told


def side(**files):
    """Files by name, each a size and a letter for every piece of it; a dot is a piece of zeros."""
    return {"files": {f"/{name}": {"size": size, "sums": b64encode(b"".join(b"\0" * 8 if c == "." else c.encode() * 8 for c in pieces)).decode()}
                      for name, (size, pieces) in files.items()}}


class Files(unittest.TestCase):
    def test_what_differs(self):
        memory = side(log=(10000, "abc"), same=(5000, "ab"), new=(36, "a"), middle=(16384, "abcd"), room=(12288, "a.."), empty=(0, ""), ours=(9, "a"))
        disk = side(log=(8000, "ab"), same=(5000, "ab"), middle=(16384, "axyd"), room=(4096, "a"), old=(4096, "a"), short=(0, ""))
        self.assertEqual(compare(memory, disk, {"/ours"}), [
            {"file": "/middle", "size": 16384, "on_disk": 16384, "differs": 8192, "from": 4096},
            {"file": "/old", "size": None, "on_disk": 4096, "differs": 4096, "from": 0},
            {"file": "/log", "size": 10000, "on_disk": 8000, "differs": 1808, "from": 8192},
            {"file": "/new", "size": 36, "on_disk": None, "differs": 36, "from": 0}])

    def test_a_size_that_no_file_has_is_refused(self):
        for size in (-1, 1 << 63, "9" * 400, "x", None):
            with self.subTest(size), self.assertRaises((ValueError, TypeError)):
                compare(side(log=(size, "a")), side())
        self.assertEqual(compare(side(log=("5", "a")), side())[0]["size"], 5)
        with self.assertRaises(ValueError):
            compare({"files": {"data/log": {"size": 1, "sums": ""}}}, side())

    def test_a_long_name_is_cut_in_the_middle(self):
        self.assertEqual(short("/data/a  b\n[12:00:00] no cut lost"), "/data/a b [12:00:00] no cut lost")
        name = "/" + "a" * 200 + "/log"
        self.assertEqual((len(short(name)), short(name)[-5:], named([name])), (121, "a/log", [short(name)]))

    def test_told_in_a_few_lines(self):
        def server(memory, disk, over=0):
            return {"files": compare(memory, disk), "over": over}
        n1 = server(side(log=(605_000, "ab" * 74), id=(36, "a"), old=(0, "")), side(log=(319_000, "ab" * 39), id=(0, ""), tmp=(9000, "abc")))
        n2 = server(side(log=(605_000, "ab" * 74), id=(36, "a"), wal=(4096, "a")), side(log=(311_000, "ab" * 38), id=(0, "")))
        self.assertEqual(told({"n1": n1, "n2": n2}, most=4), [
            "286 to 294 KB of 605 KB  /log", "removed, and there again  /tmp  at n1", "all 4 KB  /wal  at n2", "all 36 bytes  /id"])
        self.assertEqual(told({"n1": n1, "n2": n2 | {"over": 2}}, most=2), [
            "286 to 294 KB of 605 KB  /log", "removed, and there again  /tmp  at n1", "0 to 4 KB in 2 more files",
            "unknown for 2 files, too large to be compared"])
        self.assertEqual(told({"n1": server(side(), side())}), [])

    def test_many_files_are_told_by_folder(self):
        self.assertEqual(named(["/a/1", "/a/2", "/b"]), ["/a/1", "/a/2", "/b"])
        self.assertEqual(named(["/a/1", "/a/2", "/b/3", "/a/4"]), ["3 files in /a", "/b/3"])
        many = [f"/a/{day}/{hour}/{n}" for day in range(9) for hour in range(9) for n in range(2)]
        self.assertEqual(named(["/id", *many]), ["/id", "162 files in /a"])

    def test_groups_of_files_are_a_few(self):
        days = [f"/a/{day}/{hour}" for day in range(3) for hour in range(5)]
        self.assertEqual([len(grouped(days, few)) for few in (15, 14, 3, 2)], [15, 3, 3, 1])
        self.assertEqual(grouped(["/a", "/b", "/c", "/d/e", "/d/f"], 4), [["/a", "/b", "/c"], ["/d/e", "/d/f"]])
        self.assertEqual(grouped([], 4), [])

    def test_folders_that_no_disk_has_do_not_keep_it_busy(self):
        deep = [f"/{n}" + "/a" * 50_000 for n in range(100)]
        self.assertEqual(grouped(deep, 8), [deep])
        slashes = ["/" * (n + 1) + "x" for n in range(9)]
        self.assertEqual(grouped(slashes, 8), [slashes])
        self.assertEqual(named([f"{name}/y" for name in slashes]), ["9 files in " + commonpath([f"{name}/y" for name in slashes])])

    def test_more_files_than_the_agent_tells_of_are_refused(self):
        with self.assertRaises(ValueError):
            compare(side(**{str(n): (1, "a") for n in range(20_001)}), side())

    def test_amounts(self):
        self.assertEqual([amount(n, n) for n in (0, 36, 999, 1000, 999_499, 999_500, 1_250_000)],
                         ["0 bytes", "36 bytes", "999 bytes", "1 KB", "999 KB", "1.0 MB", "1.2 MB"])
        self.assertEqual(amount(400_000, 1_600_000), "0.4 to 1.6 MB")


if __name__ == "__main__":
    unittest.main()
