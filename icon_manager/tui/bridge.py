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

from collections.abc import Callable
from dataclasses import dataclass

from icon_manager.interfaces.progress import CancelToken, ProgressSink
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


class TuiProgress(ProgressSink):
    """Reports progress to a callback on the app's own thread.

    Takes ``to_app``, which is normally ``app.call_from_thread`` bound to the
    widget update: the sink itself is called from the worker thread and must
    not touch a widget directly.
    """

    def __init__(self, to_app: Callable[[ProgressState], None]) -> None:
        self.to_app = to_app
        self.operation = ""
        self.total: int | None = None
        self.done = 0

    def start(self, operation: str, total: int | None = None) -> None:
        self.operation, self.total, self.done = operation, total, 0
        self._publish("")

    def advance(self, done: int = 1, detail: str = "") -> None:
        self.done += done
        self._publish(detail)

    def finish(self) -> None:
        self._publish("")

    def _publish(self, detail: str) -> None:
        self.to_app(ProgressState(self.operation, self.done, self.total, detail))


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
