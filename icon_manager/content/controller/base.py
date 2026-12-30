import logging
from abc import ABC, abstractmethod
from collections.abc import Sequence

from icon_manager.config.user import UserConfig
from icon_manager.helpers.decorator import execution_action
from icon_manager.interfaces.actions import Action, DeleteAction
from icon_manager.interfaces.path import Folder
from icon_manager.interfaces.progress import Cancellation, NeverCancelled, NoProgress, ProgressSink
from icon_manager.library.models import IconSetting
from icon_manager.plan import Plan

log = logging.getLogger(__name__)


class ContentController(ABC):
    """Finds and removes one kind of content this tool writes.

    The three kinds - desktop.ini files, ``__icon__`` folders and the icon
    files copied into them - differ only in what they look for, so each
    subclass supplies a builder and the two operations below.
    """

    def __init__(self, user_config: UserConfig) -> None:
        self.user_config = user_config
        self.progress: ProgressSink = NoProgress()
        self.cancellation: Cancellation = NeverCancelled()

    @abstractmethod
    def crawle_and_build_result(self, folders: list[Folder], settings: Sequence[IconSetting]) -> None:
        """Collect this controller's content from an already crawled tree.

        The abstract signature took a third ``exclude`` argument that no
        implementation accepted, so none of them actually overrode it.
        """

    @abstractmethod
    def _delete_action(self) -> DeleteAction:
        """The action both delete_content and plan_delete_content work from."""

    def plan_delete_content(self) -> Plan:
        """What delete_content would remove, from the same entries it uses."""
        return self._delete_action().plan("Delete content", self.user_config.name)

    @execution_action(message="Deleted content")
    def delete_content(self) -> Action:
        """Delete the collected content, returning the action that did it.

        The action carries the counts that ``@execution_action`` logs, so it
        is returned rather than discarded.
        """
        action = self._delete_action().reporting_to(self.progress, self.cancellation)
        action.execute()
        return action
