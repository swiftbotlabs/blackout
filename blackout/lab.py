"""The virtax side: machines, points and forks, through the official Python SDK."""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from dataclasses import dataclass, field
from ipaddress import IPv4Network
from pathlib import Path
from typing import Any, Awaitable, Iterable, Mapping, Sequence, TypeVar

import virtax

from .case import CLIENT, SUBNET, Case
from .clean import IMAGE, RUN, end, gone, owner, sweep
from .files import compare
from .report import telling

AGENT = "/blackout/agent"
HELPER_IMAGE = "docker.io/library/busybox:1.37"
BLOCK = 28  # leading bits of a cluster's addresses: 16 of them, and a case has at most 8 machines
LONGEST = 10 * 60  # seconds that a step of a run gets
STARTS = 3 * 60  # seconds in which a machine has to be up; it takes two or three, and others wait for their turn
SAID = 16 << 20  # bytes that a command may say; what runs in a machine does not decide how much memory is needed here
NAMES = 200  # of files, in one request: Linux takes 128 KiB in an argument
WORDS = 8000  # letters that are kept of what a server says, or a database when it refuses


T = TypeVar("T")


class LabError(Exception):
    pass


def number(said: Any) -> int:
    """A number that a machine says. One that is too large for any clock or counter ends in an error here, not in a table."""
    return round(float(said))


def shortened(said: dict[str, Any]) -> dict[str, Any]:
    """An answer about the client's records, without the megabytes that a database can refuse with."""
    return {k: v[:WORDS] if isinstance(v, str) else v for k, v in said.items()}


@dataclass
class Running:
    """A set of machines on one network that together are one cluster and its client."""
    network: virtax.Network
    machines: dict[str, virtax.Placed]
    woke: dict[str, int] = field(default_factory=dict)  # of forks: processor time that servers had alone, and how long they were held still, in milliseconds


@dataclass
class Moment:
    """One instant of a running cluster, kept."""
    points: dict[str, virtax.Point]
    disks: dict[str, str]  # what each server finds when it comes back after a power cut
    times: dict[str, float] = field(default_factory=dict)  # how long the freeze took
    stalled: list[str] = field(default_factory=list)  # servers that were held still
    ended: dict[str, int] = field(default_factory=dict)  # how often each server had ended by itself before
    orphans: list[dict[str, Any]] = field(default_factory=list)  # where something had been received that was not sent
    checked: int = 0  # in how many directions between two machines that was looked for
    since: Between | None = None  # when this is the second cut
    on: dict[str, str] = field(default_factory=dict)  # the worker that froze each machine, and holds its memory


@dataclass
class Between:
    """How the cluster did between two cuts, which nobody can ask any more after the second."""
    ended: dict[str, dict[str, Any]]  # the servers that ended by themselves
    waited: dict[str, int]  # the longest time that the disk of each did no write although some waited, in milliseconds
    woke: dict[str, int]  # see Running


