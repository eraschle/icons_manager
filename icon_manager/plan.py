"""What an operation would do, before it does it.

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


def plan_report(plans: Sequence[Plan]) -> str:
    """The plans as lines, grouped by configuration and operation."""
    lines: list[str] = []
    for plan in plans:
        summary = ", ".join(f"{count} {change.value}" for change, count in sorted(plan.counts().items()))
        lines.append(f"[{plan.config_name}] {plan.operation}: {summary or 'nothing to do'}")
        lines.extend(f"    {change}" for change in plan.changes)
    return "\n".join(lines)
