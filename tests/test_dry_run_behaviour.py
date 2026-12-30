"""A dry run writes nothing, and says exactly what a real run would do.

Two properties, and the second is the one that matters. A preview nobody can
trust is worse than none: it is what a user reads before several thousand
desktop.ini files are written. So every test here compares the preview
against what the same configuration actually does, rather than against a
hand-written expectation.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from icon_manager.config.app import AppConfig
from icon_manager.config.user import UserConfig
from icon_manager.interfaces.path import IconSearchFolder, SearchFolder
from icon_manager.plan import Change, Plan, plan_report
from icon_manager.rules.manager import ExcludeManager
from icon_manager.services.app_service import IconsAppService
from tests.conftest import add_icon, exclude_manager, make_tree


def config_for(library: Path, workspace: Path, *, copy_icon: bool = False, **kwargs) -> UserConfig:
    return UserConfig(
        name="dry",
        icons_path=SearchFolder(str(library)),
        search_folders=[IconSearchFolder(str(workspace), copy_icon=None)],
        code_folders=kwargs.get("code_folders", []),
        exclude_folders=kwargs.get("exclude_folders", []),
        before_or_after=[],
        copy_icon=copy_icon,
    )


def service_for(config: UserConfig, exclude: ExcludeManager | None = None) -> IconsAppService:
    service = IconsAppService(AppConfig([config], exclude or ExcludeManager([]), []))
    service.setup()
    service.create_settings()
    return service


def snapshot(root: Path) -> dict[Path, bytes]:
    """Every file under ``root`` with its contents."""
    return {path: path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def paths_of(plans: list[Plan], *changes: Change) -> set[str]:
    return {change.path for plan in plans for change in plan.changes if not changes or change.change in changes}


@pytest.fixture
def tree(library: Path, workspace: Path) -> Path:
    add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
    add_icon(library, "src", name={"rules": [{"equals": ["src"]}]})
    make_tree(workspace, ["docs/", "src/", "other/", "a/docs/"])
    return workspace


class TestADryRunWritesNothing:
    @pytest.mark.parametrize(
        ("preview", "prepare"),
        [
            ("plan_apply_matches", lambda s: None),
            ("plan_delete_content", lambda s: s.find_existing_content()),
            ("plan_re_apply_icons", lambda s: s.find_existing_content()),
            ("plan_create_icon_configs", lambda s: None),
            ("plan_update_icon_configs", lambda s: None),
            ("plan_delete_icon_configs", lambda s: None),
            ("plan_archive_library", lambda s: None),
        ],
    )
    def test_the_disk_is_untouched(self, tmp_path: Path, library: Path, tree: Path, preview: str, prepare: Callable):
        service = service_for(config_for(library, tree))
        service.setup_and_merge_user_service()
        prepare(service)
        before = snapshot(tmp_path)

        service.plan_for_each(preview)

        assert snapshot(tmp_path) == before

    def test_the_cli_dry_run_writes_nothing(self, tmp_path: Path, library: Path, tree: Path):
        from icon_manager.__main__ import get_namespace_from_args, run

        service = service_for(config_for(library, tree))
        before = snapshot(tmp_path)

        run(service, get_namespace_from_args(["--content", "--create", "--dry-run"]))

        assert snapshot(tmp_path) == before


class TestThePreviewMatchesTheRealRun:
    def test_the_folders_it_names_are_the_folders_that_get_an_icon(self, library: Path, tree: Path):
        planned = service_for(config_for(library, tree))
        planned.setup_and_merge_user_service()
        plans = planned.plan_for_each("plan_apply_matches")

        applied = service_for(config_for(library, tree))
        applied.setup_and_merge_user_service()
        applied.find_and_apply_matches()

        written = {str(ini.parent) for ini in tree.rglob("desktop.ini")}
        assert paths_of(plans, Change.ICON) == written

    def test_it_names_the_icon_each_folder_would_get(self, library: Path, tree: Path):
        service = service_for(config_for(library, tree))
        service.setup_and_merge_user_service()

        plans = service.plan_for_each("plan_apply_matches")

        details = {Path(c.path).name: c.detail for p in plans for c in p.changes if c.change is Change.ICON}
        assert details["docs"] == "icon docs"
        assert details["src"] == "icon src"

    def test_copying_is_previewed_when_the_config_asks_for_it(self, library: Path, tree: Path):
        planned = service_for(config_for(library, tree, copy_icon=True))
        planned.setup_and_merge_user_service()
        plans = planned.plan_for_each("plan_apply_matches")

        applied = service_for(config_for(library, tree, copy_icon=True))
        applied.setup_and_merge_user_service()
        applied.find_and_apply_matches()

        copied = {str(path) for path in tree.rglob("__icon__/*.ico")}
        assert paths_of(plans, Change.COPY) == copied

    def test_nothing_is_previewed_as_copied_when_it_is_off(self, library: Path, tree: Path):
        service = service_for(config_for(library, tree, copy_icon=False))
        service.setup_and_merge_user_service()

        assert paths_of(service.plan_for_each("plan_apply_matches"), Change.COPY) == set()

    def test_a_foreign_desktop_ini_is_previewed_as_skipped(self, library: Path, tree: Path):
        foreign = tree / "docs" / "desktop.ini"
        foreign.write_text("[.ShellClassInfo]\nIconResource=C:\\other.ico,0\n", encoding="utf-8")
        service = service_for(config_for(library, tree))
        service.setup_and_merge_user_service()

        plans = service.plan_for_each("plan_apply_matches")

        skipped = [c for p in plans for c in p.changes if c.change is Change.SKIP]
        assert [Path(c.path).name for c in skipped] == ["docs"]
        assert "did not write" in skipped[0].detail

    def test_an_exclude_rule_keeps_a_folder_out_of_the_preview(self, library: Path, tree: Path, tmp_path: Path):
        exclude = exclude_manager(tmp_path / "e.config", {"name": {"rules": [{"equals": ["src"]}]}})
        service = service_for(config_for(library, tree), exclude)
        service.setup_and_merge_user_service()

        assert "src" not in {Path(p).name for p in paths_of(service.plan_for_each("plan_apply_matches"))}

    def test_the_deletion_preview_names_what_a_deletion_removes(self, library: Path, tree: Path):
        applied = service_for(config_for(library, tree, copy_icon=True))
        applied.setup_and_merge_user_service()
        applied.find_and_apply_matches()

        planned = service_for(config_for(library, tree, copy_icon=True))
        planned.setup_and_merge_user_service()
        planned.find_existing_content()
        previewed = paths_of(planned.plan_for_each("plan_delete_content"), Change.REMOVE)

        remover = service_for(config_for(library, tree, copy_icon=True))
        remover.setup_and_merge_user_service()
        remover.find_existing_content()
        remover.delete_icon_settings()

        assert previewed, "something was applied, so something must be previewed for deletion"
        assert not any(Path(path).exists() for path in previewed)

    def test_the_library_deletion_preview_names_the_configs(self, library: Path, tree: Path):
        service = service_for(config_for(library, tree))

        previewed = paths_of(service.plan_for_each("plan_delete_icon_configs"), Change.REMOVE)

        assert previewed == {str(library / "docs.json"), str(library / "src.json")}

    def test_the_archive_preview_names_only_rule_less_icons(self, library: Path, tree: Path):
        add_icon(library, "ruleless", name={"rules": []})
        service = service_for(config_for(library, tree))

        previewed = paths_of(service.plan_for_each("plan_archive_library"), Change.ARCHIVE)

        assert {Path(path).name for path in previewed} == {"ruleless.ico", "ruleless.json"}

    def test_the_create_preview_names_only_icons_without_a_config(self, library: Path, tree: Path):
        (library / "fresh.ico").write_bytes(b"\x00")
        service = service_for(config_for(library, tree))

        previewed = paths_of(service.plan_for_each("plan_create_icon_configs"), Change.CONFIG)

        assert previewed == {str(library / "fresh.json")}


class TestTheReport:
    def test_it_groups_by_configuration_and_operation(self, library: Path, tree: Path):
        service = service_for(config_for(library, tree))
        service.setup_and_merge_user_service()

        report = plan_report(service.plan_for_each("plan_apply_matches"))

        assert report.startswith("[dry] Added Icons to Folders:")
        assert "icon docs" in report

    def test_an_empty_plan_says_so(self, library: Path, workspace: Path):
        service = service_for(config_for(library, workspace))
        service.setup_and_merge_user_service()

        report = plan_report(service.plan_for_each("plan_apply_matches"))

        assert "nothing to do" in report
