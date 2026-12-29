"""The questions the application may have to ask, as an interface.

Loading the configuration can run into three things it cannot decide on its
own: where the user configs live, whether to look somewhere else, and what
to call a new one. Those used to be ``input()`` calls inside
``AppConfigFactory``, which made reading a configuration file something only
a terminal could do - a dialog-based interface would simply hang on them,
and the tests had to catch ``EOFError`` from a closed stdin.

The application states the question; somebody else answers it. Three
methods, because the application asks three questions: a fourth would be a
fourth method, and this file stays the complete list of the interactions
the tool has.
"""

from typing import Protocol, runtime_checkable

from icon_manager.helpers.user_inputs import ask_user, ask_user_for_path, ask_user_yes_no_question


@runtime_checkable
class UserPrompt(Protocol):
    """Answers the questions loading a configuration can run into."""

    def ask_for_folder(self, message: str, information: str | None = None) -> str:
        """A folder path.

        ``information`` explains why the question comes up, e.g. that the
        path stored in the application configuration no longer exists.
        """
        ...

    def ask_for_name(self, message: str) -> str:
        """A file name, without an extension."""
        ...

    def confirm(self, question: str) -> bool:
        """A yes or no."""
        ...


class ConsolePrompt(UserPrompt):
    """Asks on the terminal, which is what the command line has.

    The behaviour the tool had before the port existed, unchanged.
    """

    def ask_for_folder(self, message: str, information: str | None = None) -> str:
        return ask_user_for_path(message, information)

    def ask_for_name(self, message: str) -> str:
        return ask_user(message)

    def confirm(self, question: str) -> bool:
        return ask_user_yes_no_question(question)


class NoPrompt(UserPrompt):
    """Refuses to ask, for everything that has no one to ask.

    ``--check``, a scheduled run, CI. Raising beats asking into a closed
    stdin, which is what produced the ``EOFError`` the tests used to catch.
    """

    def __init__(self, what_for: str = "this run") -> None:
        self.what_for = what_for

    def _refuse(self, question: str) -> None:
        raise PromptNotAvailableError(self.what_for, question)

    def ask_for_folder(self, message: str, information: str | None = None) -> str:
        self._refuse(information or message)
        raise AssertionError("unreachable")

    def ask_for_name(self, message: str) -> str:
        self._refuse(message)
        raise AssertionError("unreachable")

    def confirm(self, question: str) -> bool:
        self._refuse(question)
        raise AssertionError("unreachable")


class ScriptedPrompt(UserPrompt):
    """Answers from a list, for tests of the interactive path.

    That path - asking for a folder, offering to look elsewhere, naming a
    new config - had no test at all, because driving ``input()`` from a test
    means patching the built-in. An unexpected question raises rather than
    returning something made up, so a test says what it expects to be asked.
    """

    def __init__(self, *answers: str | bool) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    def _next(self, question: str, expected: type) -> str | bool:
        self.asked.append(question)
        if not self.answers:
            raise AssertionError(f"asked a question with no answer left: {question!r}")
        answer = self.answers.pop(0)
        if not isinstance(answer, expected):
            raise AssertionError(f"next answer is {answer!r}, but was asked for {expected.__name__}: {question!r}")
        return answer

    def ask_for_folder(self, message: str, information: str | None = None) -> str:
        answer = self._next(information or message, str)
        assert isinstance(answer, str)
        return answer

    def ask_for_name(self, message: str) -> str:
        answer = self._next(message, str)
        assert isinstance(answer, str)
        return answer

    def confirm(self, question: str) -> bool:
        answer = self._next(question, bool)
        assert isinstance(answer, bool)
        return answer


class PromptNotAvailableError(RuntimeError):
    """The configuration is incomplete and there is nobody to ask.

    Carries the question that would have been asked, so the user is told
    what is missing rather than that something went wrong.
    """

    def __init__(self, what_for: str, question: str) -> None:
        super().__init__(f"{what_for} cannot ask for input: {question}")
        self.what_for = what_for
        self.question = question
