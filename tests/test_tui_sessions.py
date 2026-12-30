"""Whole sessions in the terminal interface, one after another.

test_tui_behaviour covers a single preview and run. These cover what a user
does over a session: remove what was applied, change the library, cancel,
start over - each from the buttons and keys alone.
"""

import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

pytest.importorskip("textual", reason="the terminal interface needs the 'tui' extra")

from textual.pilot import Pilot  # noqa: E402
from textual.widgets import Button, DataTable, Input, RichLog  # noqa: E402

from icon_manager.tui.app import OPERATIONS, AskScreen, IconManagerApp  # noqa: E402
from tests.conftest import add_icon, make_tree, write_json  # noqa: E402

DOCS = {"rules": [{"equals": ["docs"]}]}


class Session:
    def __init__(self, app: IconManagerApp, pilot: Pilot) -> None:
        self.app = app
        self.pilot = pilot

    async def settle(self) -> None:
        await self.pilot.pause()
        await self.app.workers.wait_for_complete()
        await self.pilot.pause()

    async def preview(self, operation: str) -> list[list[str]]:
        self.app.query_one(f"#op-{operation}", Button).press()
        await self.settle()
        return self.rows("#changes")

    async def run(self, operation: str) -> list[list[str]]:
        await self.preview(operation)
        assert not self.app.query_one("#apply", Button).disabled, f"{operation} cannot be run: {self.messages()}"
        self.app.query_one("#apply", Button).press()
        await self.settle()
        return self.rows("#changes")

    def rows(self, table: str) -> list[list[str]]:
        widget = self.app.query_one(table, DataTable)
        return [[str(cell) for cell in widget.get_row_at(index)] for index in range(widget.row_count)]

    def messages(self) -> str:
        return "\n".join(line.text for line in self.app.query_one("#messages", RichLog).lines)


