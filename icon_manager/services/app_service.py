import logging
import os
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed

from icon_manager.config.app import AppConfig
from icon_manager.config.user import UserConfig
from icon_manager.content.controller.desktop import DesktopIniController
from icon_manager.content.controller.icon_file import IconFileController
from icon_manager.content.controller.icon_folder import IconFolderController
from icon_manager.content.controller.rules_apply import RulesApplyController
from icon_manager.library.controller import IconLibraryController
from icon_manager.services.base import IConfigService, IServiceProtocol
from icon_manager.services.config_service import ConfigService

log = logging.getLogger(__name__)


def thread_count(services: Sequence[IConfigService]) -> int:
    return max(len(services) + (os.cpu_count() or 5) - 2, 1)


class IconsAppService(IServiceProtocol):
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.services: list[IConfigService] = []

    def _create_service(self, user_config: UserConfig) -> IConfigService:
        library = IconLibraryController(user_config)
        desktop = DesktopIniController(user_config)
        folders = IconFolderController(user_config)
        files = IconFileController(user_config)
        rules = RulesApplyController(user_config)
        return ConfigService(
            user_config,
            settings=library,
            desktop=desktop,
            icon_folders=folders,
            icon_files=files,
            rules=rules,
        )

    def setup(self):
        for user_config in self.config.user_configs:
            controller = self._create_service(user_config)
            self.services.append(controller)

    def _run_parallel(self, name: str, operation: Callable[[IConfigService], None]) -> None:
        with ThreadPoolExecutor(thread_name_prefix=name,
                                max_workers=thread_count(self.services)) as executor:
            task = {executor.submit(operation, service): service for service in self.services}
            for future in as_completed(task):
                try:
                    future.result()
                except Exception:
                    log.exception("%s failed for %s", name, task[future].user_config.name)

    def create_settings(self):
        for service in self.services:
            service.create_icon_settings()

    def create_library_configs(self):
        for service in self.services:
            service.create_icon_configs()

    def update_library_configs(self):
        for service in self.services:
            service.update_icon_configs()

    def delete_library_configs(self):
        for service in self.services:
            service.delete_icon_configs()

    def archive_icons_and_configs(self):
        for service in self.services:
            service.archive_library()

    def setup_and_merge_user_service(self):
        for service in self.services:
            service.update_before_and_after(self.config.before_or_after)
            exclude = self.config.create_exclude_rules()
            service.set_exclude_manager(exclude)

    def find_and_apply_matches(self, overwrite):
        for service in self.services:
            service.find_and_apply()

    def async_find_and_apply_matches(self):
        self._run_parallel('find_and_apply_matches', lambda service: service.find_and_apply())

    def find_existing_content(self):
        for service in self.services:
            service.find_existing()

    def async_find_existing_content(self):
        self._run_parallel('find_existing_content', lambda service: service.find_existing())

    def re_apply_matched_icons(self):
        for service in self.services:
            service.re_apply_icons()

    def delete_icon_settings(self):
        for config_service in self.services:
            config_service.delete_setting()

    def async_delete_icon_settings(self):
        self._run_parallel('delete_icon_settings', lambda service: service.delete_setting())
