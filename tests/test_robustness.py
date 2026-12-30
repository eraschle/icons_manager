"""What a real Windows disk contains and a tidy fixture does not.

Foreign encodings, unreadable folders, links, look-alike names, a library
inside a search folder: each class covers one way a run used to go wrong
there, together with the neighbouring case that has to keep working.
"""

import os
from pathlib import Path

import pytest

from icon_manager.config.app import AppConfig, AppConfigFactory
from icon_manager.config.user import UserConfig
from icon_manager.interfaces.path import IconSearchFolder, JsonFile, SearchFolder
from icon_manager.library.models import LibraryIconFile
from icon_manager.plan import Change, Outcome, Result
from icon_manager.rules.manager import ExcludeManager
from icon_manager.services.app_service import IconsAppService
from icon_manager.validation.configs import validate_library
from tests.conftest import add_icon, make_tree, rule_manager, write_json

DOCS = {"rules": [{"equals": ["docs"]}]}


def config_for(library: Path, *folders: IconSearchFolder, copy_icon: bool = True) -> UserConfig:
    return UserConfig(
        name="me",
        icons_path=SearchFolder(str(library)),
        search_folders=list(folders),
        code_folders=[],
        exclude_folders=[],
        before_or_after=[],
        copy_icon=copy_icon,
    )


def service_for(config: UserConfig) -> IconsAppService:
    service = IconsAppService(AppConfig([config], ExcludeManager([]), []))
    service.setup()
    service.create_settings()
    service.setup_and_merge_user_service()
    return service


def service_on(library: Path, workspace: Path) -> IconsAppService:
    return service_for(config_for(library, IconSearchFolder(str(workspace), None)))


def folders_with_icon(root: Path) -> set[str]:
    return {ini.parent.relative_to(root).as_posix() for ini in root.rglob("desktop.ini")}


class TestDesktopIniEncodings:
    """Windows writes desktop.ini in the ANSI code page or as UTF-16."""

    @pytest.mark.parametrize("encoding", ["utf-16", "cp1252", "utf-8-sig"])
    @pytest.mark.parametrize("operation", ["find_and_apply_matches", "delete_icon_settings", "re_apply_matched_icons"])
    def test_a_foreign_file_does_not_stop_the_run(self, library: Path, workspace: Path, encoding: str, operation: str):
        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["a/docs/", "b/docs/"])
        foreign = "[LocalizedFileNames]\r\nBüro.lnk=Büro\r\n".encode(encoding)
        (workspace / "a/docs/desktop.ini").write_bytes(foreign)
        service = service_on(library, workspace)
        service.find_and_apply_matches()
        assert (workspace / "b/docs/desktop.ini").exists()

        service.find_existing_content()
        results = getattr(service, operation)()

        assert all(result.succeeded() for result in results), results
        assert (workspace / "a/docs/desktop.ini").read_bytes() == foreign
        assert (workspace / "b/docs/desktop.ini").exists() is (operation != "delete_icon_settings")

    def test_an_icon_with_an_umlaut_is_written_so_that_windows_can_read_it(self, library: Path, workspace: Path):
        """Without a byte order mark Windows reads the ANSI code page."""
        add_icon(library, "Büro", name=DOCS)
        make_tree(workspace, ["docs/"])

        service_on(library, workspace).find_and_apply_matches()

        raw = (workspace / "docs/desktop.ini").read_bytes()
        assert raw.startswith(b"\xff\xfe")
        assert "Büro.ico" in raw.decode("utf-16")

    def test_a_plain_name_stays_a_plain_file(self, library: Path, workspace: Path):
        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["docs/"])

        service_on(library, workspace).find_and_apply_matches()

        assert (workspace / "docs/desktop.ini").read_bytes().isascii()

    def test_our_own_umlaut_file_is_recognised_again(self, library: Path, workspace: Path):
        add_icon(library, "Büro", name=DOCS)
        make_tree(workspace, ["docs/"])
        service = service_on(library, workspace)
        service.find_and_apply_matches()

        service.find_existing_content()
        service.delete_icon_settings()

        assert folders_with_icon(workspace) == set()


class TestDeletingOnlyWhatWasCopied:
    def test_the_library_survives_when_it_lies_inside_a_search_folder(self, workspace: Path):
        library = workspace / "Icons"
        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["docs/"])
        service = service_on(library, workspace)
        service.find_and_apply_matches()

        service.find_existing_content()
        service.delete_icon_settings()

        assert (library / "docs.ico").exists()
        assert not (workspace / "docs/__icon__").exists()

    def test_the_preview_names_only_what_would_go(self, workspace: Path):
        library = workspace / "Icons"
        add_icon(library, "docs", name=DOCS)
        service = service_on(library, workspace)

        service.find_existing_content()

        assert [change.path for plan in service.plan_for_each("plan_delete_content") for change in plan.changes] == []


