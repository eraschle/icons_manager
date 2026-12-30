"""Reporting how far an operation has got, and asking whether to stop.

Two protocols rather than one, because the two needs do not line up. An
action knows how many entries it has and can report "412 of 3980"; the
crawler cannot, since the only way to know how many folders there are is to
walk them. Both have to be able to stop.

A user interface implements both on one object - the progress bar and the
cancel button next to it - but nothing here forces that on the crawler.

The defaults do nothing, so the command line behaves exactly as it did and
no caller has to pass anything.
"""

from threading import Lock
from typing import Protocol, runtime_checkable


@runtime_checkable
class ProgressSink(Protocol):
    """Receives how far an operation has got."""

    def start(self, operation: str, total: int | None = None) -> None:
        """An operation begins. ``total`` is None when it is not yet known."""
        ...

    def advance(self, done: int = 1, detail: str = "") -> None:
        """``done`` more items are finished; ``detail`` names the last one."""
        ...

    def finish(self) -> None:
        """The operation has ended, whether it completed or was stopped."""
        ...


@runtime_checkable
class Cancellation(Protocol):
    """Asked before each item whether the operation should stop."""

    def is_cancelled(self) -> bool:
        """Whether the caller wants the operation to stop.

        An operation that stops returns what it managed to do rather than
        raising: half of several thousand folders is a result worth having,
        and a user interface needs to show it.
        """
        ...


class NoProgress(ProgressSink):
    """Reports nothing. The default, so nothing has to pass a sink."""

    def start(self, operation: str, total: int | None = None) -> None: ...

    def advance(self, done: int = 1, detail: str = "") -> None: ...

    def finish(self) -> None: ...


class NeverCancelled(Cancellation):
    """Never stops. The default, so nothing has to pass a token."""

    def is_cancelled(self) -> bool:
        return False


class CancelToken(Cancellation):
    """A flag somebody else sets, e.g. a cancel button.

    Thread-safe by virtue of being a single boolean write that only ever
    goes from False to True.
    """

    def __init__(self) -> None:
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled


class CountingProgress(ProgressSink):
    """Counts across every operation that is running at the same time.

    Several user configurations are processed concurrently and share one
    sink. Each start() used to reset the count, so the figures jumped
    between the configurations and none of them was right.
    """

    def __init__(self) -> None:
        self.operation = ""
        self.total: int | None = None
        self.done = 0
        self._running = 0
        self._lock = Lock()

    def start(self, operation: str, total: int | None = None) -> None:
        with self._lock:
            if self._running == 0:
                self.operation, self.total, self.done = operation, total, 0
            else:
                self.total = None if self.total is None or total is None else self.total + total
            self._running += 1

    def advance(self, done: int = 1, detail: str = "") -> None:
        with self._lock:
            self.done += done

    def finish(self) -> None:
        with self._lock:
            self._running = max(self._running - 1, 0)

    def is_running(self) -> bool:
        return self._running > 0


class LoggingProgress(CountingProgress):
    """Logs a line every ``every`` items, for a long run on a terminal.

    Not a progress bar: the command line already logs what phase it is in,
    and a bar needs a terminal that may not be there. The point is a sign of
    life while several thousand folders are written.
    """

    def __init__(self, log, every: int = 250) -> None:
        super().__init__()
        self.log = log
        self.every = max(every, 1)

    def advance(self, done: int = 1, detail: str = "") -> None:
        super().advance(done, detail)
        if self.done % self.every:
            return
        of_total = f" of {self.total}" if self.total is not None else ""
        self.log.info("%s: %d%s", self.operation, self.done, of_total)

    def finish(self) -> None:
        super().finish()
        if self.is_running():
            return
        if self.total is None or self.done != self.total:
            self.log.info("%s: %d done", self.operation, self.done)