class Lab:
    def __init__(self, client: virtax.AsyncClient, case: Case, agent: Path, run: str, say) -> None:
        self.v, self.case, self.agent, self.run, self.say = client, case, agent.read_bytes(), run, say
        self.labels = {RUN: run}
        self.addresses = IPv4Network("10.64.0.0/10")  # where virtax has its machines, unless this cluster says otherwise
        self.blocks: set[IPv4Network] = set()
        self.calm = asyncio.Lock()  # held while machines start or go: forks that wake up in a crowd find each other late
        self.user = ""  # who the servers' image wants its program to run as
        self.fixed: dict[str, bytes] = {}  # files that servers find on their disks only after a power cut

    async def in_time(self, work: Awaitable[T], seconds: float) -> T:
        """Does a step of the run. For want of room, say, virtax fails nothing but waits; it knows what for, though."""
        try:
            async with asyncio.timeout(seconds):
                return await work
        except TimeoutError:
            waits = sorted({f"{m.name}: {m.waiting}" for m in await self.v.machine.list(labels=self.labels) if m.waiting})
            raise LabError(f"it took longer than {seconds / 60:g} minutes" + "".join(f"; {w}" for w in waits)) from None

    # Inside a machine

    async def exec(self, machine, command: list[str]) -> str:
        """Runs a command that reads no input. It is not told that none will come: in virtax 0.1.19 that fails when the
        command has already ended, and then what it said is lost: https://github.com/boxd-sh/virtax/issues/1998"""
        out, err = bytearray(), bytearray()
        code: int | str | None = None
        async with await self.v.inside.exec(machine, command) as running:
            async for said in running:
                match said:
                    case virtax.Output(bytes=data): out += data
                    case virtax.Errors(bytes=data): err += data
                    case virtax.Exited(code=c): code = c
                    case virtax.Signalled(signal=s): code = s
                if len(out) + len(err) > SAID:
                    raise LabError(f"{command[0]} says more than {SAID >> 20} MiB")
        if code != 0:
            raise LabError(f"{command[0]} ended with {code}: {err.decode(errors='replace').strip()[-400:]}")
        return out.decode()

    async def ask(self, machine, to: str, do: str, arg: Any = None) -> Any:
        """One request to the agent in a machine: to `node` about the machine, or to `load` about the client's records.
        A machine that has only just started refuses commands for a moment."""
        line = json.dumps({"to": to, "do": do} | ({} if arg is None else {"arg": arg}))
        for attempt in range(40):
            try:
                said = await self.in_time(self.exec(machine, [AGENT, "ctl", line]), LONGEST)
                return json.loads(said, object_hook=shortened if to == "load" else None)
            except (virtax.Unavailable, virtax.Conflict):
                if attempt == 39:
                    raise
                await asyncio.sleep(0.25)

    # Disks

    async def prepared(self, image: str, add: dict[str, bytes] | None = None) -> virtax.Disk:
        """The image as a disk, with the agent and the case's own files added. A helper machine adds them, so the image
        needs no shell of its own."""
        files = {AGENT: self.agent} | (add or {})
        made_of = hashlib.sha256(b"2 " + image.encode())  # the number goes up when what follows changes
        for path, held in sorted(files.items()):
            made_of.update(path.encode() + b"\0" + hashlib.sha256(held).digest())
        mark = made_of.hexdigest()[:16]
        if have := await self.v.disk.list(labels={IMAGE: mark}):
            return await self.v.disk.ready(have[0])
        self.say(f"preparing {image}")
        # The helper's image first and this one after it. In virtax 0.1.19 two disks made at the same moment from images
        # the cluster has not seen can both be ready and one of them never start a machine:
        # https://github.com/boxd-sh/virtax/issues/1944
        start = await self.v.image.oci(HELPER_IMAGE, labels=self.labels)
        disk = await self.v.disk.from_image(image, name="blackout image", labels=self.labels, wait=True)
        await self.put(files, disk, start)
        return await self.v.disk.update(disk, labels={IMAGE: mark})

    async def put(self, files: dict[str, bytes], disk: virtax.Disk, start=None) -> None:
        """Writes files into a disk that no machine uses."""
        helper = await self.machine(
            start or await self.v.image.oci(HELPER_IMAGE, labels=self.labels), "blackout-helper",
            [virtax.BlockDevice(name="target", disk=disk.id, mount_at="/target")], args=["sleep", "86400"], memory=128 * virtax.MiB)
        # The folder an image starts in may be named and never made, as in etcd's own image. Docker makes it then; in
        # virtax 0.1.19 the machine ends at once and does not say why: https://github.com/boxd-sh/virtax/issues/1982
        await self.exec(helper, ["mkdir", "-p", "/target" + (disk.says and disk.says.workdir or "/")])
        for path, held in files.items():
            await self.exec(helper, ["mkdir", "-p", str(Path("/target" + path).parent)])
            await self.v.fs.write(helper, "/target" + path, held, mode=0o755)
        await self.exec(helper, ["sync"])
        await self.v.machine.stop(helper, wait=True)
        await self.v.machine.remove(helper, disks="boot")

    async def machine(self, start, name: str, devices, on: str | None = None, **more) -> virtax.Placed:
        """A machine that runs, on this worker if it can, or else where virtax finds room."""
        def create(on: str | None):
            return self.in_time(self.v.machine.create(start, name=name, devices=devices, labels=self.labels, on=on, wait=True, **more), STARTS)
        try:
            arrival = await create(on)
        except virtax.VirtaxError:
            if on is None:
                raise
            arrival = await create(None)
        if isinstance(arrival, virtax.Arrived):
            return arrival.machine
        raise LabError(f"{name} did not start: {arrival}")

    async def copy(self, disk) -> virtax.Disk:
        """A copy of a disk. The worker of a machine that has just stopped may still be writing the last of its disk to
        the pool, and virtax says to ask again then."""
        for left in reversed(range(120)):
            try:
                return await self.v.disk.copy(disk, labels=self.labels, wait=True)
            except virtax.Conflict as error:
                if not left or not isinstance(error.failure, virtax.DiskNotLetGo):
                    raise
                await asyncio.sleep(0.5)
        raise AssertionError

    # Clusters

    def settings(self, node: str, last: bool = False) -> dict[str, Any]:
        """What a machine is made with. A server that lost power is made with the same again. If it is the `last` time,
        nobody will freeze the machine."""
        case = self.case
        if node == CLIENT:
            cfg = {"driver": case.driver, "names": case.nodes, "servers": [case.fill(case.urls, n) for n in case.nodes],
                   "writers": case.writers, "every_ms": case.every_ms, "calls": case.calls}
            files, command, memory = {"/blackout/load.json": json.dumps(cfg)}, [AGENT, "load", "/blackout/load.json"], 128
        else:
            files = {p: case.fill(t, node) for p, t in case.files.items()}
            command, memory = [case.fill(c, node) for c in case.command], case.memory_mb
        env = {"BLACKOUT_NODE": json.dumps({"inner": case.inner(node), "block": BLOCK, "files": files, "user": "" if node == CLIENT else self.user,
                                            "lazy": case.lazy and node != CLIENT, "last": last})}
        # By its number: an image without /etc/passwd, such as immudb's, has nobody called root, and its machine would end at once.
        return {"command": [AGENT], "args": ["run", *command], "user": "0", "env": env, "memory": memory * virtax.MiB}

    async def boot(self, on: Mapping[str, str] | None = None) -> Running:
        """The cluster and its client, on machines that all start now; `on` names the worker of each that shall have one."""
        client = await self.prepared(HELPER_IMAGE)
        servers = await self.prepared(self.case.image, {inside: file.read_bytes() for inside, file in self.case.add.items()})
        self.user = servers.says and servers.says.user or ""
        network = await self.network("source")

        async def one(node: str) -> tuple[str, virtax.Placed]:
            disk = await self.copy(client if node == CLIENT else servers)
            return node, await self.machine(virtax.FromOci(disk=disk), f"source-{node}", [self.net(network)],
                                            on=(on or {}).get(node), **self.settings(node))
        machines = dict(await asyncio.gather(*(one(n) for n in [*self.case.nodes, CLIENT])))
        source = Running(network, machines)
        if self.case.secret:
            await self.ask(machines[CLIENT], "load", "secret", await self.secret(source))
        return source

    async def secret(self, source: Running) -> str:
        """Some clusters make the key their clients need themselves, and only once they run. The case says how to ask."""
        for left in reversed(range(60)):
            try:
                return (await self.exec(source.machines[self.case.nodes[0]], list(self.case.secret))).strip().splitlines()[-1]
            except (LabError, IndexError, virtax.Unavailable, virtax.Conflict) as error:
                await self.stay_up(source)
                if not left:
                    raise LabError(f"no secret for the client: {error}") from None
                await asyncio.sleep(1)
        raise AssertionError

    @staticmethod
    def net(network: virtax.Network) -> virtax.NetDevice:
        """A machine reaches its own cluster and nothing else, so what a future does cannot leave it."""
        return virtax.NetDevice(name="eth0", network=network.id, egress=False)

    @staticmethod
    def address(machine: virtax.Placed) -> str:
        return str(next(d.address for d in machine.shape.devices if isinstance(d, virtax.NetDevice)))

    async def cut_off(self, cluster: Running, servers: list[str]) -> None:
        """These servers and all the others no longer hear each other, until it is called again with others or with none."""
        async def tell(node: str) -> None:
            silent = [n for n in cluster.machines if (n in servers) != (node in servers)]
            await self.ask(cluster.machines[node], "node", "block", [self.case.inner(n) for n in silent])
        await asyncio.gather(*(tell(n) for n in cluster.machines))

    async def stall(self, cluster: Running, servers: list[str], still: bool) -> None:
        await asyncio.gather(*(self.ask(cluster.machines[n], "node", "stall", still) for n in servers))

    async def servers(self, cluster: Running) -> dict[str, dict[str, Any]]:
        """What the keeper of each server knows: how often it ended by itself, how, and what it last wrote."""
        async def one(node: str) -> tuple[str, dict[str, Any]]:
            state = await self.ask(cluster.machines[node], "node", "server")
            return node, {what: number(state[what]) for what in ("ended", "disk_waited_ms")} \
                | {what: str(state[what])[:WORDS] for what in ("how", "last_words", "says") if what in state}
        return dict(await asyncio.gather(*(one(n) for n in self.case.nodes)))

    async def stay_up(self, cluster: Running) -> None:
        """Stops the run when a server cannot start: more time would not help, and its own words say why."""
        for name, server in (await self.servers(cluster)).items():
            if server["ended"] > 2:
                raise LabError(f"{name} does not stay up ({server['how']}): {telling(server.get('last_words', ''))}")

    async def network(self, what: str) -> virtax.Network:
        """A network with a block of addresses of its own, never one another cluster of the run had. A fork wakes up with
        the source's map of who is where. Virtax gives freed addresses out again, so without this a sibling can be at an
        address the map says is another's, and forks talk to the wrong machine before anyone told them where they are."""
        refused: Exception | None = None
        for _ in range(20):
            size, half = 2 ** (32 - BLOCK), self.addresses.num_addresses // 2  # the upper half: virtax gives out low ones
            first = int(self.addresses.network_address) + half + size * random.randrange(max(1, half // size))
            block = IPv4Network((first, BLOCK), strict=False)
            if block in self.blocks or block.overlaps(IPv4Network(f"{SUBNET}.0/24")):
                continue
            self.blocks.add(block)
            try:
                return await self.v.network.create(name=f"{self.run} {what}", range=str(block), labels=self.labels)
            except (virtax.Conflict, virtax.Invalid) as error:
                if isinstance(error.failure, virtax.NotInAddresses):
                    self.addresses = IPv4Network(error.failure.addresses)
                refused = error
        raise LabError(f"no free block of addresses: {refused}")

    # The cut

    async def freeze(self, source: Running, gap_ms: int | None = None, stay: bool = False) -> Moment:
        """Pause every machine, capture every machine, and let go when every snapshot is stored. Virtax stops a paused
        machine's processors wherever they are, in the middle of a flush too, as a power cut does. It sends nothing then,
        so nobody can have received what its frozen past has not sent. An accepted capture is not a taken one: a machine
        that was let go earlier could still be captured, at a later moment than the others. With a gap the machines are
        captured one after another, that long apart, while the rest run on: wrong on purpose, so that the check has
        something to find. If the cluster is to `stay` as it is, it stands still until go_on."""
        ended = {n: s["ended"] for n, s in (await self.servers(source)).items()}
        names, machines = list(source.machines), list(source.machines.values())
        clock, times = time.monotonic, {}
        t0 = clock()
        if gap_ms is None:
            for arrival in await asyncio.gather(*(self.v.machine.pause(m, wait=True) for m in machines)):
                if not isinstance(arrival, virtax.Arrived):
                    raise LabError(f"a machine was not paused: {arrival}")
            times["all_paused_after_ms"] = 1000 * (clock() - t0)
            points = await asyncio.gather(*(self.v.machine.capture(m, name=f"{self.run} {n}", labels=self.labels)
                                            for n, m in zip(names, machines)))
        else:
            points = []
            for n, m in zip(names, machines):
                points.append(await self.v.machine.capture(m, name=f"{self.run} {n}", labels=self.labels))
                await asyncio.sleep(gap_ms / 1000)
        points = await asyncio.gather(*(self.v.point.ready(p) for p in points))
        for p in points:
            if p.failed:
                raise LabError(f"a point could not be kept: {p.failed}")
        times["all_stored_after_ms"] = 1000 * (clock() - t0)
        if gap_ms is None and not stay:
            await self.go_on(source)
            times["stood_still_ms"] = 1000 * (clock() - t0)
        return Moment(dict(zip(names, points)), {n: self.disk(p.disks) for n, p in zip(names, points) if n != CLIENT}, times, ended=ended,
                      on={n: m.on for n, m in source.machines.items() if m.on})

    async def go_on(self, source: Running) -> None:
        await asyncio.gather(*(self.v.machine.resume(m, wait=True) for m in source.machines.values()))

    async def copy_disks(self, source: Running) -> dict[str, str]:
        """The servers' disks as they are now. A flush on virtax returns once the worker has the write, and the worker
        pushes to the pool in order; one that loses power loses what it had not pushed. A disk is then as it was at an
        earlier moment: https://docs.virtax.dev/internals/storage"""
        async def one(node: str) -> tuple[str, str]:
            return node, (await self.copy(self.disk(source.machines[node].shape.devices))).id
        return dict(await asyncio.gather(*(one(n) for n in self.case.nodes)))

    def held(self, moment: Moment) -> dict[str, Any]:
        """Where a later run finds this moment."""
        return {"points": {n: p.id for n, p in moment.points.items()}, "disks": moment.disks, "stalled": moment.stalled,
                "ended": moment.ended, "user": self.user, "on": moment.on}

    async def back_to(self, held: dict[str, Any], fixed: dict[str, bytes]) -> Moment:
        """A moment that an earlier run held. Fixed files go on the disks that servers find after a power cut: a server
        that kept running has the old ones in its memory, and its disk has to match that."""
        self.user, self.fixed = held["user"], fixed
        points = await asyncio.gather(*(self.v.point.get(p) for p in held["points"].values()))
        own = {self.disk(p.disks) for p in points}  # these carry no label of their own
        copies = await asyncio.gather(*(self.v.disk.get(d) for d in held["disks"].values() if d not in own))
        if not all(map(owner, [*points, *copies])):
            raise LabError("these are not points and disks that blackout made")
        return Moment(dict(zip(held["points"], points)), await self.mended(held["disks"]), stalled=held["stalled"], ended=held["ended"],
                      on=held.get("on", {}))

    async def mended(self, disks: dict[str, str]) -> dict[str, str]:
        """These disks of servers, or copies of them with the fixed files."""
        async def one(node: str) -> tuple[str, str]:
            disk = await self.copy(disks[node])
            await self.put(self.fixed, disk)
            return node, disk.id
        return dict(await asyncio.gather(*(one(n) for n in disks))) if self.fixed else disks

    async def cut_again(self, moment: Moment, word: str, after: float, gap_ms: int | None = None) -> Moment:
        """The power comes back and goes again: one future of a moment is run, with its client writing on, and is
        frozen this many seconds after the servers that lost power started."""
        network = await self.network(word)
        try:
            cluster = await self.fork(moment, word, network, last=False)
            kept = Running(network, dict(cluster.machines))
            await self.boot_again(moment, word, cluster, last=False)
            await self.ask(cluster.machines[CLIENT], "load", "go on")
            await asyncio.sleep(after)
            states = await self.servers(cluster)
            second = await self.freeze(cluster, gap_ms)
            second.since = Between(self.ended(states, moment, kept), self.waited(states), cluster.woke)
        finally:
            await self.drop(network)
        await self.check(second)
        second.disks = await self.mended(second.disks)
        return second

    async def forget(self, moment: Moment) -> None:
        """Gives back the room that a moment takes in the pool."""
        own = {self.disk(p.disks) for p in moment.points.values()}  # these go with the points; others are copies
        await asyncio.gather(*(gone(f"{n}'s point", self.v.point.remove(p), self.say) for n, p in moment.points.items()))
        await self.let_go([d for d in moment.disks.values() if d not in own])

    async def let_go(self, disks: Iterable[str]) -> None:
        await asyncio.gather(*(gone("a server's disk", self.v.disk.remove(d), self.say) for d in disks))

    # The futures

    async def wake(self, moment: Moment, names: list[str], word: str, network: virtax.Network) -> Running:
        """These machines of a moment again, each a fork with its memory. They wake up one after another, each holds its
        programs still at once, and this ends when all have found each other. Each starts on the worker that froze it:
        another one would first bring the memory from the pool, and the others would have to wait for that long."""
        points = [moment.points[n] for n in names]
        # All disks before any machine, so that the machines wake up side by side.
        disks = await asyncio.gather(*(self.copy(self.disk(p.disks)) for p in points))
        async with self.calm:
            machines = await asyncio.gather(*(
                self.machine(virtax.FromPoint(point=p.id, disk=d), f"{word}-{n}", [self.net(network)], on=moment.on.get(n))
                for n, p, d in zip(names, points, disks)))
            await asyncio.gather(*(self.ask(m, "node", "together", {"at": self.address(m), "peers": [self.case.inner(o) for o in names if o != n]})
                                   for n, m in zip(names, machines)))
        return Running(network, dict(zip(names, machines)))

    async def fork(self, moment: Moment, word: str, network: virtax.Network, last: bool = True) -> Running:
        """The machines of one future that kept running, the client always among them. Once all are awake they go on
        together, for the last time if nobody will freeze them."""
        cluster = await self.wake(moment, [*(n for n, fate in self.fates(word) if fate == "K"), CLIENT], word, network)
        went = await asyncio.gather(*(self.ask(m, "node", "go on", None if last else True) for m in cluster.machines.values()))
        cluster.woke = {what: max((number(w[what]) for n, w in zip(cluster.machines, went) if n != CLIENT), default=0) for what in ("alone_ms", "held_ms")}
        return cluster

    async def boot_again(self, moment: Moment, word: str, cluster: Running, last: bool = True) -> None:
        """The servers of a future that lost power, back with an empty memory and with what the power cut left on their disks."""
        async def one(node: str) -> tuple[str, virtax.Placed]:
            disk = await self.copy(moment.disks[node])
            return node, await self.machine(virtax.FromOci(disk=disk), f"{word}-{node}", [self.net(cluster.network)], **self.settings(node, last))
        async with self.calm:
            cluster.machines |= await asyncio.gather(*(one(n) for n, fate in self.fates(word) if fate != "K"))

    def fates(self, word: str) -> Iterable[tuple[str, str]]:
        """What happens to each server at the last cut of a future."""
        return zip(self.case.nodes, word[-self.case.servers:])

    @staticmethod
    def disk(devices) -> virtax.DiskId:
        return next(d.disk for d in devices if d.name == "boot")

    async def check(self, moment: Moment) -> None:
        """Whether this was one instant: forks of all its machines are asked for the last packet each had received from
        each other one, and whether that one had sent it."""
        network = await self.network("check")
        try:
            forks = await self.wake(moment, [*self.case.nodes, CLIENT], "check", network)
            moment.orphans, moment.checked = await self.crossings(forks.machines)
        finally:
            await self.drop(network)

    async def unflushed(self, moment: Moment, servers: list[str]) -> dict[str, dict[str, Any]]:
        """What these servers had written at this moment and their disks did not have. A server's files are read in a fork
        of it, where the kernel still holds what was written, and on a copy of its disk."""
        network = await self.network("why")
        ours = {*self.case.files, *self.case.add, *self.fixed, "/etc/hosts", "/etc/hostname", "/etc/resolv.conf"}  # virtax writes the last three

        async def one(node: str) -> dict[str, Any]:
            memory = await self.ask(forks[node], "node", "files")
            disk = json.loads(await self.exec(reader, [AGENT, "files", f"/{node}", str(memory["since"])]))
            over = {*memory["over"], *disk["over"]}  # read on one side at most
            return {"files": compare(memory, disk, ours | over), "over": len(over)}
        disks: list[virtax.Disk] = []
        try:
            forks = (await self.wake(moment, servers, "why", network)).machines
            boot, *disks = await asyncio.gather(self.copy(await self.prepared(HELPER_IMAGE)), *(self.copy(moment.disks[n]) for n in servers))
            reader = await self.machine(
                virtax.FromOci(disk=boot), "why-reader", [self.net(network), *(virtax.BlockDevice(name=n, disk=d.id, mount_at=f"/{n}") for n, d in zip(servers, disks))],
                args=["sleep", "86400"], memory=256 * virtax.MiB)
            return dict(zip(servers, await asyncio.gather(*(one(n) for n in servers))))
        finally:
            await self.drop(network)
            await self.let_go([d.id for d in disks])  # they were attached, so they do not go with the machine

    async def flushed(self, moment: Moment, servers: list[str], steps: Sequence[list[str] | None]) -> list[dict[str, str]]:
        """The disks that these servers would have left behind if some of their files had been flushed when the power went.
        Each step flushes more of them, or all for None, and there is one answer for each."""
        if not steps:
            return []
        network, after = await self.network("flushed"), []
        try:
            forks = (await self.wake(moment, servers, "flushed", network)).machines
            await asyncio.gather(*(self.ask(m, "node", "lazy") for m in forks.values()))
            for files in steps:
                for some in [files[at:at + NAMES] for at in range(0, len(files), NAMES)] if files else [files]:
                    await asyncio.gather(*(self.ask(m, "node", "flush", some) for m in forks.values()))
                disks = await asyncio.gather(*(self.copy(self.disk(m.shape.devices)) for m in forks.values()))
                after.append(await self.mended({n: d.id for n, d in zip(forks, disks)}))
        finally:
            await self.drop(network)
        return after

    async def crossings(self, machines: dict[str, virtax.Placed]) -> tuple[list[dict[str, Any]], int]:
        seen = dict(zip(machines, await asyncio.gather(*(self.ask(m, "node", "seen", self.address(m)) for m in machines.values()))))
        name = {self.case.inner(n): n for n in machines}
        asked: dict[str, dict[str, int]] = {n: {} for n in machines}
        for receiver, memory in seen.items():
            for address, got in memory["from"].items():
                # What a server sent before it lost power, at the first of two cuts, it does not know any more.
                if address in name and got["number"] and got["life"] == seen[name[address]]["life"]:
                    asked[name[address]][self.case.inner(receiver)] = got["number"]
        answers = dict(zip(machines, await asyncio.gather(*(
            self.ask(m, "node", "sent", {"at": self.address(m), "numbers": asked[n]}) for n, m in machines.items()))))
        wrong, checked = [], 0
        for sender, answer in answers.items():
            for address, mark in answer.items():
                got = seen[name[address]]["from"][self.case.inner(sender)]
                checked += 1
                if mark != got["mark"]:
                    wrong.append({"from": sender, "to": name[address], "received": got["number"]})
        return wrong, checked

    @staticmethod
    def ended(states: dict[str, dict[str, Any]], moment: Moment, kept: Running) -> dict[str, dict[str, Any]]:
        """Of these states of servers, those of servers that ended by themselves since the cut. A fork remembers how often
        its source had ended before."""
        since = {n: s | {"ended": s["ended"] - (moment.ended[n] if n in kept.machines else 0)} for n, s in states.items()}
        return {n: s for n, s in since.items() if s["ended"]}

    @staticmethod
    def waited(states: dict[str, dict[str, Any]]) -> dict[str, int]:
        return {n: s["disk_waited_ms"] for n, s in states.items()}

    # Cleaning up

    async def drop(self, network: virtax.Network) -> None:
        """Removes a network and every machine on it, also those of a future that broke off halfway. What does not go
        now goes in the sweep at the end."""
        async with self.calm:
            try:
                machines = await self.v.machine.list(network=network.id)
            except virtax.VirtaxError as error:
                return self.say(f"what is left cannot be listed: {error}")
            await asyncio.gather(*(gone(m.name or m.id, end(self.v, m), self.say) for m in machines))
            await gone("their network", self.v.network.remove(network), self.say)

    async def sweep(self, hold: list[Moment]) -> None:
        """Removes all that this run made but the moments it holds."""
        held = {p.id for m in hold for p in m.points.values()} | {d for m in hold for d in m.disks.values()}
        if not await sweep(self.v, {self.run}, self.say, held):
            self.say(f"some of what this run made is still in the cluster; later, blackout clean {self.run} removes it")