class TestFoldersThatCannotBeRead:
    @pytest.fixture
    def locked(self, workspace: Path, monkeypatch) -> Path:
        """Like "System Volume Information": listed, but not readable."""
        make_tree(workspace, ["a/locked/", "a/docs/", "b/docs/"])
        path, scandir = str(workspace / "a/locked"), os.scandir

        def guarded(target):
            if str(target) == path:
                raise PermissionError(13, "Access is denied", path)
            return scandir(target)

        monkeypatch.setattr(os, "scandir", guarded)
        return workspace

    def test_only_that_folder_is_left_out(self, library: Path, locked: Path):
        add_icon(library, "docs", name=DOCS)

        service_on(library, locked).find_and_apply_matches()

        assert folders_with_icon(locked) == {"a/docs", "b/docs"}

    def test_deleting_still_finds_everything_else(self, library: Path, locked: Path):
        add_icon(library, "docs", name=DOCS)
        service = service_on(library, locked)
        service.find_and_apply_matches()

        service.find_existing_content()
        service.delete_icon_settings()

        assert folders_with_icon(locked) == set()

    def test_a_link_back_to_the_parent_ends(self, library: Path, workspace: Path):
        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["docs/"])
        (workspace / "docs/loop").symlink_to(workspace, target_is_directory=True)
        service = service_on(library, workspace)
        service.find_and_apply_matches()

        service.find_existing_content()
        results = service.delete_icon_settings()

        assert all(result.succeeded() for result in results), results
        assert folders_with_icon(workspace) == set()


class TestSimilarPaths:
    def test_a_search_folder_does_not_claim_its_neighbour(self, library: Path, tmp_path: Path):
        add_icon(library, "docs", name=DOCS)
        make_tree(tmp_path, ["ws/docs/", "ws2/docs/"])
        first = IconSearchFolder(str(tmp_path / "ws"), copy_icon=False)
        second = IconSearchFolder(str(tmp_path / "ws2"), copy_icon=True)

        service_for(config_for(library, first, second)).find_and_apply_matches()

        assert not (tmp_path / "ws/docs/__icon__").exists()
        assert (tmp_path / "ws2/docs/__icon__/docs.ico").exists()

    def test_a_config_belongs_to_its_icon_even_if_the_folder_shares_its_name(self, tmp_path: Path):
        icon = LibraryIconFile(str(tmp_path / "docs.ico/docs.ico"))

        assert icon.get_config().path == str(tmp_path / "docs.ico/docs.json")

    def test_only_the_extension_is_cut_off_a_name(self):
        assert JsonFile("/x/my.json.backup.json").name_wo_extension == "my.json.backup"


class TestLibrarySubfolders:
    def test_archiving_twice_changes_nothing_the_second_time(self, library: Path, workspace: Path):
        add_icon(library / "sub", "unused")
        service_on(library, workspace).archive_icons_and_configs()
        archived = sorted(library.rglob("*"))

        service_on(library, workspace).archive_icons_and_configs()

        assert sorted(library.rglob("*")) == archived
        assert (library / "sub/__archive__/unused.ico").exists()

    def test_check_looks_into_them_but_not_into_the_archive(self, library: Path):
        add_icon(library / "sub", "broken", name={"rules": [{"no_such_rule": ["x"]}]})
        add_icon(library / "__archive__", "old", name={"rules": [{"no_such_rule": ["x"]}]})

        assert [problem.file for problem in validate_library(library)] == ["broken.json"]


class TestContainsFile:
    @pytest.mark.parametrize(("file", "matches"), [("main.c", True), ("MAIN.C", True), ("letter.doc", False)])
    def test_the_extension_is_compared_as_a_whole(self, library: Path, workspace: Path, file: str, matches: bool):
        add_icon(library, "c", path={"rules": [{"contains_file": ["*.c"]}]})
        make_tree(workspace, [f"code/{file}"])

        service_on(library, workspace).find_and_apply_matches()

        assert (workspace / "code/desktop.ini").exists() is matches

    def test_the_library_reads_upper_case_extensions(self, library: Path, workspace: Path):
        add_icon(library, "docs", name=DOCS)
        (library / "docs.ico").rename(library / "docs.ICO")
        make_tree(workspace, ["docs/"])

        service_on(library, workspace).find_and_apply_matches()

        assert (workspace / "docs/desktop.ini").exists()

    def test_the_rule_object_is_untouched_by_matching(self, library: Path):
        assert rule_manager(library, "c", path={"rules": [{"contains_file": ["*.c"]}]}).required_depth() == 1


