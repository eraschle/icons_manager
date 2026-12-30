"""Reporting how far a run got, and stopping it part-way.

A cancelled run returns what it managed rather than raising: half of several
thousand folders is a result worth having, and a user interface has to be
able to show it. These tests check that the stop actually takes effect where
the time is spent - inside the crawl and inside the writing - and not only
between operations.
"""

from pathlib import Path
from unittest.mock import Mock

from icon_manager.config.app import AppConfig
from icon_manager.config.user import UserConfig
from icon_manager.crawler.crawler import crawl_search_folders
from icon_manager.crawler.options import FilterOptions
from icon_manager.interfaces.actions import DeleteAction
from icon_manager.interfaces.path import IconSearchFolder, PathModel, SearchFolder
from icon_manager.interfaces.progress import (
    CancelToken,
    CountingProgress,
    LoggingProgress,
    NeverCancelled,
    NoProgress,
)
from icon_manager.plan import Outcome
from icon_manager.rules.manager import ExcludeManager
from icon_manager.services.app_service import IconsAppService
from tests.conftest import add_icon, make_tree


class RecordingProgress:
    """A sink that remembers every call, so a test can read the sequence."""

    def __init__(self) -> None:
        self.started: list[tuple[str, int | None]] = []
        self.advanced: list[str] = []
        self.finished = 0

    def start(self, operation: str, total: int | None = None) -> None:
        self.started.append((operation, total))

    def advance(self, done: int = 1, detail: str = "") -> None:
        self.advanced.append(detail)

    def finish(self) -> None:
        self.finished += 1


class CancelAfter(CancelToken):
    """Cancels once ``after`` entries have actually been handled.

    Driven by the entries rather than by how often it is asked: the action
    checks once in its loop and once inside action_execute, so counting
    queries would make the number an artefact of the implementation.
    """

    def __init__(self, after: int) -> None:
        super().__init__()
        self.after = after
        self.handled = 0

    def handled_one(self) -> None:
        self.handled += 1
        if self.handled >= self.after:
            self.cancel()


def entry(path: str, *, fails: bool = False) -> Mock:
    double = Mock(spec=PathModel)
    double.path = path
    double.exists.return_value = True
    double.is_file.return_value = True
    double.is_dir.return_value = False
    double.remove.side_effect = OSError("in use") if fails else None
    return double


class TestProgressFromAnAction:
    def test_it_starts_with_the_number_of_entries(self):
        progress = RecordingProgress()
        action = DeleteAction("cfg", [entry("a"), entry("b")])

        action.reporting_to(progress, NeverCancelled()).execute()

        assert progress.started == [("Deleted", 2)]
        assert progress.finished == 1

    def test_it_advances_once_per_entry(self):
        progress = RecordingProgress()
        action = DeleteAction("cfg", [entry("a"), entry("b"), entry("c")])

        action.reporting_to(progress, NeverCancelled()).execute()

        assert progress.advanced == ["a", "b", "c"]

    def test_a_failure_still_advances(self):
        progress = RecordingProgress()
        action = DeleteAction("cfg", [entry("a"), entry("b", fails=True)])

        action.reporting_to(progress, NeverCancelled()).execute()

        assert progress.advanced == ["a", "b"]

    def test_the_concurrent_path_reports_too(self):
        progress = RecordingProgress()
        action = DeleteAction("cfg", [entry(name) for name in "abcd"])

        action.reporting_to(progress, NeverCancelled()).async_execute()

        assert progress.started == [("Deleted", 4)]
        assert sorted(progress.advanced) == ["a", "b", "c", "d"]
        assert progress.finished == 1

    def test_reporting_is_optional(self):
        action = DeleteAction("cfg", [entry("a")])

        action.execute()

        assert action.result().counts() == {Outcome.DONE: 1}


class TestCancellingAnAction:
    def test_the_entries_after_the_stop_are_not_touched(self):
        entries = [entry(name) for name in "abcde"]
        token = CancelAfter(2)
        progress = RecordingProgress()
        progress.advance = lambda done=1, detail="": token.handled_one()  # type: ignore[method-assign]
        action = DeleteAction("cfg", entries)

        action.reporting_to(progress, token).execute()

        touched = [double.remove.called for double in entries].count(True)
        assert touched == 2
        assert touched < len(entries)

    def test_what_it_managed_is_still_reported(self):
        token = CancelAfter(2)
        progress = RecordingProgress()
        progress.advance = lambda done=1, detail="": token.handled_one()  # type: ignore[method-assign]
        action = DeleteAction("cfg", [entry(name) for name in "abcde"])

        action.reporting_to(progress, token).execute()
        result = action.result()

        assert result.counts() == {Outcome.DONE: 2}
        assert action.was_cancelled()

    def test_nothing_is_touched_when_it_is_cancelled_up_front(self):
        entries = [entry(name) for name in "abc"]
        action = DeleteAction("cfg", entries)
        token = CancelToken()
        token.cancel()

        action.reporting_to(NoProgress(), token).execute()

        assert not any(double.remove.called for double in entries)
        assert action.result().changes == []


