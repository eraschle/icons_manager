"""What an operation reports after it ran, failures included.

The operations returned None, so a run that wrote everything and a run that
wrote nothing ended the same way: the failures went into the log and the
counts in that log were attempts rather than successes. These tests pin both
the reporting and the two bugs that fell out of adding it.
"""

import os
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from icon_manager.config.app import AppConfig
from icon_manager.config.user import UserConfig
from icon_manager.interfaces.actions import DeleteAction
from icon_manager.interfaces.path import FolderModel, IconSearchFolder, PathModel, SearchFolder
from icon_manager.plan import Change, Outcome, Result, result_report
from icon_manager.rules.manager import ExcludeManager
from icon_manager.services.app_service import IconsAppService
from tests.conftest import add_icon, make_tree


def entry(path: str, *, fails: bool = False, missing: bool = False) -> Mock:
    double = Mock(spec=PathModel)
    double.path = path
    double.exists.return_value = not missing
    double.is_file.return_value = True
    double.is_dir.return_value = False
    double.remove.side_effect = OSError("in use") if fails else None
    return double


class TestOneFailureDoesNotStopTheRest:
    """execute() caught nothing, so a locked file ended the whole deletion."""

    def test_the_entries_after_a_failure_are_still_attempted(self):
        entries = [entry("a"), entry("b", fails=True), entry("c")]
        action = DeleteAction("cfg", entries)

        action.execute()

        assert all(double.remove.called for double in entries)

    def test_the_same_is_true_concurrently(self):
        entries = [entry(name, fails=name == "b") for name in "abcd"]
        action = DeleteAction("cfg", entries)

        action.async_execute()

        assert all(double.remove.called for double in entries)

    def test_the_failure_is_reported_with_its_reason(self):
        action = DeleteAction("cfg", [entry("a"), entry("b", fails=True)])

        action.execute()
        result = action.result("Delete content")

        assert [change.path for change in result.failures()] == ["b"]
        assert "in use" in result.failures()[0].detail
        assert not result.succeeded()


class TestTheCountsAreSuccessesNotAttempts:
    """files and folders were appended to before the attempt, not after."""

    def test_a_failed_entry_is_not_counted_as_done(self):
        action = DeleteAction("cfg", [entry("a"), entry("b", fails=True), entry("c")])

        action.execute()

        assert len(action.files) == 2
        assert action.result().counts() == {Outcome.DONE: 2, Outcome.FAILED: 1}

    def test_an_entry_that_cannot_be_executed_is_skipped_not_failed(self):
        action = DeleteAction("cfg", [entry("a"), entry("gone", missing=True)])

        action.execute()
        result = action.result()

        assert result.counts() == {Outcome.DONE: 1, Outcome.SKIPPED: 1}
        assert result.succeeded(), "a skip is not a failure"

    def test_every_entry_appears_exactly_once(self):
        entries = [entry(name, fails=name == "b", missing=name == "c") for name in "abcd"]
        action = DeleteAction("cfg", entries)

        action.execute()

        assert [change.path for change in action.result().changes] == ["a", "b", "c", "d"]

    def test_the_change_kind_says_what_the_action_does(self):
        action = DeleteAction("cfg", [entry("a")])

        action.execute()

        assert {change.change for change in action.result().changes} == {Change.REMOVE}