class TestFailuresAreReported:
    def test_a_broken_rule_config_shows_up_in_the_results(self, library: Path, workspace: Path):
        add_icon(library, "docs", name=DOCS)
        (library / "docs.json").write_text("{ not json")
        service = IconsAppService(AppConfig([config_for(library)], ExcludeManager([]), []))
        service.setup()

        (result,) = service.create_settings()

        assert result.failures()[0].outcome is Outcome.FAILED
        assert "docs.json" in result.failures()[0].detail

    def test_a_preview_that_fails_says_so(self, library: Path, workspace: Path, monkeypatch):
        service = service_on(library, workspace)
        monkeypatch.setattr(service.services[0], "plan_apply_matches", lambda: 1 / 0)

        (plan,) = service.plan_for_each("plan_apply_matches")

        assert [(change.change, change.detail) for change in plan.changes] == [(Change.SKIP, "division by zero")]

    def test_deleting_counts_what_it_deleted(self, library: Path, workspace: Path, caplog):
        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["docs/"])
        service = service_on(library, workspace)
        service.find_and_apply_matches()
        service.find_existing_content()
        action = service.services[0].desktop.delete_content()

        assert len(action.files) == 1

    def test_a_dry_run_does_not_log_a_deletion(self, library: Path, workspace: Path, caplog):
        caplog.set_level("INFO")
        service = service_on(library, workspace)

        service.plan_for_each("plan_delete_content")

        assert "Deleted" not in caplog.text


class TestDeletingCanBeStopped:
    def test_a_cancelled_deletion_leaves_the_files(self, library: Path, workspace: Path):
        from icon_manager.interfaces.progress import CancelToken, NoProgress

        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["docs/"])
        service = service_on(library, workspace)
        service.find_and_apply_matches()
        service.find_existing_content()
        cancel = CancelToken()
        service.reporting_to(NoProgress(), cancel)
        cancel.cancel()

        # straight to the configuration: the fan-out above it would not even start
        result = service.services[0].delete_content()

        assert isinstance(result, Result)
        assert folders_with_icon(workspace) == {"docs"}


class TestReadingTheLibraryAgain:
    def test_a_config_deleted_meanwhile_is_forgotten(self, library: Path, workspace: Path):
        add_icon(library, "docs", name=DOCS)
        make_tree(workspace, ["docs/"])
        service = service_on(library, workspace)
        (library / "docs.json").unlink()

        service.create_settings()
        service.find_and_apply_matches()

        assert folders_with_icon(workspace) == set()


class TestTheConfigurationFolder:
    def test_without_appdata_it_is_the_users_config_folder(self, tmp_path: Path, monkeypatch):
        monkeypatch.delenv("APPDATA", raising=False)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
        monkeypatch.chdir(tmp_path)

        path = AppConfigFactory.app_config_path()

        assert Path(path).parent == tmp_path / "config/Icon-Manager"
        assert not list(tmp_path.glob("%*"))


class TestContainsFolder:
    @pytest.mark.parametrize(("case_sensitive", "matches"), [(False, True), (True, False)])
    def test_the_case_of_the_name_counts_only_when_asked(
        self, library: Path, workspace: Path, case_sensitive: bool, matches: bool
    ):
        rule = {"contains_folder": ["Pläne"], "case_sensitive": case_sensitive}
        add_icon(library, "project", path={"rules": [rule]})
        make_tree(workspace, ["house/PLÄNE/"])

        service_on(library, workspace).find_and_apply_matches()

        assert (workspace / "house/desktop.ini").exists() is matches


class TestConfigurationFilesFromAnEditor:
    def test_a_byte_order_mark_is_accepted(self, library: Path, workspace: Path):
        add_icon(library, "docs", name=DOCS)
        config = library / "docs.json"
        config.write_text(config.read_text(), encoding="utf-8-sig")
        make_tree(workspace, ["docs/"])

        service_on(library, workspace).find_and_apply_matches()

        assert validate_library(library) == []
        assert (workspace / "docs/desktop.ini").exists()

    def test_a_file_that_is_not_utf_8_is_a_problem_not_a_crash(self, library: Path):
        add_icon(library, "docs", name=DOCS)
        (library / "docs.json").write_bytes('{"config": {"name": "Büro"}}'.encode("cp1252"))

        (problem,) = validate_library(library)

        assert problem.file == "docs.json"
        assert "UTF-8" in problem.message


class TestTheFirstConfiguration:
    def test_the_named_template_is_found_again(self, tmp_path: Path):
        from icon_manager.data.json_source import JsonSource
        from icon_manager.interfaces.path import ConfigFile
        from icon_manager.interfaces.prompt import ScriptedPrompt
        from icon_manager.rules.factory.manager import ExcludeManagerFactory

        configs = tmp_path / "configs"
        configs.mkdir()
        prompt = ScriptedPrompt(str(configs), False, "mine")
        factory = AppConfigFactory(JsonSource(), ExcludeManagerFactory(), prompt)
        app_file = ConfigFile(str(tmp_path / "new/app_config.config"))
        write_json(Path(app_file.path), {"user_configs": ""})

        with pytest.raises(ValueError, match="No search folders.*mine.config"):
            factory.create(app_file)

        assert (configs / "mine.config").exists()
