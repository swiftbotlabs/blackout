"""What each future is doing right now: redrawn in place on a terminal, plain lines anywhere else."""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time

from . import report

COLOURS = {"lost": "31;1", "broken": "33;1", "unknown": "35", "kept": "32"}


def say(text: str) -> None:
    try:
        if Board.drawing:
            Board.drawing.wipe()
        print(f"[{time.strftime('%H:%M:%S')}] {report.plain(text)}", file=sys.stderr, flush=True)
    except OSError:  # nobody listens any more; the run and its cleaning up matter more
        pass


class Board:
    """`tries` has the word and the moment of each future that will be run, or of several alike in one row."""
    drawing: Board | None = None  # the one that is on the terminal now

    def __init__(self, tries: list[tuple[str, int]], out=None) -> None:
        self.tries = tries
        several = {moment for _, moment in tries} != {1}
        names = [f"{word}  {report.servers(word)}" + (f", moment {moment}" if several else "") for word, moment in tries]
        self.names = [f"{name:<{max(map(len, names))}}" for name in names]
        self.rows = [("", "waits for its turn")] * len(tries)
        self.began: dict[int, float] = {}
        self.out, self.drawn = out or sys.stderr, 0
        self.live = self.out.isatty() and os.environ.get("TERM") != "dumb" and len(tries) < shutil.get_terminal_size().lines
        self.colour = self.live and not os.environ.get("NO_COLOR")

    def now(self, row: int, doing: str) -> None:
        """A future is at another step."""
        self.began.setdefault(row, time.monotonic())
        self.rows[row] = ("", doing)

    def end(self, row: int, results: list[dict]) -> None:
        self.rows[row] = (report.worst(results), report.together(results))
        if not self.live:
            say(f"{self.names[row]}  {report.together(results)}")

    def line(self, row: int) -> str:
        outcome, text = self.rows[row]
        if not outcome and row in self.began:
            text += f" ({time.monotonic() - self.began[row]:.0f} s)"
        plain = f"  {self.names[row]}  {text}"[: shutil.get_terminal_size().columns - 1]
        code = COLOURS.get(outcome) or ("" if row in self.began else "2")
        return f"\x1b[{code}m{plain}\x1b[0m" if self.colour and code else plain

    def draw(self) -> None:
        up = f"\x1b[{self.drawn}A" if self.drawn else ""
        self.out.write(up + "".join(f"\x1b[2K{self.line(i)}\n" for i in range(len(self.rows))))
        self.out.flush()
        self.drawn = len(self.rows)

    def wipe(self) -> None:
        """Makes room for a line of text; the board is drawn again below it."""
        if self.drawn:
            self.out.write(f"\x1b[{self.drawn}A\x1b[J")
            self.drawn = 0

    async def __aenter__(self) -> Board:
        async def again() -> None:
            while True:
                self.draw()
                await asyncio.sleep(0.2)
        self.task = asyncio.create_task(again()) if self.live else None
        Board.drawing = self if self.live else None
        return self

    async def __aexit__(self, *_: object) -> None:
        Board.drawing = None
        if self.task:
            self.task.cancel()
            self.draw()