class TestWhatTheOperationsReport:
    @pytest.fixture
    def service(self, library: Path, workspace: Path) -> IconsAppService:
        add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
        make_tree(workspace, ["docs/", "other/"])
        config = UserConfig(
            name="reporting",
            icons_path=SearchFolder(str(library)),
            search_folders=[IconSearchFolder(str(workspace), copy_icon=None)],
            code_folders=[],
            exclude_folders=[],
            before_or_after=[],
            copy_icon=False,
        )
        app = IconsAppService(AppConfig([config], ExcludeManager([]), []))
        app.setup()
        app.create_settings()
        app.setup_and_merge_user_service()
        return app

    def test_applying_reports_what_it_wrote(self, service: IconsAppService, workspace: Path):
        results = service.find_and_apply_matches()

        assert [result.config_name for result in results] == ["reporting"]
        done = [change.path for change in results[0].done()]
        assert done == [str(workspace / "docs")]
        assert results[0].succeeded()

    def test_deleting_reports_what_it_removed(self, service: IconsAppService, workspace: Path):
        service.find_and_apply_matches()
        service.find_existing_content()

        results = service.delete_icon_settings()

        removed = [change.path for change in results[0].done()]
        assert str(workspace / "docs" / "desktop.ini") in removed

    def test_the_library_operations_report_too(self, service: IconsAppService, library: Path):
        (library / "fresh.ico").write_bytes(b"\x00")
        service.create_settings()

        created = service.create_library_configs()

        assert [change.path for change in created[0].done()] == [str(library / "fresh.json")]

    def test_a_configuration_that_cannot_run_still_produces_a_result(self, tmp_path: Path):
        broken = UserConfig(
            name="broken",
            icons_path=SearchFolder(str(tmp_path / "gone")),
            search_folders=[IconSearchFolder(str(tmp_path / "also-gone"), copy_icon=None)],
            code_folders=[],
            exclude_folders=[],
            before_or_after=[],
            copy_icon=False,
        )
        app = IconsAppService(AppConfig([broken], ExcludeManager([]), []))
        app.setup()

        results = app.create_settings()

        # it used to vanish into a log line, leaving the caller with nothing
        assert [result.config_name for result in results] == ["broken"]
        assert not results[0].succeeded()


class TestTheReport:
    def test_it_lists_only_the_failures(self):
        action = DeleteAction("cfg", [entry("ok"), entry("bad", fails=True)])
        action.execute()

        report = result_report([action.result("Delete content")])

        assert "bad" in report
        assert "ok" not in report

    def test_the_counts_are_always_in_the_summary(self):
        action = DeleteAction("cfg", [entry("ok"), entry("bad", fails=True)])
        action.execute()

        report = result_report([action.result("Delete content")])

        assert report.startswith("[cfg] Delete content: 1 done, 1 failed")

    def test_everything_can_be_listed_when_asked(self):
        action = DeleteAction("cfg", [entry("ok"), entry("bad", fails=True)])
        action.execute()

        report = result_report([action.result("Delete content")], failures_only=False)

        assert "ok" in report and "bad" in report

    def test_an_empty_result_says_nothing_to_do(self):
        report = result_report([Result("Delete content", "cfg")])

        assert "nothing to do" in report


class TestTheExitCode:
    def test_a_failure_exits_non_zero(self):
        from icon_manager.__main__ import report_results

        action = DeleteAction("cfg", [entry("bad", fails=True)])
        action.execute()

        assert report_results([action.result()]) == 1

    def test_a_clean_run_exits_zero(self):
        from icon_manager.__main__ import report_results

        action = DeleteAction("cfg", [entry("ok")])
        action.execute()

        assert report_results([action.result()]) == 0

    def test_nothing_having_run_is_said_rather_than_printed_blank(self, capsys):
        from icon_manager.__main__ import report_results

        code = report_results([])

        assert code == 0
        assert "Nothing was done" in capsys.readouterr().out

    def test_a_skip_alone_exits_zero(self):
        from icon_manager.__main__ import report_results

        action = DeleteAction("cfg", [entry("gone", missing=True)])
        action.execute()

        assert report_results([action.result()]) == 0


class TestAgainstARealFilesystem:
    def test_a_folder_that_cannot_be_removed_is_reported_not_raised(self, tmp_path: Path):
        if os.getuid() == 0:
            pytest.skip("root may remove a file in a read-only folder")
        locked = tmp_path / "locked"
        locked.mkdir()
        victim = locked / "file.txt"
        victim.touch()
        locked.chmod(0o500)
        try:
            action = DeleteAction("cfg", [FolderModel(str(victim))])

            action.execute()

            assert [change.outcome for change in action.result().changes] == [Outcome.FAILED]
        finally:
            locked.chmod(0o700)


