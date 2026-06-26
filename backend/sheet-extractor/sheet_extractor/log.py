"""Tiny run logger — timestamped, phase-tagged progress.

Prints to stderr as the run proceeds AND accumulates the lines so they can be saved
into the result JSON (`log` field). Phases mirror the architecture: Part 1 fidelity,
Part 2 schema, Part 3 execution.
"""

from __future__ import annotations

import datetime as _dt
import sys
import time


class RunLog:
    def __init__(self, *, echo: bool = True):
        self.echo = echo
        self.lines: list[str] = []
        self._t0 = time.monotonic()

    def log(self, phase: str, message: str) -> None:
        ts = _dt.datetime.now().strftime("%H:%M:%S")
        elapsed = time.monotonic() - self._t0
        line = f"[{ts}] (+{elapsed:5.1f}s) [{phase}] {message}"
        self.lines.append(line)
        if self.echo:
            print(line, file=sys.stderr, flush=True)
