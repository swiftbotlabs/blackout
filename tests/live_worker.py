"""What does a cluster go through when a virtax worker really loses its power? Unlike the other tests, this one needs a
virtax cluster with two workers, and a command that takes the power of one of them away and gives it back:

    python tests/live_worker.py cases/etcd-default.toml --servers n2 --worker w1 --rest w0 \\
        --cut "timeout 5 ssh ubuntu@10.0.0.21 'echo b | sudo tee /proc/sysrq-trigger'"

It boots the cluster of a case with those servers on that worker, and the others and the client on the other one. While the
client writes, the worker's power goes. When its machines run again, the client compares what the cluster holds with what was
confirmed, as after any other cut. A recorder on the same worker shows how old a disk comes back: it flushes one number after
another and tells each to a machine on the other worker."""
import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import virtax

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from blackout import report  # noqa: E402
from blackout.board import say  # noqa: E402
from blackout.case import CLIENT, load  # noqa: E402
from blackout.clean import sweep  # noqa: E402
from blackout.lab import HELPER_IMAGE, Lab, LabError, Moment, Running  # noqa: E402
from blackout.run import until_it_writes  # noqa: E402

RUN = "live-worker"
PORT = "9000"
# Each line that arrives, with the seconds since the listener was booted.
LISTEN = f"""printf '%s\\n' '#!/bin/sh' 'while read -r l; do read -r at _ < /proc/uptime; echo "$at $l" >> /heard; done' > /hear; chmod +x /hear
exec nc -ll -p {PORT} -e /hear"""
# The first line after each boot says how far the disk goes; then one number after another, each told once it is flushed.
RECORD = f"""touch /log; n=$(tail -n 1 /log); n=${{n:-0}}
until {{ echo "boot $n"; while :; do n=$((n+1)); echo $n >> /log && sync -d /log && echo $n; done; }} | nc "$1" {PORT}; do sleep 1; done"""


async def recorder(lab: Lab, v: virtax.AsyncClient, worker: str, rest: str) -> virtax.Placed:
    """Starts it, and returns the machine that listens."""
    network = await lab.network("recorder")
    disk = await lab.prepared(HELPER_IMAGE)

    async def one(name: str, on: str, *command: str) -> virtax.Placed:
        return await lab.machine(virtax.FromOci(disk=await lab.copy(disk)), name, [lab.net(network)], on=on,
                                 command=["sh"], args=["-c", *command], memory=128 * virtax.MiB)
    listener = await one("listener", rest, LISTEN)
    await one("recorder", worker, RECORD, "sh", lab.address(listener))
    return listener


def age(heard: str) -> dict:
    """What the listener's list says of the disk that came back."""
    lines = [(float(at), words) for at, *words in (line.split() for line in heard.splitlines()) if words]
    boots = [i for i, (_, words) in enumerate(lines) if words[0] == "boot"]
    if len(boots) < 2:
        return {"boots": len(boots), "lines": len(lines)}
    told = {int(words[0]): at for at, words in lines[:boots[1]] if words[0] != "boot"}
    last, on_disk = max(told), int(lines[boots[1]][1][1])
    return {"flushed_and_told": last, "on_the_disk_after": on_disk, "lost": max(0, last - on_disk),
            "lost_seconds": round(told[last] - told.get(on_disk, told[last]), 2) if on_disk < last else 0,
            "per_second": round(len(told) / max(0.01, told[last] - min(told.values())))}


async def main(args) -> int:
    case, victims = load(args.case), args.servers.split(",")
    if not set(victims) <= set(case.nodes):
        raise SystemExit(f"{case.name} has the servers {', '.join(case.nodes)}")
    async with virtax.AsyncClient() as v:
        lab = Lab(v, case, HERE / "build" / "blackout-agent", RUN, say)
        try:
            listener = await recorder(lab, v, args.worker, args.rest)
            source = await lab.boot({n: args.worker if n in victims else args.rest for n in [*case.nodes, CLIENT]})
            where = {n: m.on for n, m in source.machines.items()}
            say(f"the cluster runs: {where}")
            if any((where[n] == args.worker) != (n in victims) for n in where):
                raise LabError("virtax had no room to put them so")
            await until_it_writes(lab, source)
            await asyncio.sleep(args.after)
            before = await lab.ask(source.machines[CLIENT], "load", "state")
            ended = {n: s["ended"] for n, s in (await lab.servers(source)).items()}
            say(f"{args.worker} loses its power, after {before['acked']} acknowledged writes")
            cut = time.monotonic()
            cutting = await asyncio.create_subprocess_shell(args.cut)
            try:
                await asyncio.wait_for(cutting.wait(), 30)  # a host that is gone does not end the connection to it
            except TimeoutError:
                cutting.kill()
            await asyncio.sleep(args.gone)
            for n in victims:  # its exec is answered again once the worker and the machine are back
                while True:
                    try:
                        await asyncio.wait_for(lab.ask(source.machines[n], "node", "server"), 30)
                        break
                    except (TimeoutError, LabError, virtax.VirtaxError):
                        if time.monotonic() - cut > args.wait:
                            raise LabError(f"{n} did not run again within {args.wait:g} s") from None
                        await asyncio.sleep(1)
                say(f"{n} runs again, {time.monotonic() - cut:.0f} s after the cut")
            await asyncio.sleep(args.settle)
            stopped = await lab.ask(source.machines[CLIENT], "load", "stop")
            verdict = await lab.ask(source.machines[CLIENT], "load", "check", {"seconds": case.answer_within, "settle": case.settle_seconds})
            servers = await lab.servers(source)
            kept = Running(source.network, {n: m for n, m in source.machines.items() if n not in victims})
            since = {n: s | {"ended": s["ended"] - (ended[n] if n in kept.machines else 0)} for n, s in servers.items()}
            result = {**verdict, "ended": {n: s for n, s in since.items() if s["ended"]}, "unknown_at_cut": stopped["unknown"],
                      "disk_waited_ms": lab.waited(servers), "servers_said": {n: s.get("says", "") for n, s in servers.items()}}
            disk = age(await lab.exec(listener, ["cat", "/heard"]))
            if "lost" not in disk:
                raise LabError(f"{args.worker} did not lose its power: the recorder there was not booted again")
            done = {"case": case.name, "image": case.image, "servers": case.servers, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "virtax": {"build": (await v.cluster.version()).build, "sdk": virtax.__version__},
                    "worker_cut": args.worker, "on_it": victims, "acked_before": before["acked"], "disk": disk, "result": result}
            Path(args.out).write_text(json.dumps(done, indent=1) + "\n")
            print(f"{', '.join(victims)} on the worker that lost its power: {report.told(result)}")
            print(f"the recorder's disk: {disk}")
            return 0
        finally:
            await sweep(v, {RUN}, say)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("case"), p.add_argument("--servers", default="n2"), p.add_argument("--worker", required=True), p.add_argument("--rest", required=True)
    p.add_argument("--cut", required=True), p.add_argument("--out", default="live-worker.json")
    p.add_argument("--after", type=float, default=30, help="seconds of writes before the cut")
    p.add_argument("--gone", type=float, default=5), p.add_argument("--wait", type=float, default=400), p.add_argument("--settle", type=float, default=5)
    sys.exit(asyncio.run(main(p.parse_args())))
