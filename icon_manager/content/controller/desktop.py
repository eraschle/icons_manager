import logging
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence

from icon_manager.config.user import UserConfig
from icon_manager.content.controller.base import ContentController
from icon_manager.content.models.desktop import DesktopIniFile, is_git_folder
from icon_manager.content.models.matched import (
    MatchedIconFile,
    MatchedIconFolder,
    MatchedRuleFolder,
)
from icon_manager.crawler.filters import files_by_extension
from icon_manager.data.ini_source import TextLineSource
from icon_manager.helpers.decorator import execution, execution_action
from icon_manager.interfaces.actions import Action, DeleteAction
from icon_manager.interfaces.builder import FileCrawlerBuilder
from icon_manager.interfaces.path import File, Folder, PathModel
from icon_manager.library.models import IconSetting, LibraryIconFile
from icon_manager.plan import Plan

log = logging.getLogger(__name__)


# region MATCHED DESKTOP INI


class DesktopFileChecker:
    def __init__(self, source: TextLineSource) -> None:
        self.source = source

    def is_app_file(self, file: File | PathModel) -> bool:
        if isinstance(file, DesktopIniFile):
            source_file = file
        else:
            source_file = DesktopIniFile(file.path)
        content_lines = self.source.read(source_file)
        for line in content_lines:
            if DesktopIniBuilder.app_entry not in line:
                continue
            return True
        return False


class DesktopIniBuilder(FileCrawlerBuilder[DesktopIniFile]):
    app_entry = "IconManager=1"

    def __init__(self, source: TextLineSource) -> None:
        super().__init__()
        self.checker = DesktopFileChecker(source)

    def can_build_file(self, file: File) -> bool:
        return DesktopIniFile.is_model(file.path) and self.checker.is_app_file(file)

    def build_file_model(self, file: File) -> DesktopIniFile | None:
        return DesktopIniFile(file.path)


class DesktopDeleteAction(DeleteAction):
    def __init__(self, config_name: str | None, entries: Sequence[PathModel], checker: DesktopFileChecker) -> None:
        super().__init__(config_name, entries)
        self.checker = checker

    def can_execute(self, entry: PathModel) -> bool:
        can_execute = super().can_execute(entry)
        return can_execute and self.checker.is_app_file(entry)


class DesktopIniController(ContentController[DesktopIniFile]):
    def __init__(
        self,
        user_config: UserConfig,
        builder: DesktopIniBuilder | None = None,
    ) -> None:
        super().__init__(user_config, builder or DesktopIniBuilder(TextLineSource()))
        self.desktop_files: list[DesktopIniFile] = []

    @execution(message="Crawle & build DESKTOP.INI-files")
    def crawle_and_build_result(self, folders: list[Folder], settings: Sequence[IconSetting]) -> None:
        extensions = [DesktopIniFile.extension(with_point=False)]
        files = files_by_extension(folders, extensions)
        self.desktop_files = self.builder.build_models(files)

    def plan_delete_content(self) -> Plan:
        """What delete_content would remove, from the same entries it uses."""
        return self._delete_action().plan("Delete desktop.ini files", self.user_config.name)

    @execution_action(message="Deleted DESKTOP.INI-files")
    def _delete_action(self) -> DesktopDeleteAction:
        """The action both delete_content and plan_delete_content work from."""
        checker = DesktopFileChecker(TextLineSource())
        return DesktopDeleteAction(self.user_config.name, self.desktop_files, checker)

    def delete_content(self) -> Action:
        action = self._delete_action()
        action.execute()
        return action


# endregion


# region COMMANDS


lock = threading.Lock()


class ConfigCommand(ABC):
    def __init__(self, order: int, copy_icon: bool) -> None:
        super().__init__()
        self.order = order
        self.copy_icon = copy_icon

    @property
    @abstractmethod
    def model(self) -> PathModel:
        """What this command acts on, so a failure can name it.

        Each command used to repeat the folder in its own log call; stating
        the target once lets execute_commands report every step the same way.
        """

    @abstractmethod
    def pre_command(self):
        pass

    @abstractmethod
    def post_command(self):
        pass

    def __repr__(self) -> str:
        return self.__class__.__name__


def error_message(model: PathModel, message: str) -> str:
    return f'{model.name} >> "{message}"'


class FolderIconError(OSError):
    """Applying an icon to one folder did not fully succeed.

    Every step used to log its OSError and carry on, so the folder was
    recorded as done while nothing had been written. The steps still all run
    - a failing attribute must not stop the rest - but the failures are
    collected and raised together, so the Action that called this records
    the folder as failed and names what went wrong.
    """

    def __init__(self, folder: PathModel, failures: Sequence[tuple[str, OSError]]) -> None:
        self.folder = folder
        self.failures = tuple(failures)
        steps = "; ".join(f"{step}: {error}" for step, error in failures)
        super().__init__(f"{len(failures)} step(s) failed - {steps}")


