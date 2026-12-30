import logging
from collections.abc import Iterable, Sequence

from icon_manager.config.user import UserConfig
from icon_manager.content.controller.base import ContentController
from icon_manager.content.models.matched import MatchedIconFolder
from icon_manager.crawler.filters import folders_by_name
from icon_manager.helpers.decorator import execution
from icon_manager.interfaces.actions import DeleteAction
from icon_manager.interfaces.builder import FolderCrawlerBuilder
from icon_manager.interfaces.path import Folder
from icon_manager.library.models import IconSetting

log = logging.getLogger(__name__)


class IconFolderBuilder(FolderCrawlerBuilder[MatchedIconFolder]):
    def can_build_folder(self, folder: Folder) -> bool:
        return folder.name == MatchedIconFolder.folder_name

    def build_folder_model(self, folder: Folder) -> MatchedIconFolder | None:
        return MatchedIconFolder(folder.path)


class IconFolderController(ContentController):
    def __init__(
        self,
        user_config: UserConfig,
        builder: FolderCrawlerBuilder | None = None,
    ) -> None:
        super().__init__(user_config)
        self.builder = builder or IconFolderBuilder()
        self.folders: list[MatchedIconFolder] = []

    @execution(message="Crawle & build __icon__ folder")
    def crawle_and_build_result(self, folders: list[Folder], settings: Sequence[IconSetting]) -> None:
        folders = folders_by_name(folders, [MatchedIconFolder.folder_name])
        self.folders = self.builder.build_models(folders)

    def _delete_action(self) -> DeleteAction:
        return DeleteAction(self.user_config.name, self.folders)

    def folders_with_icon(self) -> Iterable[MatchedIconFolder]:
        return [folder for folder in self.folders if len(folder.get_icons()) > 0]
