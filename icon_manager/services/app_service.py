import logging
import os
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed

from icon_manager.config.app import AppConfig
from icon_manager.config.user import UserConfig
from icon_manager.content.controller.desktop import DesktopIniController
from icon_manager.content.controller.icon_file import IconFileController
from icon_manager.content.controller.icon_folder import IconFolderController
from icon_manager.content.controller.rules_apply import RulesApplyController
from icon_manager.interfaces.progress import Cancellation, NeverCancelled, NoProgress, ProgressSink
from icon_manager.library.controller import IconLibraryController
from icon_manager.plan import AppliedChange, Change, Outcome, Plan, Result
from icon_manager.services.config_service import ConfigService

log = logging.getLogger(__name__)


def thread_count(services: Sequence[ConfigService]) -> int:
    return len(services) + (os.cpu_count() or 5) - 2


class IconsAppService:
    """Runs one :class:`ConfigService` per user configuration.

    Every operation is the same fan-out over those services, which is why
    they all go through :meth:`_for_each`: the only difference between them
    is whether the user configurations may be processed concurrently.
    Operations that walk the search folders may, because they touch disjoint
    folder trees; operations on the icon library may not, because several
    user configurations can point at the same library.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.services: list[ConfigService] = []
        self.progress: ProgressSink = NoProgress()
        self.cancellation: Cancellation = NeverCancelled()

    def _create_service(self, user_config: UserConfig) -> ConfigService:
        return ConfigService(
            user_config,
            settings=IconLibraryController(user_config),
            desktop=DesktopIniController(user_config),
            icon_folders=IconFolderController(user_config),
            icon_files=IconFileController(user_config),
            rules=RulesApplyController(user_config),
        )

    def setup(self) -> None:
        for user_config in self.config.user_configs:
            service = self._create_service(user_config)
            service.reporting_to(self.progress, self.cancellation)
            self.services.append(service)

    def reporting_to(self, progress: ProgressSink, cancellation: Cancellation) -> None:
        """Report progress and honour cancellation across every configuration.

        Call before setup(); the services take their copy when they are
        built.
        """
        self.progress = progress
        self.cancellation = cancellation
        for service in self.services:
            service.reporting_to(progress, cancellation)

    def _for_each(self, operation: str, concurrent: bool = False) -> list[Result]:
        """Call ``operation`` on every service and collect what each did.

        One failing user configuration must not abort the others, so a
        configuration that raises before it can produce a result gets one
        saying so, rather than vanishing into a log line.
        """
        results: list[Result] = []
        if not concurrent or len(self.services) < 2:
            for service in self.services:
                if self.cancellation.is_cancelled():
                    break
                results.append(self._result_of(service, operation))
            return results
        with ThreadPoolExecutor(thread_name_prefix=operation, max_workers=thread_count(self.services)) as executor:
            tasks = {executor.submit(self._result_of, service, operation): service for service in self.services}
            for future in as_completed(tasks):
                service = tasks[future]
                try:
                    results.append(future.result())
                except Exception as exc:
                    log.error("%r Exception: %s", service.user_config, exc)
                    results.append(self._failure(service, operation, exc))
        return results

    def _result_of(self, service: ConfigService, operation: str) -> Result:
        try:
            result = getattr(service, operation)()
        except Exception as exc:
            log.error("%r Exception: %s", service.user_config, exc)
            return self._failure(service, operation, exc)
        return result if isinstance(result, Result) else Result(operation, service.user_config.name)

    @staticmethod
    def _failure(service: ConfigService, operation: str, exc: Exception) -> Result:
        """A result for a configuration that could not run the operation."""
        failed = AppliedChange(Change.SKIP, service.user_config.name, Outcome.FAILED, str(exc))
        return Result(operation, service.user_config.name, [failed])

    # --- icon library -----------------------------------------------------

    def create_settings(self) -> list[Result]:
        return self._for_each("create_settings")

    def create_library_configs(self) -> list[Result]:
        return self._for_each("create_icon_configs")

    def update_library_configs(self) -> list[Result]:
        return self._for_each("update_icon_configs")

    def delete_library_configs(self) -> list[Result]:
        return self._for_each("delete_icon_configs")

    def archive_icons_and_configs(self) -> list[Result]:
        return self._for_each("archive_library")

    # --- search folders ---------------------------------------------------

    def setup_and_merge_user_service(self) -> None:
        for service in self.services:
            service.update_before_and_after(self.config.before_or_after)
            service.set_exclude_manager(self.config.create_exclude_rules())

    def find_and_apply_matches(self) -> list[Result]:
        return self._for_each("find_and_apply_matches", concurrent=True)

    def find_existing_content(self) -> list[Result]:
        return self._for_each("find_existing_content", concurrent=True)

    def re_apply_matched_icons(self) -> list[Result]:
        return self._for_each("re_apply_icons")

    def delete_icon_settings(self) -> list[Result]:
        return self._for_each("delete_content", concurrent=True)

    # --- previews ---------------------------------------------------------

    def plan_for_each(self, operation: str) -> list[Plan]:
        """The plan of ``operation`` for every user configuration.

        The same string dispatch _for_each uses, so an operation cannot gain
        a preview the fan-out does not know about, or the other way round -
        ``test_cli_behaviour`` asserts that every option has both.
        """
        plans = []
        for service in self.services:
            try:
                plans.append(getattr(service, operation)())
            except Exception as exc:
                log.error("%r Exception: %s", service.user_config, exc)
        return plans
