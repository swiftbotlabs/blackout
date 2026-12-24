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
from pathlib import Path
from types import SimpleNamespace as Thing
from unittest import mock

HERE = Path(__file__).parent

if importlib.util.find_spec("virtax"):
    import virtax

    from blackout.case import load
    from blackout.clean import left, sweep
    from blackout.run import run


class Model:
    """The calls of the SDK that blackout makes. A disk holds the writes that were flushed, a machine those in memory."""

    def __init__(self, unflushed: int = 5) -> None:
        self.ids, self.unflushed, self.calls, self.broken = itertools.count(1), unflushed, [], None
        self.machines, self.points, self.disks, self.networks = {}, {}, {}, {}
        self.cluster = Thing(version=self.answer(Thing(build="a model")))
        self.image = Thing(oci=self.oci)
        self.fs = Thing(write=self.answer(None))
        self.inside = Thing(exec=self.exec)
        self.network = Thing(create=self.new_network, list=self.lists(self.networks), remove=self.removes(self.networks))
        self.disk = Thing(from_image=self.new_disk, copy=self.copy, update=self.update, ready=self.same, remove=self.removes(self.disks),
                          list=self.lists(self.disks))
        self.point = Thing(ready=self.same, get=self.get, list=self.lists(self.points), remove=self.removes(self.points))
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
            if disks:
                self.disks.pop(thing.shape.devices[0].disk, None)
            del there[thing.id]
        return remove

    async def get(self, id):
        if id not in self.points:
            raise virtax.VirtaxError("a model", "no such point")
        return self.points[id]

    async def new_network(self, name, range, labels):
        return self.put(self.networks, name=name, range=range, labels=labels)

    async def new_disk(self, image="", labels=None, name=None, wait=True, held=()):
        return self.put(self.disks, labels=labels, held=set(held), says=Thing(workdir="/", user=""))

    async def oci(self, image, labels):
        return virtax.FromOci(disk=await self.new_disk(labels=labels))

    async def copy(self, disk, labels, wait):
        await asyncio.sleep(0)
        return await self.new_disk(labels=labels, held=self.disks[getattr(disk, "id", disk)].held)

    async def update(self, disk, labels):
        disk.labels = labels
        return disk

    async def create(self, start, name, devices, labels, wait, **more):
        if self.broken and self.broken in name:
            raise virtax.VirtaxError("a model", "no room")
        disk = self.disks[getattr(start.disk, "id", start.disk)]
        frozen = self.points[start.point] if isinstance(start, virtax.FromPoint) else None
        held = set(frozen.memory if frozen else disk.held)
        net = next((d for d in devices if isinstance(d, virtax.NetDevice)), None)
        shape = Thing(devices=[Thing(name="boot", disk=disk.id), virtax.NetDevice(name="eth0", network="", address=f"10.99.0.{len(self.machines)}")])
        return virtax.Arrived(machine=self.put(self.machines, name=name, labels=labels, phase="running", shape=shape, memory=held,
                                               network=net and net.network, ledger=frozen.ledger if frozen else 0))

    async def pause(self, machine, wait):
        self.calls.append(("pause", machine.name))
        await asyncio.sleep(0)
        machine.phase = "paused"
        return virtax.Arrived(machine=machine)

    async def capture(self, machine, name, labels):
        self.calls.append(("capture", machine.name))
        disk = await self.new_disk(labels={}, held=self.disks[machine.shape.devices[0].disk].held)
        return self.put(self.points, labels=labels, memory=set(machine.memory), ledger=machine.ledger, failed=None, disks=[Thing(name="boot", disk=disk.id)])

    async def resume(self, machine):
        self.calls.append(("resume", machine.name))
        machine.phase = "running"

    async def stop(self, machine, wait, force=False):
        machine.phase = "stopped"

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
                return {"ended": 0, "how": ""}
            case "seen":
                return {"10.200.0.100": {"number": 7, "mark": "m"}} if machine in servers else {}
            case "sent":
                return {at: {"mark": "m", "last": n} for at, n in asked["arg"]["numbers"].items()}
        return {}


@unittest.skipUnless(importlib.util.find_spec("virtax"), "needs the virtax SDK")
class Runs(unittest.TestCase):
    def go(self, model, **args):
        """One run of the NATS case, in no time. Returns its exit code and its result."""
        args = {"only": None, "parallel": 2, "moments": 1, "between": 1, "times": 1, "add": [], "disks_back": None, "careless": None, "then": None,
                "hold": False, "again": None, "keep": False, "out": str(self.at / "out.json"), "agent": __file__} | args
        sleep = asyncio.sleep
        with (mock.patch("virtax.AsyncClient", lambda: model), mock.patch("asyncio.sleep", lambda _: sleep(0)),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            async def whole():
                model.run = asyncio.ensure_future(run(load(HERE.parent / "cases" / "nats-default.toml"), argparse.Namespace(**args)))
                return await model.run
            code = asyncio.run(whole())
        return code, json.loads(Path(args["out"]).read_text())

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

    def test_nobody_is_captured_before_all_are_paused_nor_let_go_before_all_are_captured(self):
        model = Model()
        self.go(model, only="KKK")
        self.assertEqual([what for what, _ in model.calls], ["pause"] * 4 + ["capture"] * 4 + ["resume"] * 4)

    def test_a_moment_that_is_held_can_be_gone_back_to(self):
        model, found = Model(), str(self.at / "found.json")
        _, first = self.go(model, moments=2, hold=True, out=found, only="KKK,XXX")
        self.assertEqual(self.left(model), {first["run"]: {"points": 8}})
        boots = len(model.calls)
        code, again = self.go(model, again=found, only="XXX@2,KKK@1", times=2)
        self.assertEqual([(r["future"], r["moment"], r["lost"]) for r in again["results"]], [("KKK", 1, 0)] * 2 + [("XXX", 2, 5)] * 2)
        self.assertEqual((code, len(model.calls)), (1, boots))  # nothing was frozen again
        self.assertEqual(self.go(model, only="XXX")[0], 2)  # nobody is left who can be asked whether that was one instant
        self.assertEqual(self.go(model, again=found, only="XXX")[0], 1)  # and here it was asked before
        self.assertEqual(self.left(model), {first["run"]: {"points": 8}})
        asyncio.run(sweep(model, {first["run"]}, print))
        self.assertEqual(self.left(model), {})
        with self.assertRaisesRegex(virtax.VirtaxError, "no such point"):
            self.go(model, again=found)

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
        with self.assertRaisesRegex(ValueError, "neither"):
            self.go(model, then=2, disks_back=5.0)

    def test_a_future_that_cannot_be_frozen_again_spoils_no_other(self):
        model = Model(unflushed=0)
        model.broken = "KXK-n2"
        code, result = self.go(model, then=0, only="XKK-KKK,KXK-KKK,KXK-XXX")
        self.assertEqual({r["future"]: r["verdict"] for r in result["results"]}, {"XKK-KKK": "kept", "KXK-KKK": "failed", "KXK-XXX": "failed"})
        self.assertEqual((code, self.left(model)), (2, {}))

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