@asynccontextmanager
async def session():
    app = IconManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        current = Session(app, pilot)
        await current.settle()
        yield current


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    """A complete setup, found through %APPDATA% as in production."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("ICONS", str(tmp_path / "library"))
    add_icon(tmp_path / "library", "docs", name=DOCS)
    make_tree(tmp_path / "workspace", ["docs/", "other/"])
    config = {
        "icons_path": "%ICONS%",
        "search_folders": [{"path": str(tmp_path / "workspace")}],
        "copy_icon": True,
    }
    write_json(tmp_path / "configs/me.config", {"config": config})
    write_json(tmp_path / "appdata/Icon-Manager/app_config.config", {"user_configs": str(tmp_path / "configs")})
    return tmp_path


def icons(home: Path) -> set[str]:
    return {ini.parent.name for ini in (home / "workspace").rglob("desktop.ini")}


class TestEveryOperationFromTheButtons:
    async def test_apply_then_remove(self, home: Path):
        async with session() as ui:
            await ui.run("find_and_apply_matches")
            assert icons(home) == {"docs"}

            await ui.run("delete_icon_settings")

        assert icons(home) == set()
        assert not (home / "workspace/docs/__icon__").exists()

    async def test_re_apply_restores_a_lost_desktop_ini(self, home: Path):
        async with session() as ui:
            await ui.run("find_and_apply_matches")
            (home / "workspace/docs/desktop.ini").unlink()

            await ui.run("re_apply_matched_icons")

        assert icons(home) == {"docs"}

    async def test_the_library_operations(self, home: Path):
        library = home / "library"
        (library / "new.ico").write_bytes(b"")
        async with session() as ui:
            await ui.run("create_library_configs")
            assert (library / "new.json").exists()

            await ui.run("update_library_configs")
            assert "template" in json.loads((library / "docs.json").read_text())

            archived = await ui.run("archive_icons_and_configs")
            assert (library / "__archive__/new.ico").exists(), archived

            await ui.run("delete_library_configs")
            assert not (library / "docs.json").exists()

            assert await ui.preview("find_and_apply_matches") == [], "without its config an icon matches nothing"

    def test_the_table_is_covered_above(self):
        assert len(OPERATIONS) == 7


class TestCancelling:
    async def test_pressing_c_while_idle_does_not_block_the_next_preview(self, home: Path):
        async with session() as ui:
            await ui.pilot.press("c")

            assert await ui.preview("find_and_apply_matches") != []

    async def test_reloading_after_a_cancel_works(self, home: Path):
        async with session() as ui:
            ui.app.cancel_run()
            await ui.pilot.press("r")
            await ui.settle()

            await ui.run("find_and_apply_matches")

        assert icons(home) == {"docs"}


class TestWhatIsShown:
    async def test_brackets_in_a_folder_name_are_shown_as_they_are(self, home: Path):
        add_icon(home / "library", "tagged", name={"rules": [{"contains": ["old"]}]})
        make_tree(home / "workspace", ["[old] stuff/", "x [/old]/"])

        async with session() as ui:
            rows = await ui.preview("find_and_apply_matches")

            shown = [row[1] for row in rows]
            assert str(home / "workspace/[old] stuff") in shown
            table = ui.app.query_one("#changes", DataTable)
            assert not [cell for cell in table.get_column_at(1) if isinstance(cell, str)], "a str is read as markup"

    async def test_a_library_given_by_a_variable_is_no_problem(self, home: Path):
        async with session() as ui:
            assert ui.rows("#problems") == []

    async def test_only_skipped_folders_leave_nothing_to_run(self, home: Path):
        (home / "workspace/docs/desktop.ini").write_text("[theirs]")
        async with session() as ui:
            rows = await ui.preview("find_and_apply_matches")

            assert [row[0] for row in rows] == ["skip"]
            assert ui.app.query_one("#apply", Button).disabled

    async def test_a_broken_rule_config_is_not_called_ready(self, home: Path):
        (home / "library/docs.json").write_text("{ not json")
        async with session() as ui:
            assert "Ready" not in ui.messages()
            assert "docs.json" in ui.messages()

    async def test_a_missing_library_is_reported(self, home: Path, monkeypatch):
        monkeypatch.setenv("ICONS", str(home / "nowhere"))
        async with session() as ui:
            assert "Ready" not in ui.messages()
            assert ui.app.service is None

    async def test_warnings_reach_the_message_area(self, home: Path):
        (home / "workspace/docs/desktop.ini").write_text("[theirs]")
        async with session() as ui:
            await ui.preview("find_and_apply_matches")

            assert "Can not write desktop.ini" in ui.messages().replace("\n", " ")

    async def test_a_stopped_preview_cannot_be_run(self, home: Path, monkeypatch):
        """It lists only part of what running it would write."""
        async with session() as ui:
            assert ui.app.service is not None
            plan = ui.app.service.plan_for_each
            monkeypatch.setattr(ui.app.service, "plan_for_each", lambda name: (ui.app.cancel.cancel(), plan(name))[1])

            await ui.preview("find_and_apply_matches")

            assert ui.app.query_one("#apply", Button).disabled
            assert "stopped" in ui.messages()

    async def test_leaving_stops_a_run(self, home: Path):
        async with session() as ui:
            await ui.pilot.press("q")

            assert ui.app.cancel.is_cancelled()


class TestTheKeyboardAlone:
    async def test_a_preview_and_a_run(self, home: Path):
        async with session() as ui:
            await ui.pilot.press("tab", "enter")
            await ui.settle()
            assert icons(home) == set()

            await ui.pilot.press("x")
            await ui.settle()

        assert icons(home) == {"docs"}

    async def test_pressing_enter_twice_only_previews(self, home: Path):
        async with session() as ui:
            await ui.pilot.press("tab", "enter")
            await ui.settle()
            await ui.pilot.press("enter")
            await ui.settle()

            assert ui.app.focused is ui.app.query_one("#op-find_and_apply_matches")

        assert icons(home) == set()


class TestReloading:
    async def test_a_preview_from_before_cannot_be_run_afterwards(self, home: Path):
        async with session() as ui:
            await ui.preview("find_and_apply_matches")
            await ui.pilot.press("r")
            await ui.settle()

            assert ui.app.query_one("#apply", Button).disabled


class TestTheFirstStart:
    """Nothing configured yet: the questions have to arrive as dialogs."""

    async def test_the_folder_is_asked_for_and_used(self, home: Path):
        write_json(home / "appdata/Icon-Manager/app_config.config", {"user_configs": ""})
        app = IconManagerApp()

        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.5)
            assert isinstance(app.screen, AskScreen)
            app.screen.query_one("#answer", Input).value = str(home / "configs")
            await pilot.click("#ok")
            current = Session(app, pilot)
            await current.settle()

            assert app.service is not None, current.messages()

    async def test_declining_leaves_the_app_usable(self, home: Path):
        write_json(home / "appdata/Icon-Manager/app_config.config", {"user_configs": ""})
        app = IconManagerApp()

        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.5)
            await pilot.press("escape")
            current = Session(app, pilot)
            await current.settle()

            assert app.service is None
            assert "cannot ask" in current.messages()
            await current.preview("find_and_apply_matches")
            assert app.query_one("#apply", Button).disabled
