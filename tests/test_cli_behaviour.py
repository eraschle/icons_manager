"""Which command line options trigger which operations.

The dispatch used to call three methods that no longer existed
(async_find_existing_content, async_delete_icon_settings,
async_find_and_apply_matches), so --content failed with an AttributeError.
A spec'd double catches that: a call to a method IconsAppService does not
have raises here.
"""

from pathlib import Path
from unittest.mock import Mock

import pytest

from icon_manager.__main__ import get_namespace_from_args, run
from icon_manager.services.app_service import IconsAppService


def called(service: Mock) -> list[str]:
    """The service methods ``run`` invoked, in order."""
    return [name for name, _, _ in service.mock_calls]


@pytest.fixture
def service() -> Mock:
    """A stand-in whose operations return results, as the real ones do.

    Every operation returns a list of Result now, and run() collects them,
    so a bare Mock would hand back something uniterable.
    """
    double = Mock(spec=IconsAppService)
    for name in dir(IconsAppService):
        if not name.startswith("_") and callable(getattr(IconsAppService, name, None)):
            getattr(double, name).return_value = []
    return double


def dispatch(service: Mock, *argv: str) -> list[str]:
    run(service, get_namespace_from_args(list(argv)))
    return called(service)


class TestAlwaysDoneFirst:
    def test_the_library_is_read_before_any_option(self, service: Mock):
        calls = dispatch(service, "--library", "--create")

        assert calls[:2] == ["setup", "create_settings"]

    def test_without_a_scope_nothing_but_the_setup_runs(self, service: Mock):
        assert dispatch(service) == ["setup", "create_settings"]


class TestLibraryOptions:
    @pytest.mark.parametrize(
        ("option", "expected"),
        [
            ("--create", "create_library_configs"),
            ("--update", "update_library_configs"),
            ("--delete", "delete_library_configs"),
            ("--archive", "archive_icons_and_configs"),
        ],
    )
    def test_each_option_runs_its_operation(self, service: Mock, option: str, expected: str):
        assert dispatch(service, "--library", option)[2:] == [expected]

    def test_create_and_update_both_run(self, service: Mock):
        # --create used to be unreachable whenever --update was given
        calls = dispatch(service, "--library", "--create", "--update")

        assert calls[2:] == ["create_library_configs", "update_library_configs"]

    def test_content_operations_are_not_touched(self, service: Mock):
        calls = dispatch(service, "--library", "--create")

        assert "find_and_apply_matches" not in calls
        assert "setup_and_merge_user_service" not in calls


class TestContentOptions:
    def test_create_applies_the_matches(self, service: Mock):
        calls = dispatch(service, "--content", "--create")

        assert calls[2:] == ["setup_and_merge_user_service", "find_and_apply_matches"]

    def test_delete_catalogs_the_existing_content_first(self, service: Mock):
        calls = dispatch(service, "--content", "--delete")

        assert calls[2:] == [
            "setup_and_merge_user_service",
            "find_existing_content",
            "delete_icon_settings",
        ]

    def test_re_create_catalogs_the_existing_content_first(self, service: Mock):
        calls = dispatch(service, "--content", "--re-create")

        assert calls[2:] == [
            "setup_and_merge_user_service",
            "find_existing_content",
            "re_apply_matched_icons",
        ]

    def test_the_existing_content_is_only_catalogued_once(self, service: Mock):
        calls = dispatch(service, "--content", "--delete", "--re-create")

        assert calls.count("find_existing_content") == 1

    def test_library_operations_are_not_touched(self, service: Mock):
        calls = dispatch(service, "--content", "--delete")

        assert "delete_library_configs" not in calls


class TestScopesAreExclusive:
    def test_library_wins_when_both_are_given(self, service: Mock):
        calls = dispatch(service, "--library", "--content", "--create")

        assert calls[2:] == ["create_library_configs"]


class TestShortOptions:
    @pytest.mark.parametrize(
        ("argv", "expected"),
        [
            (("-l", "-a"), "create_library_configs"),
            (("-l", "-u"), "update_library_configs"),
            (("-l", "-v"), "archive_icons_and_configs"),
            (("-c", "-a"), "find_and_apply_matches"),
            (("-c", "-r"), "re_apply_matched_icons"),
        ],
    )
    def test_the_short_form_dispatches_like_the_long_one(self, service: Mock, argv, expected: str):
        assert expected in dispatch(service, *argv)


