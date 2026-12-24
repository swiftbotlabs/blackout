"""Whole runs, against a cluster that is only a model: its servers keep every write in memory and flush late. What a run
does to virtax is real, down to the order of the calls; what it finds has to follow from the model."""
import argparse
import asyncio
import contextlib
import importlib.util
import io
import itertools
import json
import tempfile
import unittest
from ipaddress import ip_network
from pathlib import Path
from types import SimpleNamespace as Thing
from unittest import mock

HERE = Path(__file__).parent

if importlib.util.find_spec("virtax"):
    import virtax

    from blackout import clean, lab, report
    from blackout.case import load
    from blackout.clean import left, sweep
    from blackout.run import held_still, run


class Model:
    """The calls of the SDK that blackout makes. A disk holds the writes that were flushed, a machine those in memory."""

    def __init__(self, unflushed: int = 5) -> None:
        self.ids, self.unflushed, self.calls, self.woke, self.broken = itertools.count(1), unflushed, [], [], None
        self.ended, self.waited, self.stuck = {}, {}, None  # by the names of machines
        self.full, self.busy = "", 0  # a worker without room, and how often a disk is still being written
        self.careless = lambda points: False  # whether a cut was wrong, by the points of its machines
        self.addresses = "10.64.0.0/10"  # of the cluster's machines
        self.machines, self.points, self.disks, self.networks = {}, {}, {}, {}
        self.cluster = Thing(version=self.answer(Thing(build="a model")))
        self.image = Thing(oci=self.oci)
        self.fs = Thing(write=self.answer(None))
        self.inside = Thing(exec=self.exec)
        self.network = Thing(create=self.new_network, list=self.lists(self.networks), remove=self.removes(self.networks))
        self.disk = Thing(from_image=self.new_disk, copy=self.copy, update=self.update, ready=self.same, remove=self.removes(self.disks),
                          list=self.lists(self.disks))
        self.point = Thing(ready=self.stored, get=self.get, list=self.lists(self.points), remove=self.removes(self.points))
        self.machine = Thing(create=self.create, pause=self.pause, capture=self.capture, resume=self.resume, stop=self.stop,
                             remove=self.removes(self.machines), list=self.lists(self.machines))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    def answer(self, what):
        async def given(*_, **__):
            return what
        return given

    async def same(self, thing):
        return thing

    def put(self, there, **thing):
        made = Thing(id=f"{len(there)}-{next(self.ids)}", **thing)
        there[made.id] = made
        return made

    def lists(self, there):
        async def matching(labels=None, unused=False, network=None):
            used = {d.disk for m in self.machines.values() for d in m.shape.devices if hasattr(d, "disk")}
            return [t for t in list(there.values()) if (not labels or labels.items() <= t.labels.items())
                    and not (unused and t.id in used) and (network is None or t.network == network)]
        return matching

    def removes(self, there):
        async def remove(thing, disks=None):
            if there is self.networks and any(m.network == thing.id for m in self.machines.values()):
                raise virtax.VirtaxError("a model", "a machine is on it")
            if there is self.machines and thing.wanted != "stopped":
                raise virtax.VirtaxError("a model", "it cannot do this in the phase it is in")
            if disks:
                self.disks.pop(thing.shape.devices[0].disk, None)
            del there[getattr(thing, "id", thing)]
        return remove

    async def get(self, id):
        if id not in self.points:
            raise virtax.VirtaxError("a model", "no such point")
        return self.points[id]

    async def new_network(self, name, range, labels):
        if range and not ip_network(range).subnet_of(ip_network(self.addresses)):
            raise virtax.Invalid(virtax.NotInAddresses(range=range, addresses=self.addresses), "the range is not within the addresses")
        return self.put(self.networks, name=name, range=range, labels=labels)

    async def new_disk(self, image="", labels=None, name=None, wait=True, held=()):
        return self.put(self.disks, name=name, labels=labels, held=set(held), says=Thing(workdir="/", user=""))

    async def oci(self, image, labels):
        return virtax.FromOci(disk=await self.new_disk(labels=labels))

    async def copy(self, disk, labels, wait):
        await asyncio.sleep(0)
        if self.busy:
            self.busy -= 1
            raise virtax.Conflict(virtax.DiskNotLetGo(disk="d", worker="w1"), "another worker has not let the disk go yet")
        return await self.new_disk(labels=labels, held=self.disks[getattr(disk, "id", disk)].held)

    async def update(self, disk, labels):
        disk.labels = labels
        return disk

    async def create(self, start, name, devices, labels, wait, on=None, **more):
        if self.broken and self.broken in name or on and on == self.full:
            raise virtax.VirtaxError("a model", "no room")
        disk = self.disks[getattr(start.disk, "id", start.disk)]
        frozen = self.points[start.point] if isinstance(start, virtax.FromPoint) else None
        held = set(frozen.memory if frozen else disk.held)
        net = next((d for d in devices if isinstance(d, virtax.NetDevice)), None)
        self.woke.append(("wake" if frozen else "boot", name))
        shape = Thing(devices=[Thing(name="boot", disk=disk.id), virtax.NetDevice(name="eth0", network="", address=f"10.99.0.{len(self.machines)}")])
        return virtax.Arrived(machine=self.put(
            self.machines, name=name, on=on or f"w{len(self.machines) % 2}", labels=labels, phase="running", wanted="running", shape=shape, memory=held, network=net and net.network, waiting=None,
            ledger=frozen.ledger if frozen else 0, life=frozen.life if frozen else f"life {next(self.ids)}", point=frozen and frozen.id))

    async def pause(self, machine, wait):
        self.calls.append(("pause", machine.name))
        await asyncio.sleep(0)
        machine.phase = "paused"
        return virtax.Arrived(machine=machine)

    async def capture(self, machine, name, labels):
        self.calls.append(("capture", machine.name))
        disk = await self.new_disk(labels={}, held=self.disks[machine.shape.devices[0].disk].held)
        return self.put(self.points, name=name, labels=labels, memory=set(machine.memory), ledger=machine.ledger, life=machine.life, failed=None,
                        disks=[Thing(name="boot", disk=disk.id)])

    async def stored(self, point):
        self.calls.append(("stored", point.name))
        await asyncio.sleep(0)
        return point

    async def resume(self, machine, wait=False):
        self.calls.append(("resume", machine.name))
        machine.phase = "running"

    async def stop(self, machine, wait, force=False):
        if self.stuck and self.stuck in machine.name:
            await asyncio.Event().wait()
        machine.phase = machine.wanted = "stopped"

    # What the agent in a machine says

    @contextlib.asynccontextmanager
    async def said(self, text):
        async def words():
            yield virtax.Output(bytes=text.encode())
            yield virtax.Exited(code=0)
        yield words()

    async def exec(self, machine, command):
        return self.said(json.dumps(self.agent(machine, json.loads(command[-1]))) if "ctl" in command else "")

    def agent(self, machine, asked):
        servers = [m for m in self.machines.values() if m.network == machine.network and not m.name.endswith("client")]
        match asked["do"]:
            case "together":
                self.woke.append((f"waits for {len(asked['arg']['peers'])}", machine.name))
                return "ok"
            case "go on" if asked["to"] == "node":
                self.woke.append(("go on", machine.name))
                return {"alone_ms": 7, "held_ms": 300}
            case "state":  # time goes on between two questions: ten more writes, all but the last few of them flushed
                machine.ledger += 10
                for m in servers:
                    m.memory = set(range(machine.ledger))
                    self.disks[m.shape.devices[0].disk].held = set(range(machine.ledger - self.unflushed))
                return {"acked": machine.ledger, "unknown": 0}
            case "stop":
                return {"unknown": 0}
            case "check":
                held = set().union(*(m.memory for m in servers))
                lost = machine.ledger - len(held)
                return {"verdict": "lost" if lost else "kept", "acked": machine.ledger, "lost": lost, "lost_span_seconds": lost / 10,
                        "holes": 0, "takes_writes": True, "copies": {}}
            case "server":
                return {"ended": self.ended.get(machine.name, 0), "how": "exit status 2", "disk_waited_ms": self.waited.get(machine.name, 0)}
            case "seen":  # each server has had seven packets from the client
                client = next(m for m in self.machines.values() if m.network == machine.network and m.name.endswith("client"))
                got = {"10.200.0.100": {"number": 7, "mark": "m", "life": client.life}} if machine in servers else {}
                return {"life": machine.life, "from": got}
            case "sent":
                mark = "" if self.careless({m.point for m in servers}) else "m"
                return {at: {"mark": mark, "last": n} for at, n in asked["arg"]["numbers"].items()}
        return {}


