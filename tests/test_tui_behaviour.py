"""The terminal interface, and the adapters that connect it.

Two halves. The adapters are plain classes that implement the application's
three protocols, so they are tested without Textual at all. The app itself
gets driven through Textual's own harness: the point to check is that a
preview writes nothing and that running the previewed operation does, which
is the whole contract between the two buttons.
"""

from pathlib import Path

import pytest

pytest.importorskip("textual", reason="the terminal interface needs the 'tui' extra")

from textual.app import App  # noqa: E402
from textual.widgets import Button, DataTable, Input, Static  # noqa: E402

from icon_manager.interfaces.prompt import PromptNotAvailableError  # noqa: E402
from icon_manager.tui.app import OPERATIONS, AskScreen, IconManagerApp  # noqa: E402
from icon_manager.tui.bridge import ProgressState, TuiCancel, TuiProgress, TuiPrompt  # noqa: E402
from tests.conftest import add_icon, make_tree, write_json  # noqa: E402


@pytest.fixture
def configured(tmp_path: Path, monkeypatch) -> Path:
    """A configuration folder the app can load without asking anything."""
    from icon_manager.config.app import AppConfigFactory
    from icon_manager.interfaces.path import ConfigFile

    library, workspace = tmp_path / "icons", tmp_path / "workspace"
    configs = tmp_path / "configs"
    add_icon(library, "docs", name={"rules": [{"equals": ["docs"]}]})
    make_tree(workspace, ["docs/", "other/"])
    write_json(
        configs / "me.config",
        {"config": {"icons_path": str(library), "search_folders": [{"path": str(workspace)}]}},
    )
    app_file = write_json(configs / AppConfigFactory.APP_CONFIG_NAME, {"user_configs": str(configs)})
    monkeypatch.setattr(AppConfigFactory, "app_config_file", classmethod(lambda cls, *a: ConfigFile(str(app_file))))
    return tmp_path


