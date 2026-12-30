import logging
from collections.abc import Sequence

from icon_manager.config.user import UserConfig
from icon_manager.content.controller.desktop import DesktopIniCreator
from icon_manager.content.controller.re_apply import ReApplyController
from icon_manager.content.models.matched import MatchedRuleFolder
from icon_manager.interfaces.actions import Action
from icon_manager.plan import Change, Plan, PlannedChange

log = logging.getLogger(__name__)


class CreateIconAction(Action[MatchedRuleFolder]):
    def __init__(
        self,
        entries: Sequence[MatchedRuleFolder],
        user_config: UserConfig,
        action_log: str = "Added Icons to Folders",
        controller: DesktopIniCreator | None = None,
    ) -> None:
        super().__init__(user_config.name, entries, action_log)
        self.user_config = user_config
        self.controller = controller or DesktopIniCreator()

    def can_execute(self, entry: MatchedRuleFolder) -> bool:
        if not entry.desktop_ini.exists():
            return True
        can_write = self.controller.can_write(entry.desktop_ini)
        if not can_write:
            log.warning(f'Can not write desktop.ini in "{entry.path}"')
        return can_write

    def copy_icon_for(self, entry: MatchedRuleFolder) -> bool:
        """Whether this folder gets its own copy of the icon.

        Three places may say so, each overriding the one before: the user
        configuration, the search folder the match sits in, and the icon's
        own configuration. Named rather than inlined in execute_action so
        that a dry run describes exactly what a real run would do.
        """
        copy_icon = self.user_config.copy_icon
        search_folder = self.user_config.search_folder_by(entry)
        if search_folder.copy_icon is not None:
            copy_icon = search_folder.copy_icon
        if entry.setting.copy_icon is not None:
            copy_icon = entry.setting.copy_icon
        return copy_icon

    def execute_action(self, entry: MatchedRuleFolder) -> None:
        self.controller.write(entry, self.copy_icon_for(entry))

    def plan(self) -> Plan:
        """What this action would write, without writing it.

        Produced from the same can_execute and copy_icon_for the execution
        uses, so the preview cannot drift from the real run.
        """
        changes: list[PlannedChange] = []
        for entry in self.entries:
            if not self.can_execute(entry):
                changes.append(PlannedChange(Change.SKIP, entry.path, "a desktop.ini this tool did not write"))
                continue
            icon = entry.setting.icon.name_wo_extension
            changes.append(PlannedChange(Change.ICON, entry.path, f"icon {icon}"))
            if self.copy_icon_for(entry):
                changes.append(PlannedChange(Change.COPY, entry.local_icon.path, f"from {entry.library_icon.path}"))
        return Plan(self._action_log, self.user_config.name, changes)

    def get_log_message(self, model: type) -> str:
        name = self._log_prefix(model)
        action = self._log_action()
        folders = self._log_folders()
        return f'{name}: {action} "{folders}" Folders'


class ReCreateIconAction(CreateIconAction):
    def __init__(
        self,
        re_apply: ReApplyController,
        user_config: UserConfig,
        controller: DesktopIniCreator | None = None,
    ) -> None:
        super().__init__(
            re_apply.get_rule_folders(),
            user_config,
            action_log="Re added Icons to folder",
            controller=controller,
        )