@unittest.skipUnless(importlib.util.find_spec("virtax"), "needs the virtax SDK")
class Runs(unittest.TestCase):
    def go(self, model, case="nats-default", **args):
        """One run of a case with three servers, in no time. Returns its exit code and its result."""
        args = {"only": None, "parallel": 2, "moments": 1, "between": 1, "times": 1, "add": [], "disks_back": None, "careless": None, "then": None, "no_writeback": False,
                "hold": False, "hunt": None, "again": None, "keep": False, "out": str(self.at / "out.json"), "agent": __file__} | args
        sleep = asyncio.sleep
        with (mock.patch("virtax.AsyncClient", lambda: model), mock.patch("asyncio.sleep", lambda _: sleep(0)),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            async def whole():
                model.run = asyncio.ensure_future(run(load(HERE.parent / "cases" / f"{case}.toml"), argparse.Namespace(**args)))
                return await model.run
            code = asyncio.run(whole())
        result = json.loads(Path(args["out"]).read_text())
        self.assertEqual(code, report.exit_code(result))
        return code, result

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = Path(folder.name)

    def left(self, model):
        return {run: dict(what) for run, what in asyncio.run(left(model)).items() if run != "prepared images"}

    def test_only_the_cut_that_takes_every_memory_loses(self):
        model = Model(unflushed=5)
        code, result = self.go(model)
        self.assertEqual({r["future"]: r.get("lost") for r in result["results"]},
                         {"KKK": 0, "XKK": 0, "KXK": 0, "KKX": 0, "XXK": 0, "XKX": 0, "KXX": 0, "XXX": 5})
        self.assertEqual((code, self.left(model)), (1, {}))
        self.assertEqual(self.go(Model(unflushed=0))[0], 0)

    def test_nobody_is_captured_before_all_are_paused_nor_let_go_before_all_are_stored(self):
        model = Model()
        self.go(model, only="KKK")
        self.assertEqual([what for what, _ in model.calls], ["pause"] * 4 + ["capture"] * 4 + ["stored"] * 4 + ["resume"] * 4)

    def test_no_fork_goes_on_before_all_are_awake_and_those_of_the_check_never_do(self):
        model = Model(unflushed=0)
        _, result = self.go(model, only="XKK-XKK", then=2)
        check = ["wake"] * 4 + ["waits for 3"] * 4
        future = ["wake"] * 3 + ["waits for 2"] * 3 + ["go on"] * 3 + ["boot"]
        self.assertEqual([what for what, name in model.woke if "helper" not in name][4:], check + future + check + future)
        self.assertEqual({(r["alone_ms"], r["held_ms"]) for r in (result["instants"][1], result["results"][0])}, {(7, 300)})
        self.assertIn("held still until all were awake, for at most 0.3 s, and had had at most 7 ms of processor time", report.table(result))

    def test_who_is_held_still_is_not_whom_the_client_writes_through(self):
        for now, wished, held in [
            ({"leads": "n2", "through": "n1"}, ("follower",), ["n3"]),
            ({"leads": "n2", "through": "n2"}, ("follower",), ["n1"]),
            ({"leads": "n2", "through": "n1"}, ("follower", "follower"), ["n3", "n1"]),  # there is nobody else
            ({"leads": "n2", "through": "n1"}, ("follower", "n3"), ["n1", "n3"]),
            ({"leads": "n2", "through": "n2"}, ("leader",), ["n2"]),
            ({"leads": "n2", "through": "n1"}, ("leader", "follower"), ["n2", "n3"]),
            ({}, ("n2",), ["n2"]),
        ]:
            with self.subTest(now=now, wished=wished):
                self.assertEqual(held_still(Thing(nodes=["n1", "n2", "n3"], stalled=wished), **now), held)

    def test_a_moment_that_is_held_can_be_gone_back_to(self):
        model, found = Model(), str(self.at / "found.json")
        _, first = self.go(model, moments=2, hold=True, out=found, only="KKK,XXX")
        self.assertEqual(self.left(model), {first["run"]: {"points": 8}})
        boots = len(model.calls)
        code, again = self.go(model, again=found, only="XXX@2,KKK@1", times=2)
        self.assertEqual([(r["future"], r["moment"], r["lost"]) for r in again["results"]], [("KKK", 1, 0)] * 2 + [("XXX", 2, 5)] * 2)
        self.assertEqual((code, len(model.calls)), (1, boots))  # nothing was frozen again
        self.assertEqual(self.left(model), {first["run"]: {"points": 8}})
        with self.assertRaisesRegex(ValueError, "nats-default with 3 servers of .*/nats"):  # what it held is another database
            self.go(model, case="etcd-default", again=found)
        other = self.at / "other.json"
        other.write_text(json.dumps(first | {"image": "nats:0"}))
        with self.assertRaisesRegex(ValueError, "nats:0"):
            self.go(model, again=str(other))
        asyncio.run(sweep(model, {first["run"]}, print))
        self.assertEqual(self.left(model), {})
        with self.assertRaisesRegex(virtax.VirtaxError, "no such point"):
            self.go(model, again=found)

    def test_a_hunt_keeps_the_first_moment_in_which_something_goes_wrong(self):
        model, found, meanwhile = Model(), str(self.at / "found.json"), []

        def agent(machine, asked, agent=model.agent):
            model.unflushed = 5 if model.calls.count(("pause", "source-client")) == 2 else 0  # at the third freeze
            if asked["do"] == "check":
                meanwhile.append({m.phase for m in model.machines.values() if m.name.startswith("source")})
            return agent(machine, asked)
        model.agent = agent
        code, first = self.go(model, hunt=9, only="KKK,XXX", times=2, out=found)
        self.assertEqual([(r["future"], r["moment"], r["lost"]) for r in first["results"] if r["lost"]], [("XXX", 3, 5)] * 2)
        self.assertEqual((code, len(first["instants"]), first["planned"], len(first["results"]), len(first["held"])), (1, 3, 12, 12, 1))
        self.assertEqual(meanwhile, [{"paused"}] * 12)
        self.assertEqual(self.left(model), {first["run"]: {"points": 4}})
        self.assertIn("a hunt through 3 of up to 9 moments: something went wrong at the last one, and it is held", report.table(first))
        code, again = self.go(model, again=found, only="XXX", times=3)
        self.assertEqual((code, [r["lost"] for r in again["results"]]), (1, [5, 5, 5]))

    def test_a_hunt_in_vain_leaves_nothing_and_takes_no_more_room_with_every_moment(self):
        model, there = Model(unflushed=0), []

        def agent(machine, asked, agent=model.agent):
            if asked["do"] == "check":
                there.append((len(model.points), sum(bool(d.labels) for d in model.disks.values())))
            return agent(machine, asked)
        model.agent = agent
        code, result = self.go(model, hunt=6, only="BKK", disks_back=5.0, case="nats-one-behind")
        self.assertEqual((code, len(result["instants"]), self.left(model)), (0, 6, {}))
        self.assertEqual(len(set(there)), 1)
        self.assertIn("a hunt through 6 of up to 6 moments: nothing went wrong at any of them", report.table(result))
        self.assertRegex(report.table(result), r"frozen after \d+ to \d+ acknowledged writes, at 6 moments of one run")

    def test_two_cuts_that_are_harmless_alone_can_lose_together(self):
        """In the model a server that lost power gets nothing back from the others, so once the power was gone at each of
        them, at whatever time, what was not flushed is lost."""
        model = Model(unflushed=5)
        code, result = self.go(model, then=2)
        gone = {r["future"]: {i for i, c in enumerate(r["future"].replace("-", "")) if c == "X"} for r in result["results"]}
        self.assertEqual(len(gone), 56)
        for r in result["results"]:
            with self.subTest(r["future"]):
                self.assertEqual(r["lost"], 5 if {i % 3 for i in gone[r["future"]]} == {0, 1, 2} else 0)
        self.assertEqual((code, self.left(model)), (1, {}))
        with self.assertRaisesRegex(ValueError, "disks-back"):
            self.go(model, then=2, disks_back=5.0)

    def test_what_a_second_cut_needed_is_given_back_before_the_next(self):
        model, there = Model(), []

        def agent(machine, asked, agent=model.agent):
            if asked["do"] == "check":
                there.append((len(model.networks), len(model.points)))
            return agent(machine, asked)
        model.agent = agent
        self.go(model, then=2, only="XKK-KKK,KXK-KKK,KKX-KKK,KKX-XXX", parallel=1)
        self.assertEqual(there, [(1, 8)] * 4)  # the future itself; the points of the first cut and of this second one

    def test_a_fix_can_be_tried_on_what_two_cuts_left(self):
        model, found, written = Model(), str(self.at / "found.json"), []

        async def write(machine, path, held, mode):
            written.append((path, held))
        _, first = self.go(model, hold=True, out=found, only="KKK")
        model.fs.write = write
        code, result = self.go(model, again=found, add=[("/bin/db", Path(__file__))], then=2, only="XKK-KXK,KXK-KKK,KXK-XXX", parallel=1)
        self.assertEqual({r["future"]: r["lost"] for r in result["results"]}, {"XKK-KXK": 0, "KXK-KKK": 0, "KXK-XXX": 5})
        self.assertEqual(written, [("/target/bin/db", Path(__file__).read_bytes())] * 9)  # three disks, at the first cut and two second ones
        self.assertEqual((result["added"], list(result["added_after_a_cut"])), ({}, ["/bin/db"]))
        self.assertEqual((code, self.left(model)), (1, {first["run"]: {"points": 4}}))

    def test_a_future_that_cannot_be_frozen_again_spoils_no_other(self):
        model = Model(unflushed=0)
        model.broken = "KXK-n2"
        code, result = self.go(model, then=0, only="XKK-KKK,KXK-KKK,KXK-XXX")
        self.assertEqual({r["future"]: r["verdict"] for r in result["results"]}, {"XKK-KKK": "kept", "KXK-KKK": "failed", "KXK-XXX": "failed"})
        self.assertEqual((code, self.left(model)), (2, {}))

    def test_every_moment_is_checked_on_forks_of_all_its_machines(self):
        """Also one of which only futures without a second survivor are lived through, who could be asked."""
        model = Model(unflushed=0)
        code, result = self.go(model, moments=2, only="XXX")
        self.assertEqual([(i["moment"], i["after"], i["directions_checked"], i["orphans"]) for i in result["instants"]], [(1, "", 3, []), (2, "", 3, [])])
        self.assertEqual(code, 0)
        code, result = self.go(model, then=2, only="XXX-XXX,XKK-XXX")
        self.assertEqual([(i["moment"], i["after"], i["directions_checked"]) for i in result["instants"]], [(1, "", 3), (1, "XXX", 3), (1, "XKK", 3)])
        self.assertEqual(code, 0)

    def test_one_moment_that_was_no_instant_is_named(self):
        for which, name in (0, "moment 1 is"), (1, "moment 1 after XKK is"), (2, "moment 1 after KXK is"):
            with self.subTest(name):
                model, cuts = Model(unflushed=0), []

                def careless(points):
                    if points not in cuts:
                        cuts.append(points)
                    return cuts.index(points) == which
                model.careless = careless
                code, result = self.go(model, then=2, only="XKK-KKK,KXK-KKK")
                table = report.table(result)
                self.assertEqual((code, len(cuts), table.count("NOT ONE INSTANT")), (2, 3, 1))
                self.assertIn(name + " NOT ONE INSTANT", table)

    def test_a_moment_at_which_nobody_had_heard_of_anybody_is_not_checked(self):
        model = Model(unflushed=0)

        def agent(machine, asked, agent=model.agent):
            return {"life": "", "from": {}} if asked["do"] == "seen" else agent(machine, asked)
        model.agent = agent
        code, result = self.go(model)
        self.assertEqual((code, {r["verdict"] for r in result["results"]}), (2, {"kept"}))
        self.assertIn("moment 1 is NOT CHECKED", report.table(result))

    def test_a_server_that_ends_between_two_cuts_is_named(self):
        model = Model(unflushed=0)
        model.ended = {"XKK-n2": 1}  # in the first power cut, and after it; in the forks that come later it goes on
        code, result = self.go(model, then=2, only="XKK-KXK,KXK-KKK")
        said = {r["future"]: report.told(r) for r in result["results"]}
        self.assertEqual((code, said["KXK-KKK"]), (1, f"kept all {result['results'][0]['acked']}"))
        self.assertIn("n2 ended by itself 1 time between the two cuts (exit status 2)", said["XKK-KXK"])

    def test_what_a_database_does_on_a_disk_that_writes_nothing_is_not_held_against_it(self):
        model = Model(unflushed=5)
        model.waited = {"XXX-n2": 9000, "KXX-n1": 9000}
        code, result = self.go(model, only="KXX,XXX")
        self.assertEqual([(r["future"], r["verdict"]) for r in result["results"]], [("KXX", "kept"), ("XXX", "failed")])
        self.assertEqual((code, result["results"][1]["it_looked"][:6]), (2, "LOST 5"))
        self.assertIn("the disk of n2 did no write for 9 s", report.table(result))
        model.waited = {"XXX-n2": 9000}  # the same before the second of two cuts
        _, result = self.go(model, then=2, only="XXX-KKK,XXX-XXX,XXK-XXX")
        self.assertEqual({r["future"]: r["verdict"] for r in result["results"]}, {"XXX-KKK": "failed", "XXX-XXX": "failed", "XXK-XXX": "lost"})

    def test_a_machine_that_does_not_stop_holds_up_nothing_else(self):
        model = Model(unflushed=0)
        model.stuck = "KXK-n2"
        with mock.patch.object(clean, "PATIENCE", 0.05):
            code, result = self.go(model)
        self.assertEqual((code, len(result["results"])), (0, 8))
        self.assertEqual(self.left(model), {result["run"]: {"machines": 1, "disks": 1, "networks": 1}})

    def test_a_step_that_takes_too_long_ends_with_what_virtax_says(self):
        model = Model(unflushed=0)
        create = model.machine.create

        async def waits(start, name, **more):
            arrived = await create(start, name=name, **more)
            if name == "KXK-n2":
                arrived.machine.phase, arrived.machine.waiting = "stopped", "its disk waits for room"
                await asyncio.Event().wait()
            return arrived
        model.machine.create = waits
        with mock.patch.object(lab, "STARTS", 0.3):
            code, result = self.go(model, only="KXK,XXX")
        self.assertEqual({r["future"]: r.get("why") for r in result["results"]},
                         {"KXK": "it took longer than 0.005 minutes; KXK-n2: its disk waits for room", "XXX": None})
        self.assertEqual((code, self.left(model)), (2, {}))

    def test_one_look_that_finds_nothing_is_not_enough(self):
        model, looks = Model(), []
        lists = model.network.list

        async def late(**wanted):
            found = await lists(**wanted)
            looks.append(found)
            if len(looks) == 1:
                await model.new_network("late", "", {"blackout.run": "r"})
            return found
        model.network.list = late
        with mock.patch("asyncio.sleep", lambda _, sleep=asyncio.sleep: sleep(0)):
            self.assertTrue(asyncio.run(sweep(model, {"r"}, print)))
        self.assertEqual((len(looks), self.left(model)), (3, {}))

    def test_what_cannot_be_listed_now_does_not_end_the_clean_up(self):
        model = Model(unflushed=0)
        lists, fails = model.disk.list, iter([True, True])

        async def sometimes(**wanted):
            if wanted.get("unused") and next(fails, False):
                raise virtax.VirtaxError("a model", "not now")
            return await lists(**wanted)
        model.disk.list = sometimes
        self.assertEqual((self.go(model, only="XXX")[0], self.left(model)), (0, {}))

    def test_a_result_that_can_no_longer_be_written_ends_nothing(self):
        model = Model(unflushed=0)

        def agent(machine, asked, agent=model.agent, out=self.at / "out.json"):
            if asked["do"] == "check" and out.is_file():  # from the first future on
                out.unlink()
                out.mkdir()
            return agent(machine, asked)
        model.agent = agent
        with self.assertRaises(IsADirectoryError):  # the test's own look at the file, after the run ended well
            self.go(model)
        self.assertEqual((model.run.result(), self.left(model)), (0, {}))

    def test_a_fork_starts_on_the_worker_that_froze_it(self):
        for full in "", "w0":
            model, found, on = Model(unflushed=0), str(self.at / "found.json"), {}
            create, model.full = model.machine.create, full

            async def noted(start, name, **more):
                arrived = await create(start, name=name, **more)
                on[name] = arrived.machine.on, more.get("on"), isinstance(start, virtax.FromPoint)
                return arrived
            model.machine.create = noted
            self.assertEqual(self.go(model, hold=True, out=found, only="KKK")[0], 0)
            where = {name.removeprefix("source-"): at for name, (at, _, _) in on.items() if name.startswith("source-")}
            self.assertEqual(sorted(where.values()), ["w0", "w0", "w1", "w1"])
            for name in where:  # when it has no room, any other worker does
                self.assertEqual(on[f"KKK-{name}"], (where[name], where[name], True) if where[name] != full else (on[f"KKK-{name}"][0], None, True))
            on.clear()
            self.assertEqual(self.go(model, again=found, only="XKK")[0], 0)
            self.assertEqual({name: asked for name, (_, asked, _) in on.items() if name.startswith("XKK")},
                             {"XKK-n1": None, **{f"XKK-{n}": where[n] if where[n] != full else None for n in ("n2", "n3", "client")}})

    def test_a_disk_that_is_still_being_written_is_asked_for_again(self):
        model = Model(unflushed=0)
        model.busy = 5
        self.assertEqual((self.go(model, only="XXX")[0], model.busy), (0, 0))
        model.busy = 10 ** 6
        with self.assertRaisesRegex(virtax.Conflict, "not let the disk go"):
            self.go(model, only="XXX")
    def test_a_cluster_with_addresses_of_its_own_is_run_in_them(self):
        model, given = Model(unflushed=0), []
        model.addresses, new = "10.192.0.0/12", model.network.create

        async def noted(range, **more):
            network = await new(range=range, **more)
            given.append(ip_network(range))
            return network
        model.network.create = noted
        with mock.patch.object(lab.random, "randrange", side_effect=itertools.count()):  # begins with those of the overlay
            self.assertEqual(self.go(model)[0], 0)
        self.assertEqual(len(set(given)), 1 + 1 + 8)  # the source, the check, the futures
        self.assertTrue(all(one.subnet_of(ip_network(model.addresses)) and not one.overlaps(ip_network("10.200.0.0/24")) for one in given))

    def test_a_file_that_is_no_result_is_told_in_a_sentence(self):
        for text in ("", "[]", "{}", '{"results": 3}', '{"case": "a", "servers": 1, "image": "b", "results": [{"future": "K", "moment": 1}]}'):
            (self.at / "other.json").write_text(text)
            with self.subTest(text), self.assertRaisesRegex(ValueError, "is not a result of blackout"):
                report.read(str(self.at / "other.json"))

    def test_a_server_that_comes_back_has_the_same_kernel_again(self):
        model, found, lazy = Model(), str(self.at / "found.json"), []
        create = model.machine.create

        async def noted(start, name, env=None, **more):
            if "BLACKOUT_NODE" in (env or {}):  # a fork has the kernel of its source, and is told nothing
                lazy.append((name.split("-")[-1], json.loads(env["BLACKOUT_NODE"])["lazy"]))
            return await create(start, name=name, env=env, **more)
        model.machine.create = noted
        _, first = self.go(model, hold=True, out=found, only="XKK", no_writeback=True)
        self.assertEqual(sorted(lazy), [("client", False), ("n1", True), ("n1", True), ("n2", True), ("n3", True)])
        _, again = self.go(model, again=found, only="KXK")
        self.assertEqual(lazy[-1], ("n2", True))
        for result in first, again:
            self.assertIn("the kernels wrote nothing to disk by themselves", report.table(result))
        self.assertNotIn("by themselves", report.table(self.go(model, only="KKK")[1]))

    def test_disks_from_before_the_freeze_lose_more(self):
        _, result = self.go(Model(), disks_back=5, only="BBB")
        self.assertGreater(result["results"][0]["lost"], 5)

    def test_what_goes_wrong_in_one_future_stays_there(self):
        model = Model(unflushed=0)
        model.broken = "KXK-n2"
        code, result = self.go(model)
        self.assertEqual({r["future"] for r in result["results"] if r["verdict"] != "kept"}, {"KXK"})
        self.assertEqual((code, len(result["results"]), self.left(model)), (2, 8, {}))

    def test_a_run_that_is_stopped_leaves_nothing(self):
        model = Model()

        def agent(machine, asked, agent=model.agent):
            if asked["do"] == "check":
                model.run.cancel()
            return agent(machine, asked)
        model.agent = agent
        with self.assertRaises(asyncio.CancelledError):
            self.go(model)
        self.assertEqual(self.left(model), {})

    def test_a_run_that_is_stopped_can_still_be_gone_back_to(self):
        model, found = Model(), str(self.at / "found.json")
        agent = model.agent

        def stops(machine, asked):
            if asked["do"] == "seen":  # when it checks the first moment
                model.run.cancel()
            return agent(machine, asked)
        model.agent = stops
        with self.assertRaises(asyncio.CancelledError):
            self.go(model, moments=2, hold=True, out=found)
        self.assertEqual([set(what) for what in self.left(model).values()], [{"points"}])
        self.assertIn("the run ended early: 0 of 16 futures", report.table(report.read(found)))
        model.agent = agent
        self.assertEqual(self.go(model, again=found, only="XXX@2")[0], 1)

    def test_what_comes_late_is_removed_too(self):
        """A request that was on its way when the run was stopped can still make something after everything was removed."""
        model = Model()
        remove, late = model.network.remove, []

        async def and_one_more(thing):
            await remove(thing)
            if thing.name.endswith("KKK") and not late:
                late.append(await model.new_network("late", "", thing.labels))
        model.network.remove = and_one_more
        self.go(model, only="KKK")
        self.assertEqual((len(late), self.left(model)), (1, {}))


if __name__ == "__main__":
    unittest.main()