class TestAFailureBelowTheAction:
    """Every step of applying an icon used to log its own OSError and carry
    on, so write() returned normally and the folder was counted as done
    while nothing had been written. These pin the reporting down."""

    def service(self, user_config: UserConfig, library: Path, workspace: Path):
        from tests.test_apply_icons_behaviour import build_service

        add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
        make_tree(workspace, ["docs/", "music/"])
        return build_service(user_config)

    def test_a_failed_write_is_reported_as_failed(self, user_config: UserConfig, library: Path, workspace: Path):
        service = self.service(user_config, library, workspace)

        with patch(
            "icon_manager.data.ini_source.TextLineSource.write",
            side_effect=OSError("the file is used by another process"),
        ):
            result = service.find_and_apply_matches()

        assert list(workspace.rglob("desktop.ini")) == []
        assert result.counts() == {Outcome.FAILED: 1}

    def test_the_failure_names_the_step(self, user_config: UserConfig, library: Path, workspace: Path):
        service = self.service(user_config, library, workspace)

        with patch("icon_manager.data.ini_source.TextLineSource.write", side_effect=OSError("locked")):
            result = service.find_and_apply_matches()

        detail = result.changes[0].detail
        assert "write desktop.ini" in detail
        assert "locked" in detail

    def test_every_step_still_runs_when_one_fails(self, user_config: UserConfig, library: Path, workspace: Path):
        """A folder whose attribute cannot be set must still get its
        desktop.ini - the collecting is what keeps that true."""
        service = self.service(user_config, library, workspace)

        with patch(
            "icon_manager.interfaces.path.PathModel.set_read_only",
            side_effect=OSError("attribute refused"),
        ):
            result = service.find_and_apply_matches()

        assert [ini.parent.name for ini in workspace.rglob("desktop.ini")] == ["docs"]
        assert result.counts() == {Outcome.FAILED: 1}
        assert "attribute refused" in result.changes[0].detail

    def test_several_failures_are_reported_together(self, user_config: UserConfig, library: Path, workspace: Path):
        service = self.service(user_config, library, workspace)

        with (
            patch("icon_manager.data.ini_source.TextLineSource.write", side_effect=OSError("locked")),
            patch("icon_manager.interfaces.path.PathModel.set_read_only", side_effect=OSError("refused")),
        ):
            result = service.find_and_apply_matches()

        detail = result.changes[0].detail
        assert "2 step(s) failed" in detail
        assert "locked" in detail
        assert "refused" in detail

    def test_a_folder_that_failed_is_not_counted_as_written(
        self, user_config: UserConfig, library: Path, workspace: Path
    ):
        """The counts answer 'how many folders have their icon', which was
        the whole point of counting successes rather than attempts."""
        make_tree(workspace, ["docs/", "notes/"])
        add_icon(library, "notes", name={"rules": [{"equals": ["notes"]}]})
        service = self.service(user_config, library, workspace)
        calls: list[str] = []

        def fail_for_docs(file, lines):
            calls.append(file.path)
            if "docs" in file.path:
                raise OSError("locked")
            Path(file.path).write_text("\n".join(lines), encoding="utf-8")

        with patch("icon_manager.data.ini_source.TextLineSource.write", side_effect=fail_for_docs):
            result = service.find_and_apply_matches()

        assert len(calls) == 2
        assert result.counts() == {Outcome.DONE: 1, Outcome.FAILED: 1}
        assert [change.path for change in result.failures()] == [str(workspace / "docs")]

    def test_a_failed_delete_is_reported(self, tmp_path: Path):
        """PathModel.remove swallowed its OSError too, so a delete that did
        not happen was still counted. The chmod test above covers the real
        thing but cannot run as root."""
        victim = tmp_path / "file.txt"
        victim.touch()
        action = DeleteAction("cfg", [FolderModel(str(victim))])

        with patch("icon_manager.interfaces.path.os.remove", side_effect=OSError("in use")):
            action.execute()

        assert victim.exists()
        assert [change.outcome for change in action.result().changes] == [Outcome.FAILED]
        assert "in use" in action.result().changes[0].detail

    def test_a_failed_archive_is_reported(self, user_config: UserConfig, library: Path):
        """archive_file copies and then removes; if the remove fails the icon
        exists twice, which the result has to say."""
        from tests.test_library_behaviour import read_library

        add_icon(library, "unused", name={"rules": []})

        with patch("icon_manager.interfaces.path.os.remove", side_effect=OSError("in use")):
            result = read_library(user_config).archive_library()

        assert any(change.outcome is Outcome.FAILED for change in result.changes)
        assert all("in use" in change.detail for change in result.failures())
