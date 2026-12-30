import logging
from collections.abc import Iterable, Sequence
from enum import StrEnum
from typing import Any
from uuid import uuid4

from icon_manager.config.base import Config
from icon_manager.crawler.options import DEFAULT_PROJECT_DEPTH
from icon_manager.data.json_source import JsonSource
from icon_manager.helpers.environment import get_converted_env_path
from icon_manager.helpers.resource import user_config_template_path
from icon_manager.interfaces.path import (
    ConfigFile,
    IconSearchFolder,
    PathModel,
    SearchFolder,
)

log = logging.getLogger(__name__)


class UserConfig(Config):
    @classmethod
    def file_name(cls) -> str:
        return "*.config"

    def __init__(
        self,
        name: str,
        icons_path: SearchFolder,
        search_folders: Sequence[IconSearchFolder],
        code_folders: Iterable[str],
        exclude_folders: Iterable[str],
        before_or_after: Iterable[str],
        copy_icon: bool,
        project_depth: int = DEFAULT_PROJECT_DEPTH,
    ) -> None:
        super().__init__()
        self.uuid = uuid4()
        self.name = name
        self.icons_path = icons_path
        self.search_folders = search_folders
        self.code_folders = code_folders
        self.exclude_folders = exclude_folders
        self.before_or_after: set[str] = set(before_or_after)
        self.copy_icon = copy_icon
        self.project_depth = project_depth

    @property
    def skip_folder_names(self) -> frozenset[str]:
        """Folder names that get no icon and are never searched.

        Both lists: ``exclude_folders`` because that is what it is for, and
        ``code_folders`` because a marker folder like ``.git`` or ``.venv``
        is not a folder you give an icon to either - it only marks its
        parent as a project.
        """
        return frozenset(self.exclude_folders) | frozenset(self.code_folders)

    def validate(self) -> None:
        """Raise if this configuration cannot be used to apply icons.

        Used to assign the crawler's module globals instead, which silently
        made the last validated configuration's exclude lists apply to all
        of them; those lists now travel in
        :class:`~icon_manager.crawler.options.FilterOptions`.
        """
        if not self.icons_path.exists():
            raise ValueError(f'Icon library "{self.icons_path.path}" does not exist [{self.name}]')
        if not self.has_search_folders():
            raise ValueError(f"No existing search folder configured [{self.name}]")

    def has_search_folders(self) -> bool:
        return len(self.search_folders) > 0

    def search_folder_by(self, entry: PathModel) -> IconSearchFolder:
        for search_folder in self.search_folders:
            if not search_folder.is_path_entry(entry):
                continue
            return search_folder
        raise ValueError(f"Search folder for {entry.path} not exists")


class UserConfigs(StrEnum):
    CONFIG_SECTION = "config"
    CODE_FOLDERS = "code_folders"
    EXCLUDE_FOLDERS = "exclude_folders"
    SEARCH_FOLDERS = "search_folders"
    SEARCH_PATH = "path"
    ICONS_PATH = "icons_path"
    COPY_ICONS = "copy_icon"
    BEFORE_OR_AFTER = "before_or_after"
    PROJECT_DEPTH = "project_depth"


def get_icons_path(file: ConfigFile, content: dict[str, Any]) -> SearchFolder:
    icons_path = content.get(UserConfigs.ICONS_PATH, None)
    if icons_path is None:
        raise ValueError(f"Icon path DOES NOT exists in {file.path}")
    return SearchFolder(get_converted_env_path(icons_path))


def get_icons_search_folder(content: dict[str, Any]) -> IconSearchFolder:
    search_path = content.get(UserConfigs.SEARCH_PATH, None)
    if search_path is None:
        raise ValueError("NO path for search folders found")
    search_path = get_converted_env_path(search_path)
    icon_copy = content.get(UserConfigs.COPY_ICONS, None)
    return IconSearchFolder(search_path, icon_copy)


def get_search_folders(file: ConfigFile, content: dict[str, Any]) -> Sequence[IconSearchFolder]:
    search_folder_configs = content.get(UserConfigs.SEARCH_FOLDERS, None)
    if search_folder_configs is None:
        raise ValueError(f"Search folders DOES NOT exists in {file.path}")
    if not isinstance(search_folder_configs, list) or len(search_folder_configs) == 0:
        raise ValueError(f"No search folders are specified in {file.path}")
    search_folders = []
    for folder_config in search_folder_configs:
        if not isinstance(folder_config, dict):
            raise ValueError("Search folder config is a list of Dicts")
        icon_search = get_icons_search_folder(folder_config)
        if not icon_search.exists():
            message = f"{icon_search.name} does not exists [{icon_search.path}]"
            log.info(message)
            continue
        search_folders.append(icon_search)
    return search_folders


class UserConfigFactory:
    def __init__(self, source: JsonSource) -> None:
        self.source = source

    def create(self, file: ConfigFile) -> UserConfig:
        content = self.source.read(file)
        content = content.get(UserConfigs.CONFIG_SECTION, {})
        icons_path = get_icons_path(file, content)
        search_folders = get_search_folders(file, content)
        copy_icon = content.get(UserConfigs.COPY_ICONS, False)
        before_or_after = content.get(UserConfigs.BEFORE_OR_AFTER, [])
        code_folders = content.get(UserConfigs.CODE_FOLDERS, [])
        exclude_folders = content.get(UserConfigs.EXCLUDE_FOLDERS, [])
        project_depth = content.get(UserConfigs.PROJECT_DEPTH, DEFAULT_PROJECT_DEPTH)
        config_name = file.name
        return UserConfig(
            config_name,
            icons_path,
            search_folders,
            code_folders,
            exclude_folders,
            before_or_after,
            copy_icon,
            project_depth,
        )

    def copy_user_config_template(self, user_config: ConfigFile) -> None:
        template_config = ConfigFile(user_config_template_path())
        template_config.copy_to(user_config)

    def prepare_template(self, user_config: ConfigFile) -> None:
        content = self.source.read(user_config)
        if content is None:
            raise RuntimeError("Should not be possible")
        chaining_configs = [
            UserConfigs.SEARCH_FOLDERS,
            UserConfigs.BEFORE_OR_AFTER,
            UserConfigs.ICONS_PATH,
            UserConfigs.COPY_ICONS,
        ]
        configs = content.get(UserConfigs.CONFIG_SECTION, {})
        for section, values in configs.items():
            if section not in chaining_configs:
                continue
            if isinstance(values, str):
                content[UserConfigs.CONFIG_SECTION][section] = ""
            elif isinstance(values, list):
                content[UserConfigs.CONFIG_SECTION][section] = []
            elif isinstance(values, bool):
                content[UserConfigs.CONFIG_SECTION][section] = False
            else:
                content[UserConfigs.CONFIG_SECTION].pop(section)
        self.source.write(user_config, content)

    def create_template(self, user_config: ConfigFile) -> ConfigFile:
        self.copy_user_config_template(user_config)
        self.prepare_template(user_config)
        return user_config