def snapshot(root: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


class TestTheProgressAdapter:
    def test_it_publishes_the_total_it_was_started_with(self):
        seen: list[ProgressState] = []
        progress = TuiProgress(seen.append)

        progress.start("Writing", total=4)

        assert seen[-1].operation == "Writing"
        assert seen[-1].total == 4
        assert seen[-1].done == 0

    def test_it_counts_up(self):
        seen: list[ProgressState] = []
        progress = TuiProgress(seen.append)

        progress.start("Writing", total=4)
        progress.advance(detail="/a")
        progress.advance(detail="/b")

        assert [state.done for state in seen] == [0, 1, 2]
        assert seen[-1].detail == "/b"

    def test_the_fraction_is_none_without_a_total(self):
        seen: list[ProgressState] = []
        progress = TuiProgress(seen.append)

        progress.start("Crawling")
        progress.advance()

        assert seen[-1].fraction is None

    def test_the_fraction_is_capped_at_one(self):
        state = ProgressState("Writing", done=9, total=4, detail="")

        assert state.fraction == 1.0

    def test_finishing_publishes_the_final_count(self):
        seen: list[ProgressState] = []
        progress = TuiProgress(seen.append)

        progress.start("Writing", total=2)
        progress.advance()
        progress.finish()

        assert seen[-1].done == 1

    def test_an_interval_leaves_out_what_is_too_soon_but_never_the_end(self, monkeypatch):
        # the clock counts from the start of the machine, here just now
        monkeypatch.setattr("icon_manager.tui.bridge.monotonic", lambda: 5.0)
        seen: list[ProgressState] = []
        progress = TuiProgress(seen.append, interval=60)

        progress.start("Writing", total=100)
        for _ in range(100):
            progress.advance()
        progress.finish()

        assert [state.done for state in seen] == [0, 1, 100]


class TestThePromptAdapter:
    def test_a_folder_answer_comes_back(self):
        prompt = TuiPrompt(lambda kind, message, info: "/the/folder")

        assert prompt.ask_for_folder("where?") == "/the/folder"

    def test_the_question_reaches_the_dialog(self):
        asked: list[tuple[str, str, str | None]] = []
        prompt = TuiPrompt(lambda kind, message, info: (asked.append((kind, message, info)), "x")[1])

        prompt.ask_for_folder("where?", information="the saved path is gone")

        assert asked == [("folder", "where?", "the saved path is gone")]

    @pytest.mark.parametrize(("answer", "expected"), [("yes", True), ("no", False)])
    def test_confirm_reads_the_button(self, answer: str, expected: bool):
        prompt = TuiPrompt(lambda kind, message, info: answer)

        assert prompt.confirm("really?") is expected

    def test_dismissing_the_dialog_refuses_like_no_prompt_does(self):
        prompt = TuiPrompt(lambda kind, message, info: None)

        with pytest.raises(PromptNotAvailableError, match="where"):
            prompt.ask_for_folder("where?")


class TestWhatTheInterfaceIsAllowedToKnow:
    """The README claims the interface reaches the application through its
    ports alone. That is a claim about imports, so it is checked as one."""

    def test_it_imports_no_controller_action_or_crawler(self):
        import ast
        from pathlib import Path

        internals = ("controller", "actions", "crawler", "rules.manager", "rules.rules", "library.models")
        reaching: list[tuple[str, str]] = []
        for source in Path("icon_manager/tui").rglob("*.py"):
            for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module:
                    if any(internal in node.module for internal in internals):
                        reaching.append((source.name, node.module))

        assert reaching == []

    def test_the_adapters_satisfy_the_ports_they_claim(self):
        from icon_manager.interfaces.progress import Cancellation, ProgressSink
        from icon_manager.interfaces.prompt import UserPrompt

        assert isinstance(TuiProgress(lambda state: None), ProgressSink)
        assert isinstance(TuiCancel(), Cancellation)
        assert isinstance(TuiPrompt(lambda a, b, c: None), UserPrompt)


class TestTheOperationTable:
    def test_every_operation_has_a_preview(self):
        from icon_manager.services.app_service import IconsAppService
        from icon_manager.services.config_service import ConfigService

        for label, scope, operation, preview in OPERATIONS:
            assert scope in ("library", "content"), label
            assert hasattr(IconsAppService, operation), f"{label}: no {operation}"
            assert hasattr(ConfigService, preview), f"{label}: no {preview}"

    def test_it_covers_the_same_operations_as_the_command_line(self):
        import icon_manager.__main__ as entry

        from_cli = {operation for _, operation, _ in entry.LIBRARY_OPERATIONS} | {
            operation for _, operation, _ in entry.CONTENT_OPERATIONS
        }
        from_tui = {operation for _, _, operation, _ in OPERATIONS}

        assert from_tui == from_cli


class TestTheApp:
    async def test_it_starts_and_reports_the_configuration(self, configured: Path):
        app = IconManagerApp()

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()

            assert app.service is not None

    async def test_a_preview_writes_nothing(self, configured: Path):
        app = IconManagerApp()

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()
            before = snapshot(configured)

            await pilot.click("#op-find_and_apply_matches")
            await app.workers.wait_for_complete()
            await pilot.pause()

            assert snapshot(configured) == before
            assert app.query_one("#changes", DataTable).row_count > 0

    async def test_running_the_previewed_operation_writes(self, configured: Path):
        app = IconManagerApp()
        workspace = configured / "workspace"

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()

            await pilot.click("#op-find_and_apply_matches")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert list(workspace.rglob("desktop.ini")) == [], "the preview wrote nothing"

            await pilot.click("#apply")
            await app.workers.wait_for_complete()
            await pilot.pause()

        written = [ini.parent.name for ini in workspace.rglob("desktop.ini")]
        assert written == ["docs"]

    async def test_the_result_replaces_the_preview_in_the_table(self, configured: Path):
        app = IconManagerApp()

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()

            await pilot.click("#op-find_and_apply_matches")
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert "Preview" in str(app.query_one("#table-heading", Static).content)

            await pilot.click("#apply")
            await app.workers.wait_for_complete()
            await pilot.pause()

            assert "Result" in str(app.query_one("#table-heading", Static).content)
            assert app.pending is None, "the preview is spent once it has been run"

    async def test_the_preview_button_is_disabled_until_there_is_one(self, configured: Path):
        app = IconManagerApp()

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()

            assert app.query_one("#apply", Button).disabled is True

            await pilot.click("#op-find_and_apply_matches")
            await app.workers.wait_for_complete()
            await pilot.pause()

            assert app.query_one("#apply", Button).disabled is False

    async def test_cancelling_sets_the_token(self, configured: Path):
        app = IconManagerApp()

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()

            app.cancel_run()

            assert app.cancel.is_cancelled() is True

    async def test_a_broken_config_is_shown_rather_than_crashing(self, tmp_path: Path, monkeypatch):
        from icon_manager.config.app import AppConfigFactory
        from icon_manager.interfaces.path import ConfigFile

        configs = tmp_path / "configs"
        write_json(configs / "broken.config", {"config": {"project_depth": "one"}})
        app_file = write_json(configs / AppConfigFactory.APP_CONFIG_NAME, {"user_configs": str(configs)})
        monkeypatch.setattr(AppConfigFactory, "app_config_file", classmethod(lambda cls, *a: ConfigFile(str(app_file))))
        app = IconManagerApp()

        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()

            assert app.query_one("#problems", DataTable).row_count > 0


class DialogHost(App[None]):
    """A bare host for AskScreen.

    Not IconManagerApp: that one loads a configuration on mount and may push
    a dialog of its own, which would race the one under test.
    """

    CSS_PATH = "../icon_manager/tui/app.tcss"

    def __init__(self, screen: AskScreen) -> None:
        super().__init__()
        self.dialog = screen
        self.answers: list[str | None] = []

    def on_mount(self) -> None:
        self.push_screen(self.dialog, self.answers.append)


class TestTheDialog:
    async def test_a_name_is_returned(self):
        host = DialogHost(AskScreen("name", "What name?", None))

        async with host.run_test() as pilot:
            await pilot.pause()
            host.dialog.query_one("#answer", Input).value = "mine"
            await pilot.click("#ok")
            await pilot.pause()

        assert host.answers == ["mine"]

    async def test_a_quoted_path_is_unquoted(self):
        host = DialogHost(AskScreen("folder", "Which folder?", None))

        async with host.run_test() as pilot:
            await pilot.pause()
            host.dialog.query_one("#answer", Input).value = '"C:\\workspace"'
            await pilot.click("#ok")
            await pilot.pause()

        assert host.answers == ["C:\\workspace"]

    async def test_cancelling_returns_none(self):
        host = DialogHost(AskScreen("folder", "Which folder?", "it is gone"))

        async with host.run_test() as pilot:
            await pilot.pause()
            await pilot.click("#cancel")
            await pilot.pause()

        assert host.answers == [None]

    async def test_escape_returns_none(self):
        host = DialogHost(AskScreen("name", "What name?", None))

        async with host.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()

        assert host.answers == [None]

    @pytest.mark.parametrize(("button", "expected"), [("#yes", "yes"), ("#no", "no")])
    async def test_confirm_offers_yes_and_no(self, button: str, expected: str):
        host = DialogHost(AskScreen("confirm", "Change the path?", None))

        async with host.run_test() as pilot:
            await pilot.pause()
            await pilot.click(button)
            await pilot.pause()

        assert host.answers == [expected]

    async def test_the_information_is_shown(self):
        host = DialogHost(AskScreen("folder", "Which folder?", "the saved path is gone"))

        async with host.run_test() as pilot:
            await pilot.pause()

            assert "gone" in str(host.dialog.query_one("#dialog-information", Static).content)


class TestTheCancelAdapter:
    def test_it_is_a_cancel_token(self):
        from icon_manager.interfaces.progress import Cancellation

        token = TuiCancel()

        assert isinstance(token, Cancellation)
        assert token.is_cancelled() is False
        token.cancel()
        assert token.is_cancelled() is True