class RuleFolderCommand(ConfigCommand):
    def __init__(self, order: int, copy_icon: bool, rule_folder: MatchedRuleFolder) -> None:
        super().__init__(order, copy_icon)
        self.rule_folder = rule_folder

    def can_change_attribute(self) -> bool:
        if is_git_folder(self.rule_folder.path):
            return False
        if not self.copy_icon:
            return True
        return self.rule_folder.icon_folder.exists()

    @property
    def model(self) -> PathModel:
        return self.rule_folder

    def pre_command(self):
        if not self.copy_icon or not self.can_change_attribute():
            return
        self.rule_folder.icon_folder.create()

    def post_command(self):
        if not self.can_change_attribute():
            return
        self.rule_folder.set_read_only(is_read_only=True)


class IconFolderCommand(ConfigCommand):
    def __init__(self, order: int, copy_icon: bool, icon_folder: MatchedIconFolder) -> None:
        super().__init__(order, copy_icon)
        self.icon_folder = icon_folder

    @property
    def model(self) -> PathModel:
        return self.icon_folder

    def pre_command(self):
        if not self.copy_icon or self.icon_folder.exists():
            return
        self.icon_folder.create()

    def post_command(self):
        if not self.icon_folder.exists():
            return
        self.icon_folder.set_hidden(is_hidden=True)


class IconFileCommand(ConfigCommand):
    def __init__(
        self,
        order: int,
        copy_icon: bool,
        icon: MatchedIconFile,
        library: LibraryIconFile,
    ) -> None:
        super().__init__(order, copy_icon)
        self.icon = icon
        self.library = library

    @property
    def model(self) -> PathModel:
        return self.icon

    def pre_command(self):
        if not self.copy_icon or self.icon.exists():
            return
        with lock:
            self.library.copy_to(self.icon)

    def post_command(self):
        if not self.icon.exists():
            return
        self.icon.set_hidden(is_hidden=True)


class DesktopIniCommand(ConfigCommand):
    def __init__(self, order: int, copy_icon: bool, desktop: DesktopIniFile) -> None:
        super().__init__(order, copy_icon)
        self.desktop = desktop

    @property
    def model(self) -> PathModel:
        return self.desktop

    def pre_command(self):
        if not self.desktop.exists():
            return
        self.desktop.set_writeable_and_visible()

    def post_command(self):
        if not self.desktop.exists():
            return
        self.desktop.set_protected_and_hidden()


# endregion


# region DESKTOP INI CONTROLLER


def get_commands(rule_folder: MatchedRuleFolder, copy_icon: bool) -> list[ConfigCommand]:
    icon_folder = rule_folder.icon_folder
    local_icon = rule_folder.local_icon
    library_icon = rule_folder.library_icon
    return [
        RuleFolderCommand(1, copy_icon, rule_folder),
        IconFolderCommand(2, copy_icon, icon_folder),
        IconFileCommand(3, copy_icon, local_icon, library_icon),
        DesktopIniCommand(4, copy_icon, rule_folder.desktop_ini),
    ]


class DesktopIniCreator:
    def __init__(self, source: TextLineSource | None = None) -> None:
        source = source or TextLineSource()
        self.source = source
        self.checker = DesktopFileChecker(source)

    def can_write(self, file: DesktopIniFile) -> bool:
        if not file.exists():
            return True
        return self.checker.is_app_file(file)

    def create_content(self, manager: MatchedRuleFolder) -> Iterable[str]:
        return [
            "[.ShellClassInfo]",
            f"IconResource={manager.icon_path_for_desktop_ini()},0",
            DesktopIniBuilder.app_entry,
            "[ViewState]",
            "Mode=",
            "Vid=",
            "FolderType=Generic",
        ]

    def order_commands(self, commands: list[ConfigCommand], reverse: bool) -> None:
        commands.sort(key=lambda cmd: cmd.order, reverse=reverse)

    def execute_commands(self, commands: list[ConfigCommand], func_name: str) -> list[tuple[str, OSError]]:
        """Run the step on every command, and report the ones that failed.

        All of them run even when one fails: a folder whose attribute could
        not be set should still get its desktop.ini. Collecting rather than
        raising here is what keeps that true.
        """
        failures: list[tuple[str, OSError]] = []
        for command in commands:
            function = getattr(command, func_name)
            try:
                function()
            except OSError as ex:
                step = f"{command!r}.{func_name}"
                log.exception(error_message(command.model, step))
                failures.append((step, ex))
        return failures

    def write(self, folder: MatchedRuleFolder, copy_icon: bool) -> None:
        """Apply the icon to one folder.

        Raises FolderIconError if any step failed, so the calling Action
        records the folder as failed instead of as done. Every step is still
        attempted first.
        """
        commands = get_commands(folder, copy_icon)
        self.order_commands(commands, reverse=False)
        failures = self.execute_commands(commands, "pre_command")
        try:
            with lock:
                self.source.write(folder.desktop_ini, self.create_content(folder))
        except OSError as ex:
            log.exception(error_message(folder, "Write desktop.ini"))
            failures.append(("write desktop.ini", ex))
        self.order_commands(commands, reverse=True)
        failures.extend(self.execute_commands(commands, "post_command"))
        if failures:
            raise FolderIconError(folder, failures)


# endregion
