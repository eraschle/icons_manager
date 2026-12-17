import logging
from collections.abc import Callable, Sequence

from icon_manager.config.user import UserConfig
from icon_manager.content.actions.create import CreateIconAction, ReCreateIconAction
from icon_manager.content.controller.re_apply import ReApplyController
from icon_manager.content.models.matched import MatchedRuleFolder
from icon_manager.crawler.options import FilterOptions
from icon_manager.helpers.decorator import execution, execution_action
from icon_manager.helpers.string import ALIGN_LEFT, prefix_value
from icon_manager.interfaces.actions import Action
from icon_manager.interfaces.builder import FolderCrawlerBuilder
from icon_manager.interfaces.path import Folder, FolderModel
from icon_manager.interfaces.progress import Cancellation, NeverCancelled, NoProgress, ProgressSink
from icon_manager.library.models import IconSetting
from icon_manager.plan import Plan, Result
from icon_manager.rules.manager import ExcludeManager

log = logging.getLogger(__name__)


class RulesApplyBuilder(FolderCrawlerBuilder[MatchedRuleFolder]):
    """Matches folders against the icon settings they could get.

    The settings arrive in the constructor rather than through a setup()
    call before build_models: a builder parameterised after construction is
    a builder whose state can be read by the wrong user configuration.
    """

    def __init__(self, settings: Sequence[IconSetting]) -> None:
        self.settings = settings

    def icon_setting_for(self, model: Folder) -> IconSetting | None:
        for setting in self.settings:
            if not setting.is_config_for(model):
                continue
            return setting
        return None

    def get_matched_folder(self, model: Folder) -> MatchedRuleFolder | None:
        config = self.icon_setting_for(model)
        if config is None:
            return None
        action = prefix_value("Icon", width=7, align=ALIGN_LEFT)
        icon_name = config.icon.name_wo_extension
        icon_name = prefix_value(f'"{icon_name}"', width=25, align=ALIGN_LEFT)
        log.debug(f'{action} {icon_name} to "{model.name}"')
        folder = FolderModel(model.path)
        return MatchedRuleFolder(folder, config)

    def can_build_folder(self, folder: Folder) -> bool:
        return True

    def build_folder_model(self, folder: Folder) -> MatchedRuleFolder | None:
        return self.get_matched_folder(folder)


class RulesApplyOptions(FilterOptions):
    """The filter options of one user configuration."""

    def __init__(
        self,
        exclude: ExcludeManager,
        user_config: UserConfig,
        settings: Sequence[IconSetting] = (),
        cancellation: Cancellation | None = None,
    ) -> None:
        super().__init__(
            exclude,
            skip_names=user_config.skip_folder_names,
            project_markers=user_config.code_folders,
            project_depth=user_config.project_depth,
            # the icon rules inspect folder contents too, so the crawler has
            # to read as deep as the deepest rule asks for
            inspect_depth=FilterOptions.inspect_depth_for(exclude, *(setting.manager for setting in settings)),
            cancellation=cancellation,
        )


class RulesApplyController:
    def __init__(
        self,
        user_config: UserConfig,
        make_builder: Callable[[Sequence[IconSetting]], FolderCrawlerBuilder[MatchedRuleFolder]] = RulesApplyBuilder,
    ) -> None:
        self.user_config = user_config
        self.make_builder = make_builder
        self.folders: list[MatchedRuleFolder] = []
        self.progress: ProgressSink = NoProgress()
        self.cancellation: Cancellation = NeverCancelled()

    @execution(message="Searched for matches", start_message="Searching for matches")
    def search_and_find_matches(self, folders: list[Folder], settings: Sequence[IconSetting]):
        self.folders = self.make_builder(settings).build_models(folders)

    @execution_action(message="Created matched icons", start_message="Creating matched icons")
    def creating_found_matches(self, exclude: ExcludeManager) -> Action:
        action = CreateIconAction(self.folders, self.user_config)
        action.reporting_to(self.progress, self.cancellation).async_execute()
        return action

    def plan_found_matches(self) -> Plan:
        """What creating_found_matches would write, from the same action."""
        return CreateIconAction(self.folders, self.user_config).plan()

    def plan_re_apply_matches(self, controller: ReApplyController) -> Plan:
        """What re_apply_matches would write, from the same action."""
        return ReCreateIconAction(controller, self.user_config).plan()

    def re_apply_matches(self, controller: ReApplyController) -> Result:
        action = ReCreateIconAction(controller, self.user_config)
        action.reporting_to(self.progress, self.cancellation).execute()
        if action.any_executed():
            log.info(action.get_log_message(MatchedRuleFolder))
        return action.result()
