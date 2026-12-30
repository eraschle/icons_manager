"""Drive the real CLI on a real directory tree.

The mock-based tests check which collaborator is called, which is why they
stayed green while ``--content --create`` did not write a single desktop.ini.
These tests only look at what ends up on disk.
"""

import json
import sys
from pathlib import Path

import pytest

from icon_manager import __main__ as cli
from icon_manager.crawler import filters
from icon_manager.interfaces.path import PathModel


def write(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


class Workspace:
    """Two user configurations with same-named folders but their own icons."""

    USERS = ("alpha", "beta")

    def __init__(self, root: Path) -> None:
        self.root = root
        for user in self.USERS:
            self._create_library(user)
            self._create_folders(user)
            self._create_user_config(user)
        excluded = {"config": [{"name": {"rules": [{"equals": ["ruled"]}]}}]}
        write(root / "configs/excluded_rules.config", json.dumps(excluded))
        app = {"user_configs": str(root / "configs"), "before_or_after": []}
        write(root / "appdata/Icon-Manager/app_config.config", json.dumps(app))

    def _create_library(self, user: str) -> None:
        self.add_icon(user, "docs", {"name": {"rules": [{"equals": ["docs"]}]}})
        self.add_icon(user, "unused", {})
        write(self.library(user) / f"{user}_new.ico")

    def add_icon(self, user: str, name: str, config: dict) -> None:
        write(self.library(user) / f"{user}_{name}.ico", name)
        write(self.library(user) / f"{user}_{name}.json", json.dumps({"config": config}))

    def _create_folders(self, user: str) -> None:
        for folder in (
            "docs",
            "group/deep/er/docs",
            "ruled/docs",
            "skipme/docs",
            "project/.git",
            "project/docs",
            "project/inner/docs",
        ):
            write(self.search(user) / folder / "file.txt")
        write(self.search(user) / "foreign/docs/desktop.ini", "[theirs]")

    def _create_user_config(self, user: str) -> None:
        config = {
            "icons_path": str(self.library(user)),
            "search_folders": [{"path": str(self.search(user))}],
            "code_folders": [".git"],
            "exclude_folders": ["skipme"],
            "copy_icon": True,
        }
        write(self.root / f"configs/{user}.config", json.dumps({"config": config}))

    def library(self, user: str) -> Path:
        return self.root / f"library_{user}"

    def search(self, user: str) -> Path:
        return self.root / f"search_{user}"

    def applied(self, user: str) -> dict[str, str]:
        """Folders carrying an icon of ours, mapped to the icon they show."""
        search = self.search(user)
        applied = {}
        for ini in search.rglob("desktop.ini"):
            lines = ini.read_text().splitlines()
            if "IconManager=1" not in lines:
                continue
            folder = ini.parent.relative_to(search).as_posix()
            applied[folder] = lines[1].removeprefix("IconResource=")
        return applied


@pytest.fixture
def attributes(monkeypatch) -> list[str]:
    """Record ``attrib`` calls instead of running the Windows command."""
    calls: list[str] = []
    monkeypatch.setattr(PathModel, "set_attrib", lambda self, _: calls.append(self.path))
    return calls


@pytest.fixture
def workspace(tmp_path, monkeypatch, attributes) -> Workspace:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(filters, "EXCLUDED_FOLDERS", [])
    monkeypatch.setattr(filters, "PROJECT_FOLDERS", [])
    return Workspace(tmp_path)


@pytest.fixture
def run(monkeypatch):
    def run_cli(*args: str) -> None:
        monkeypatch.setattr(sys, "argv", ["icon_manager", *args])
        cli.main()

    return run_cli


EXPECTED_FOLDERS = {"docs", "group/deep/er/docs", "project/docs"}


class TestContent:
    @pytest.mark.parametrize("user", Workspace.USERS)
    def test_create_reaches_folders_below_unmatched_parents(self, workspace, run, user):
        run("--content", "--create")

        icon = Path("__icon__") / f"{user}_docs.ico"
        assert workspace.applied(user) == dict.fromkeys(EXPECTED_FOLDERS, f"{icon},0")
        assert (workspace.search(user) / "docs" / icon).read_text() == "docs"

    def test_create_leaves_foreign_desktop_ini_alone(self, workspace, run):
        run("--content", "--create")

        assert (workspace.search("alpha") / "foreign/docs/desktop.ini").read_text() == "[theirs]"

    def test_excluded_folder_gets_no_icon_even_if_a_rule_matches_it(self, workspace, run):
        workspace.add_icon("alpha", "all", {"path": {"rules": [{"contains": ["search_alpha"]}]}})

        run("--content", "--create")

        applied = workspace.applied("alpha")
        assert {".", "group", "project"} <= set(applied)
        assert not [folder for folder in applied if folder.startswith("skipme")]

    def test_create_without_any_match(self, workspace, run):
        for user in Workspace.USERS:
            workspace.add_icon(user, "docs", {"name": {"rules": [{"equals": ["no such folder"]}]}})

        run("--content", "--create")

        assert workspace.applied("alpha") == {}

    def test_delete_restores_the_original_tree(self, workspace, run):
        before = sorted(workspace.root.rglob("*"))
        run("--content", "--create")
        assert workspace.applied("alpha")

        run("--content", "--delete")

        assert sorted(workspace.root.rglob("*")) == before

    def test_re_create_restores_a_lost_desktop_ini(self, workspace, run):
        run("--content", "--create")
        applied = workspace.applied("alpha")
        (workspace.search("alpha") / "docs/desktop.ini").unlink()

        run("--content", "--re-create")

        assert workspace.applied("alpha") == applied


class TestLibrary:
    def test_create_adds_missing_configs(self, workspace, run):
        run("--library", "--create")

        assert (workspace.library("alpha") / "alpha_new.json").exists()

    def test_update_keeps_the_rules(self, workspace, run):
        config = workspace.library("alpha") / "alpha_docs.json"
        rules = json.loads(config.read_text())["config"]

        run("--library", "--update")

        updated = json.loads(config.read_text())
        assert updated["config"] == rules
        assert "template" in updated

    def test_archive_moves_only_icons_without_rules(self, workspace, run):
        library = workspace.library("alpha")

        run("--library", "--archive")
        run("--library", "--archive")

        assert sorted(p.name for p in (library / "__archive__").iterdir()) == ["alpha_unused.ico", "alpha_unused.json"]
        assert (library / "alpha_docs.ico").exists()

    def test_delete_removes_configs_but_not_icons(self, workspace, run):
        run("--library", "--delete")

        library = workspace.library("alpha")
        assert list(library.glob("*.json")) == []
        assert (library / "alpha_docs.ico").exists()
