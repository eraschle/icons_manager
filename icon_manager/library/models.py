import logging
import os
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Protocol

from icon_manager.interfaces.path import FileModel, Folder, FolderModel, JsonFile, PathModel
from icon_manager.rules.manager import RuleManager

log = logging.getLogger(__name__)


class PngFile(FileModel):
    @classmethod
    def _extension(cls) -> str:
        return "png"


class JpgFile(FileModel):
    @classmethod
    def _extension(cls) -> str:
        return "jpg"


class JpegFile(FileModel):
    @classmethod
    def _extension(cls) -> str:
        return "jpeg"


class IconFile(FileModel):
    @classmethod
    def _extension(cls) -> str:
        return "ico"


class LibraryIconFile(IconFile):
    def __init__(self, full_path: str) -> None:
        super().__init__(full_path)
        self.__config = self.__create_config()

    def get_config(self) -> JsonFile:
        return self.__config

    def __create_config(self) -> JsonFile:
        return JsonFile(self.sibling_path(f"{self.name_wo_extension}{JsonFile.extension()}"))


class IconSetting:
    def __init__(self, icon: LibraryIconFile, manager: RuleManager) -> None:
        self.icon = icon
        self.manager = manager

    @property
    def name(self) -> str:
        return self.icon.name_wo_extension

    @property
    def order_key(self) -> tuple[int, str]:
        """Sort key: lower order wins, ties broken by config name.

        The order used to be formatted as a zero-padded two-digit string and
        sorted as text, so "100" sorted before "20" and an order above 99
        silently got the wrong priority.
        """
        return (self.manager.order, self.manager.name)

    @property
    def copy_icon(self) -> bool | None:
        return self.manager.copy_icon

    def archive_files(self) -> Sequence[FileModel]:
        name = self.icon.name_wo_extension
        files = [
            self.icon,
            self.manager.config,
            PngFile(self.icon.sibling_path(f"{name}{PngFile.extension()}")),
            JpgFile(self.icon.sibling_path(f"{name}{JpgFile.extension()}")),
            JpegFile(self.icon.sibling_path(f"{name}{JpegFile.extension()}")),
        ]
        return [file for file in files if file.exists()]

    def is_config_for(self, entry: Folder) -> bool:
        return self.manager.is_allowed(entry)

    def setup_rules(self, before_or_after: Iterable[str]) -> None:
        self.manager.setup_rules(before_or_after)

    def is_empty(self) -> bool:
        return self.manager.is_empty()

    def __str__(self) -> str:
        return f"Icon Setting: {self.icon.name_wo_extension}"

    def __repr__(self) -> str:
        return self.__str__()


class ArchiveFolder(FolderModel):
    folder_name: str = "__archive__"

    @classmethod
    def get_folder_path(cls, entry: PathModel) -> str:
        base = entry.path if entry.is_dir() else entry.parent_path
        return os.path.join(base, cls.folder_name)

    @classmethod
    def get_archive_folder(cls, entry: PathModel) -> "ArchiveFolder":
        return ArchiveFolder(cls.get_folder_path(entry))

    @classmethod
    def is_model(cls, path: str) -> bool:
        return path.endswith(cls.folder_name)

    def get_archive_path(self, model: FileModel) -> str:
        return os.path.join(self.path, model.name)

    def get_archive_file(self, file: FileModel) -> FileModel:
        """Where ``file`` goes inside this archive folder."""
        return type(file)(self.get_archive_path(file))

    @classmethod
    def is_archived(cls, path: str) -> bool:
        """Whether ``path`` lies in an archive folder, at any depth.

        Archiving puts an icon into an archive beside it, so a library with
        subfolders has several. Only the top one used to be recognised, and
        archiving again moved the others one archive deeper each time.
        """
        return cls.folder_name in Path(path).parts


class IconSettingLookup(Protocol):
    """Finds the icon setting an already applied icon file belongs to.

    Narrow on purpose: it is the only thing
    :class:`~icon_manager.content.controller.re_apply.ReApplyController`
    needs from the icon library, so re-applying icons can be tested without
    a library controller. It lives here rather than in ``interfaces`` so that
    ``interfaces`` does not have to import the library it sits below.
    """

    def setting_by_icon(self, icon: IconFile) -> IconSetting | None:
        """The setting whose icon has the same file name as ``icon``."""
        ...