class TestCancellingTheCrawl:
    """The crawl is the long phase before anything is written."""

    def test_a_cancelled_crawl_reads_only_what_it_started(self, workspace: Path):
        make_tree(workspace, [f"folder{n}/sub/deep/" for n in range(10)])
        token = CancelToken()
        token.cancel()
        options = FilterOptions(ExcludeManager([]), cancellation=token)

        crawled = crawl_search_folders("test", [IconSearchFolder(str(workspace), copy_icon=False)], options)

        assert crawled == []

    def test_an_uncancelled_crawl_is_unaffected(self, workspace: Path):
        make_tree(workspace, ["a/b/", "c/"])
        options = FilterOptions(ExcludeManager([]))

        crawled = crawl_search_folders("test", [IconSearchFolder(str(workspace), copy_icon=False)], options)

        assert [folder.name for folder in crawled] == ["workspace"]

    def test_it_stops_part_way_through_the_children(self, workspace: Path):
        make_tree(workspace, [f"folder{n}/" for n in range(20)])
        token = CancelToken()

        class StopAfterTheRoot(CancelToken):
            """Lets the root through, then stops."""

            def __init__(self) -> None:
                super().__init__()
                self.asked = 0

            def is_cancelled(self) -> bool:
                self.asked += 1
                return self.asked > 3

        options = FilterOptions(ExcludeManager([]), cancellation=StopAfterTheRoot())

        crawled = crawl_search_folders("test", [IconSearchFolder(str(workspace), copy_icon=False)], options)

        assert crawled, "the root itself was reached"
        assert len(crawled[0].folders) < 20, "it did not walk every child"
        assert token.is_cancelled() is False


class TestCancellingAWholeRun:
    def test_a_stopped_run_writes_nothing_further(self, library: Path, workspace: Path):
        add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
        make_tree(workspace, [f"docs{n}/docs/" for n in range(8)])
        config = UserConfig(
            name="stopping",
            icons_path=SearchFolder(str(library)),
            search_folders=[IconSearchFolder(str(workspace), copy_icon=None)],
            code_folders=[],
            exclude_folders=[],
            before_or_after=[],
            copy_icon=False,
        )
        service = IconsAppService(AppConfig([config], ExcludeManager([]), []))
        token = CancelToken()
        token.cancel()
        service.reporting_to(NoProgress(), token)
        service.setup()
        service.create_settings()
        service.setup_and_merge_user_service()

        service.find_and_apply_matches()

        assert list(workspace.rglob("desktop.ini")) == []


class TestLoggingProgress:
    def test_it_logs_every_nth_item(self):
        logger = Mock()
        progress = LoggingProgress(logger, every=3)

        progress.start("Writing", total=10)
        for _ in range(7):
            progress.advance()

        assert logger.info.call_count == 2

    def test_it_reports_the_total_when_it_knows_one(self):
        logger = Mock()
        progress = LoggingProgress(logger, every=1)

        progress.start("Writing", total=4)
        progress.advance()

        assert logger.info.call_args.args[1:] == ("Writing", 1, " of 4")

    def test_it_leaves_the_total_out_when_it_does_not(self):
        logger = Mock()
        progress = LoggingProgress(logger, every=1)

        progress.start("Crawling")
        progress.advance()

        assert logger.info.call_args.args[1:] == ("Crawling", 1, "")

    def test_finishing_short_of_the_total_says_how_far_it_got(self):
        logger = Mock()
        progress = LoggingProgress(logger, every=100)

        progress.start("Writing", total=50)
        progress.advance(done=20)
        progress.finish()

        assert logger.info.call_args.args[1:] == ("Writing", 20)


class TestTheCancelToken:
    def test_it_starts_uncancelled(self):
        assert CancelToken().is_cancelled() is False

    def test_cancelling_sticks(self):
        token = CancelToken()
        token.cancel()

        assert token.is_cancelled() is True
        assert token.is_cancelled() is True

    def test_the_default_never_cancels(self):
        assert NeverCancelled().is_cancelled() is False


class TestCountingAcrossConfigurations:
    """User configurations run at the same time and share one sink."""

    def test_a_second_start_adds_to_the_first(self):
        progress = CountingProgress()

        progress.start("Writing", total=3)
        progress.advance()
        progress.start("Writing", total=2)
        progress.advance()

        assert (progress.done, progress.total) == (2, 5)

    def test_the_next_operation_starts_at_zero(self):
        progress = CountingProgress()
        progress.start("Writing", total=1)
        progress.advance()
        progress.finish()

        progress.start("Deleting", total=4)

        assert (progress.operation, progress.done, progress.total) == ("Deleting", 0, 4)
