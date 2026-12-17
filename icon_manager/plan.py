"""What an operation would do, and what it did.

Both sides share the :class:`Change` vocabulary, because "would write an
icon here" and "wrote an icon here" are the same statement in two tenses.

A top-level module for the same reason as :mod:`icon_manager.problems`: both
the icon library and the content controllers describe their work with it,
and neither may import the other.

The point of a plan is that it is produced by the same code that would carry
the work out. A preview assembled separately drifts from what actually
happens, and a preview that drifts is worse than none: it is the one thing a
user is entitled to trust before several thousand files are written.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum


class Change(StrEnum):
    """What would happen to one path."""

    ICON = "icon"
    """A desktop.ini would be written, giving the folder an icon."""

    COPY = "copy"
    """A file would be copied, e.g. an icon into a hidden __icon__ folder."""

    CONFIG = "config"
    """A rule configuration file would be written."""

    ARCHIVE = "archive"
    """A file would be moved into the library's __archive__ folder."""

    REMOVE = "remove"
    """A file or folder would be deleted."""

    SKIP = "skip"
    """Nothing would happen, and the reason says why."""


@dataclass(frozen=True)
class PlannedChange:
    """One thing an operation would do.

    Parameters
    ----------
    change
        Which kind of change.
    path
        What it happens to, as the user would name it.
    detail
        The icon that would be applied, where a file would go, or why
        nothing would happen.
    """

    change: Change
    path: str
    detail: str = ""

    def __str__(self) -> str:
        suffix = f"  {self.detail}" if self.detail else ""
        return f"{self.change.value:8} {self.path}{suffix}"


@dataclass(frozen=True)
class Plan:
    """Everything one operation would do, for one user configuration."""

    operation: str
    config_name: str
    changes: Sequence[PlannedChange] = field(default_factory=tuple)

    def counts(self) -> dict[Change, int]:
        counted: dict[Change, int] = {}
        for change in self.changes:
            counted[change.change] = counted.get(change.change, 0) + 1
        return counted

    def writes_anything(self) -> bool:
        return any(change.change is not Change.SKIP for change in self.changes)


class Outcome(StrEnum):
    """How one attempted change turned out."""

    DONE = "done"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class AppliedChange:
    """One thing an operation actually did, or did not.

    ``detail`` carries the failure's reason or the reason nothing happened,
    which used to go only into a log line and never reached the caller.
    """

    change: Change
    path: str
    outcome: Outcome
    detail: str = ""

    def __str__(self) -> str:
        suffix = f"  {self.detail}" if self.detail else ""
        return f"{self.outcome.value:8} {self.change.value:8} {self.path}{suffix}"


@dataclass(frozen=True)
class Result:
    """What one operation did, for one user configuration."""

    operation: str
    config_name: str
    changes: Sequence[AppliedChange] = field(default_factory=tuple)

    def counts(self) -> dict[Outcome, int]:
        counted: dict[Outcome, int] = {}
        for change in self.changes:
            counted[change.outcome] = counted.get(change.outcome, 0) + 1
        return counted

    def failures(self) -> Sequence[AppliedChange]:
        return [change for change in self.changes if change.outcome is Outcome.FAILED]

    def done(self) -> Sequence[AppliedChange]:
        return [change for change in self.changes if change.outcome is Outcome.DONE]

    def succeeded(self) -> bool:
        return not self.failures()


def result_report(results: Sequence[Result], failures_only: bool = True) -> str:
    """The results as lines, grouped by configuration and operation.

    Only the failures are listed by default: a successful run of several
    thousand folders has nothing to say about each one, and the counts carry
    what there is to know.
    """
    lines: list[str] = []
    for result in results:
        counts = result.counts()
        summary = ", ".join(f"{count} {outcome.value}" for outcome, count in sorted(counts.items()))
        lines.append(f"[{result.config_name}] {result.operation}: {summary or 'nothing to do'}")
        shown = result.failures() if failures_only else result.changes
        lines.extend(f"    {change}" for change in shown)
    return "\n".join(lines)


def plan_report(plans: Sequence[Plan]) -> str:
    """The plans as lines, grouped by configuration and operation."""
    lines: list[str] = []
    for plan in plans:
        summary = ", ".join(f"{count} {change.value}" for change, count in sorted(plan.counts().items()))
        lines.append(f"[{plan.config_name}] {plan.operation}: {summary or 'nothing to do'}")
        lines.extend(f"    {change}" for change in plan.changes)
    return "\n".join(lines)
