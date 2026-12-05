"""Retry protection: a change call sent again while the first one is still running is not run twice.

An AI app that gets no answer in time (a time-out, a dropped connection) can't tell whether its call worked, and may
send it again while MO2 is still busy with the first one. For tools that change something (writes or sends), such a
second call with the same arguments waits for the first one and gets its answer (or its error), marked as a repeat.
Nothing is done twice, and no second question opens in MO2.

Once a call has finished, nothing is remembered: the same call later runs normally. A rule with a time window was
tried first and dropped, because it also caught calls that are meant to be repeated after something changed outside
the tools (checking a patch again after editing it, running LOOT again, a second download after a Yes).

The idea comes from MO2 ApI Bridge by Vhodnoylogin (MIT); no code was taken from it.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from .invoker import StillRunning
from .mcp import ToolError

NOTE = "The same call was already running when this one arrived; this is its answer. Nothing was done again."


@dataclass
class _Running:
    done: threading.Event = field(default_factory=threading.Event)
    result: Any = None
    error: BaseException | None = None


def fingerprint(name: str, args: dict[str, Any]) -> str:
    return json.dumps([name, args], sort_keys=True, default=str, ensure_ascii=False)


class Repeats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: dict[str, _Running] = {}

    def run(self, name: str, args: dict[str, Any], fn: Callable[[], Any], wait: float) -> Any:
        """fn's answer; or, if the same call is running already, that call's answer or error (marked as a repeat)."""
        key = fingerprint(name, args)
        mine = _Running()
        with self._lock:
            first = self._running.get(key)
            if first is None:
                self._running[key] = mine
        if first is not None:
            if not first.done.wait(wait):
                raise ToolError(f"The same {name} call is still running. Nothing was done again; wait for the first "
                                "one to finish.")
            if isinstance(first.error, StillRunning):
                raise ToolError(f"The same {name} call ran past its time limit in MO2 and has now finished. It may "
                                "have made its change: check before trying again. Nothing was done again.")
            if first.error is not None:
                raise first.error
            return _marked(first.result)
        late: threading.Event | None = None
        try:
            mine.result = fn()
            return mine.result
        except StillRunning as e:  # the job goes on in MO2: the call counts as running until it has really ended
            mine.error, late = e, e.done
            raise
        except BaseException as e:
            mine.error = e
            raise
        finally:
            if late is None:
                self._forget(key, mine)
            else:
                ending = late
                threading.Thread(target=lambda: (ending.wait(), self._forget(key, mine)), daemon=True,
                                 name="moth-priest-late-call").start()

    def _forget(self, key: str, mine: _Running) -> None:
        with self._lock:
            del self._running[key]
        mine.done.set()


def _marked(result: Any) -> Any:
    if isinstance(result, dict):
        return {**result, "repeat": True, "repeat_note": NOTE}
    return {"result": result, "repeat": True, "repeat_note": NOTE}
