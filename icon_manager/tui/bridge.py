"""Adapters between the application's ports and a Textual app.

Everything the interface needs was already stated as a protocol:
:class:`~icon_manager.interfaces.progress.ProgressSink`,
:class:`~icon_manager.interfaces.progress.Cancellation` and
:class:`~icon_manager.interfaces.prompt.UserPrompt`. This module implements
those three against Textual and nothing else - the app never reaches into a
controller, an action or the crawler.

The service is synchronous and blocking, so it runs in a worker thread.
Everything here therefore has to cross a thread boundary, which is what
``call_from_thread`` is for: it hands the work to the thread that owns the
widgets and waits for it.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from math import inf
from time import monotonic

from icon_manager.interfaces.progress import CancelToken, CountingProgress
from icon_manager.interfaces.prompt import PromptNotAvailableError, UserPrompt


@dataclass(frozen=True)
class ProgressState:
    """How far an operation has got, as the widgets need it."""

    operation: str
    done: int
    total: int | None
    detail: str

    @property
    def fraction(self) -> float | None:
        """0.0 to 1.0, or None when the total is not known."""
        if not self.total:
            return None
        return min(self.done / self.total, 1.0)


class TuiProgress(CountingProgress):
    """Reports progress to a callback on the app's own thread.

    Takes ``to_app``, which is normally ``app.call_from_thread`` bound to the
    widget update: the sink itself is called from the worker thread and must
    not touch a widget directly.

    ``interval`` is how many seconds lie at least between two reports. Each
    one waits for the screen, so reporting every folder made a run several
    times slower than on the command line. Start and finish are always
    reported.
    """

    def __init__(self, to_app: Callable[[ProgressState], None], interval: float = 0) -> None:
        super().__init__()
        self.to_app = to_app
        self.interval = interval
        self._reported_at = -inf

    def start(self, operation: str, total: int | None = None) -> None:
        super().start(operation, total)
        self._publish("")

    def advance(self, done: int = 1, detail: str = "") -> None:
        super().advance(done, detail)
        now = monotonic()
        if now - self._reported_at < self.interval:
            return
        self._reported_at = now
        self._publish(detail)

    def finish(self) -> None:
        super().finish()
        self._publish("")

    def _publish(self, detail: str) -> None:
        self.to_app(ProgressState(self.operation, self.done, self.total, detail))


class TuiLogHandler(logging.Handler):
    """Shows warnings from the application in the interface.

    Without a handler they would go to stderr, which is the same terminal
    the interface is drawn on. Only the message: a failed change is listed
    in the result table with its reason, so a traceback adds nothing here.
    """

    def __init__(self, to_app: Callable[[str, bool], None]) -> None:
        super().__init__(logging.WARNING)
        self.to_app = to_app

    def emit(self, record: logging.LogRecord) -> None:
        self.to_app(record.getMessage(), record.levelno >= logging.ERROR)


class TuiCancel(CancelToken):
    """The cancel button, as the application sees it.

    Nothing more than CancelToken: a button press sets the flag and the
    loops notice it. Named so the app's wiring says what it is.
    """


class TuiPrompt(UserPrompt):
    """Asks the user in a dialog instead of on stdin.

    ``ask`` is normally ``app.call_from_thread`` wrapped around pushing a
    modal and waiting for it, so a question raised while loading the
    configuration becomes a dialog rather than a hang.
    """

    def __init__(self, ask: Callable[[str, str, str | None], str | None]) -> None:
        self.ask = ask

    def _answer(self, kind: str, message: str, information: str | None) -> str:
        answer = self.ask(kind, message, information)
        if answer is None:
            # the dialog was dismissed: the configuration stays unanswered,
            # which is the same situation --check reports rather than hangs on
            raise PromptNotAvailableError("the dialog", information or message)
        return answer

    def ask_for_folder(self, message: str, information: str | None = None) -> str:
        return self._answer("folder", message, information)

    def ask_for_name(self, message: str) -> str:
        return self._answer("name", message, None)

    def confirm(self, question: str) -> bool:
        return self._answer("confirm", question, None) == "yes"