class TestTheCheckOption:
    """--check reports and exits; it never touches the service."""

    def test_it_does_not_build_a_service(self, service: Mock, monkeypatch):
        # get_service() creates templates and would ask for paths, so --check
        # has to return before it
        import icon_manager.__main__ as entry

        monkeypatch.setattr(entry, "get_service", lambda: pytest.fail("--check must not build a service"))
        monkeypatch.setattr(entry, "run_check", lambda: 0)

        assert entry.main(["--check"]) == 0
        assert called(service) == []

    def test_a_missing_app_config_is_reported_as_a_problem(self, tmp_path: Path, monkeypatch, capsys):
        import icon_manager.__main__ as entry
        from icon_manager.interfaces.path import ConfigFile

        missing = ConfigFile(str(tmp_path / "app_config.config"))
        monkeypatch.setattr(entry.AppConfigFactory, "app_config_file", classmethod(lambda cls, *a: missing))

        code = entry.run_check()

        assert code == 1
        assert "does not exist" in capsys.readouterr().out

    def test_a_sound_configuration_exits_zero(
        self, tmp_path: Path, library: Path, workspace: Path, monkeypatch, capsys
    ):
        import icon_manager.__main__ as entry
        from icon_manager.interfaces.path import ConfigFile
        from tests.conftest import add_icon, write_json

        configs = tmp_path / "configs"
        add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
        write_json(
            configs / "me.config",
            {"config": {"icons_path": str(library), "search_folders": [{"path": str(workspace)}]}},
        )
        app_file = write_json(configs / "app_config.config", {"user_configs": str(configs)})
        monkeypatch.setattr(
            entry.AppConfigFactory, "app_config_file", classmethod(lambda cls, *a: ConfigFile(str(app_file)))
        )

        code = entry.run_check()

        assert code == 0
        assert "No problems found" in capsys.readouterr().out

    def test_an_error_exits_non_zero_and_a_warning_does_not(
        self, tmp_path: Path, library: Path, workspace: Path, monkeypatch
    ):
        import icon_manager.__main__ as entry
        from icon_manager.interfaces.path import ConfigFile
        from tests.conftest import write_json

        configs = tmp_path / "configs"
        write_json(
            configs / "me.config",
            {"config": {"icons_path": str(library), "search_folders": [{"path": str(workspace)}]}},
        )
        app_file = write_json(configs / "app_config.config", {"user_configs": str(configs)})
        monkeypatch.setattr(
            entry.AppConfigFactory, "app_config_file", classmethod(lambda cls, *a: ConfigFile(str(app_file)))
        )

        # a bare string value is a warning: reported, but the run would work
        (library / "warn.ico").write_bytes(b"\x00")
        write_json(library / "warn.json", {"config": {"name": {"rules": [{"equals": "docs"}]}}})
        assert entry.run_check() == 0

        # an unknown operator is an error
        write_json(
            library / "warn.json",
            {"config": {"name": {"rules": [{"equals": ["docs"], "operator": "nope"}]}}},
        )
        assert entry.run_check() == 1

    def test_it_writes_nothing(self, tmp_path: Path, library: Path, workspace: Path, monkeypatch):
        import icon_manager.__main__ as entry
        from icon_manager.interfaces.path import ConfigFile
        from tests.conftest import add_icon, write_json

        configs = tmp_path / "configs"
        add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
        write_json(
            configs / "me.config",
            {"config": {"icons_path": str(library), "search_folders": [{"path": str(workspace)}]}},
        )
        app_file = write_json(configs / "app_config.config", {"user_configs": str(configs)})
        monkeypatch.setattr(
            entry.AppConfigFactory, "app_config_file", classmethod(lambda cls, *a: ConfigFile(str(app_file)))
        )
        before = {path: path.read_bytes() for path in sorted(tmp_path.rglob("*")) if path.is_file()}

        entry.run_check()

        after = {path: path.read_bytes() for path in sorted(tmp_path.rglob("*")) if path.is_file()}
        assert after == before, "a check must leave everything as it found it"


class TestEveryWritingOptionHasAPreview:
    """A dry run that silently skipped an option would be a trap."""

    def test_the_tables_cover_every_writing_option(self):
        import icon_manager.__main__ as entry

        covered = {option for option, _, _ in entry.LIBRARY_OPERATIONS} | {
            option for option, _, _ in entry.CONTENT_OPERATIONS
        }

        assert covered == {"create", "update", "delete", "archive", "re_create"}

    @pytest.mark.parametrize("table", ["LIBRARY_OPERATIONS", "CONTENT_OPERATIONS"])
    def test_both_the_operation_and_its_preview_exist(self, table: str):
        import icon_manager.__main__ as entry
        from icon_manager.services.app_service import IconsAppService
        from icon_manager.services.config_service import ConfigService

        for option, operation, preview in getattr(entry, table):
            assert hasattr(IconsAppService, operation), f"{option}: no {operation} to run"
            assert hasattr(ConfigService, preview), f"{option}: no {preview} to preview it"

    def test_a_dry_run_calls_no_writing_operation(self, service: Mock):
        import icon_manager.__main__ as entry

        writing = {operation for _, operation, _ in entry.CONTENT_OPERATIONS}
        service.plan_for_each.return_value = []

        entry.run(service, get_namespace_from_args(["--content", "--create", "--delete", "--dry-run"]))

        assert not writing & set(called(service))

    def test_a_dry_run_previews_every_option_it_was_given(self, service: Mock):
        import icon_manager.__main__ as entry

        service.plan_for_each.return_value = []

        entry.run(service, get_namespace_from_args(["--library", "--create", "--delete", "--dry-run"]))

        previewed = [call.args[0] for call in service.plan_for_each.call_args_list]
        assert previewed == ["plan_create_icon_configs", "plan_delete_icon_configs"]

    def test_without_dry_run_the_operations_run_as_before(self, service: Mock):
        import icon_manager.__main__ as entry

        entry.run(service, get_namespace_from_args(["--library", "--create", "--update"]))

        assert called(service)[2:] == ["create_library_configs", "update_library_configs"]
