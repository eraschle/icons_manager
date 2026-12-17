import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock

from icon_manager.helpers.string import (
    ALIGN_LEFT,
    ALIGN_RIGHT,
    THOUSAND,
    fixed_length,
    list_value,
    prefix_value,
)
from icon_manager.interfaces.path import PathModel
from icon_manager.plan import Change, Plan, PlannedChange

log = logging.getLogger(__name__)


class Action[TEntry: PathModel](ABC):
    """Abstract base class for path operations.

    This class provides a framework for executing actions on collections of
    path entries (files and folders). Subclasses must implement the specific
    action logic and conditions for execution.

    Type Parameters:
        TEntry: Type of path entries this action operates on, must be bound to PathModel.
    """

    def __init__(self, config_name: str | None, entries: Sequence[TEntry], action_log: str) -> None:
        super().__init__()
        self.config_name = config_name
        self.entries = entries
        self.files: list[PathModel] = []
        self.folders: list[PathModel] = []
        self._action_log = action_log
        self._lock = Lock()

    def execute(self) -> None:
        """Execute the action on all entries that meet the execution criteria.

        This method iterates through all entries, checks if each can be executed,
        categorizes them as files or folders, and executes the specific action.
        """
        for entry in self.entries:
            self.action_execute(entry)

    def async_execute(self) -> None:
        """Execute on all entries concurrently.

        Falls back to :meth:`execute` for fewer than two entries: a pool
        sized ``len(self.entries)`` raised ValueError on an empty match and
        spawned one thread per entry for a large one.
        """
        if len(self.entries) < 2:
            self.execute()
            return
        prefix = "execute action"
        if self.config_name is not None:
            prefix = f"execute action {self.config_name}"
        workers = min(len(self.entries), 32)
        with ThreadPoolExecutor(thread_name_prefix=prefix, max_workers=workers) as executor:
            task = {executor.submit(self.action_execute, entry): entry for entry in self.entries}
            for future in as_completed(task):
                entry = task[future]
                try:
                    future.result()
                except Exception as exc:
                    log.exception("%r Exception: %s", entry, exc)

    def action_execute(self, entry: TEntry) -> None:
        if not self.can_execute(entry):
            return
        if entry.is_file():
            self.files.append(entry)
        if entry.is_dir():
            self.folders.append(entry)
        self.execute_action(entry)

    @abstractmethod
    def can_execute(self, entry: TEntry) -> bool:
        """Check if the action can be executed on the given entry.

        Parameters
        ----------
        entry : TEntry
            Path entry to check.

        Returns
        -------
        bool
            True if the action can be executed on this entry, False otherwise.
        """
        pass

    @abstractmethod
    def execute_action(self, entry: TEntry) -> None:
        """Execute the specific action on the given entry.

        Parameters
        ----------
        entry : TEntry
            Path entry to execute the action on.

        Notes
        -----
        This method is called for each entry that passes the can_execute check.
        """
        pass

    def execution_summary(self) -> tuple[Sequence[PathModel], Sequence[PathModel]]:
        """The files and folders this action touched.

        Read by the @execution_action decorator, which asks for this through
        a protocol of its own rather than importing Action - a logging
        helper must not depend on the layer it decorates.
        """
        return self.files, self.folders

    def any_executed(self) -> bool:
        """Check if any actions were executed.

        Returns
        -------
        bool
            True if at least one file or folder was processed, False otherwise.
        """
        return len(self.files) > 0 or len(self.folders) > 0

    def _log_prefix(self, model: type, width: int = 10, align: str = ALIGN_LEFT) -> str:
        return prefix_value(model.__name__, width=width, align=align)

    def _log_action(self, width: int = 20, align: str = ALIGN_LEFT) -> str:
        return fixed_length(self._action_log, width=width, align=align)

    def _log_files(self, width: int = THOUSAND, align: str = ALIGN_RIGHT) -> str:
        return list_value(self.files, width=width, align=align)

    def _log_folders(self, width: int = THOUSAND, align: str = ALIGN_RIGHT) -> str:
        return list_value(self.folders, width=width, align=align)

    def get_log_message(self, model: type) -> str:
        """Generate complete log message for the action.

        Parameters
        ----------
        model : type
            Model class to include in the log message.

        Returns
        -------
        str
            Complete formatted log message including action, files, and folders.
        """
        name = self._log_prefix(model)
        action = self._log_action()
        files = self._log_files()
        folders = self._log_folders()
        return f'{name}: {action} "{files}" Files / "{folders}" Folders'


class DeleteAction(Action[PathModel]):
    """Concrete action implementation for deleting path entries.

    This action removes files and folders from the filesystem. It only operates
    on entries that exist on the filesystem.
    """

    def __init__(self, config_name: str | None, entries: Sequence[PathModel]) -> None:
        super().__init__(config_name, entries, "Deleted")

    def can_execute(self, entry: PathModel) -> bool:
        """Check if entry can be deleted.

        Parameters
        ----------
        entry : PathModel
            Path entry to check.

        Returns
        -------
        bool
            True if the entry exists on the filesystem, False otherwise.
        """
        return entry.exists()

    def execute_action(self, entry: PathModel) -> None:
        """Delete the specified entry from the filesystem.

        Parameters
        ----------
        entry : PathModel
            Path entry to delete.
        """
        entry.remove()

    def plan(self, operation: str, config_name: str) -> Plan:
        """What this action would delete, without deleting it.

        Uses the same can_execute the deletion does, so a dry run and a real
        run agree on which entries are even eligible.
        """
        changes = [PlannedChange(Change.REMOVE, entry.path) for entry in self.entries if self.can_execute(entry)]
        return Plan(operation, config_name, changes)
