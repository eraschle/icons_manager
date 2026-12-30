"""A terminal interface over the icon manager.

The whole app talks to the application through six things and nothing else:

    ConfigProblem   what is wrong with the configuration, as a list
    Plan            what an operation would do, shown before it runs
    Result          what it did, shown after
    ProgressSink    how far it has got
    Cancellation    whether to stop
    UserPrompt      the questions loading a configuration can raise

No controller, action or crawler is imported here. That is the point of
having put those six in place: an interface is a presenter, and everything
it needs to present was already stated as a protocol or a value type.
"""

import logging
from collections.abc import Sequence
from pathlib import Path

from rich.markup import escape
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RichLog,
    Static,
)

from icon_manager.config.app import AppConfig, AppConfigFactory, AppConfigs
from icon_manager.data.json_source import JsonSource
from icon_manager.interfaces.path import ConfigFile
from icon_manager.plan import Change, Outcome, Plan, Result
from icon_manager.problems import ConfigProblem, Severity
from icon_manager.rules.factory.manager import ExcludeManagerFactory
from icon_manager.services.app_service import IconsAppService
from icon_manager.tui.bridge import ProgressState, TuiCancel, TuiLogHandler, TuiProgress, TuiPrompt
from icon_manager.validation.configs import (
    read_json,
    validate_everything,
)

log = logging.getLogger(__name__)

OPERATIONS: tuple[tuple[str, str, str, str], ...] = (
    ("Apply icons", "content", "find_and_apply_matches", "plan_apply_matches"),
    ("Re-apply icons", "content", "re_apply_matched_icons", "plan_re_apply_icons"),
    ("Remove icons", "content", "delete_icon_settings", "plan_delete_content"),
    ("Create configs", "library", "create_library_configs", "plan_create_icon_configs"),
    ("Update configs", "library", "update_library_configs", "plan_update_icon_configs"),
    ("Archive unused", "library", "archive_icons_and_configs", "plan_archive_library"),
    ("Delete configs", "library", "delete_library_configs", "plan_delete_icon_configs"),
)
"""Label, scope, the operation and the preview that covers it.

The same pairing the command line keeps, for the same reason: an operation
without a preview must not be reachable.
"""

WORKS_ON_EXISTING = frozenset({"re_apply_matched_icons", "delete_icon_settings"})
"""Operations on what an earlier run wrote, which has to be found first."""


def plain(value: str, style: str = "") -> Text:
    """``value`` as it is.

    A str in a table cell is parsed as markup, so a folder called ``[old]``
    lost its name and one called ``[/old]`` ended the app.
    """
    return Text(value, style=style)


class AskScreen(ModalScreen[str | None]):
    """One question from UserPrompt, as a dialog.

    Dismissing it answers None, which the prompt turns into the same refusal
    --check gets: an unanswered configuration, not a hang.
    """

    BINDINGS = [("escape", "dismiss_none", "Cancel")]

    def __init__(self, kind: str, message: str, information: str | None) -> None:
        super().__init__()
        self.kind = kind
        self.message = message
        self.information = information

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            if self.information:
                yield Static(self.information, id="dialog-information", markup=False)
            yield Label(self.message, markup=False)
            if self.kind == "confirm":
                with Horizontal(id="dialog-buttons"):
                    yield Button("Yes", variant="primary", id="yes")
                    yield Button("No", id="no")
            else:
                placeholder = "path to the folder" if self.kind == "folder" else "name"
                yield Input(placeholder=placeholder, id="answer")
                with Horizontal(id="dialog-buttons"):
                    yield Button("OK", variant="primary", id="ok")
                    yield Button("Cancel", id="cancel")

    def action_dismiss_none(self) -> None:
        self.dismiss(None)

    @on(Input.Submitted, "#answer")
    def submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip('"'))

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "yes":
            self.dismiss("yes")
        elif event.button.id == "no":
            self.dismiss("no")
        elif event.button.id == "ok":
            self.dismiss(self.query_one("#answer", Input).value.strip('"'))
        else:
            self.dismiss(None)


class IconManagerApp(App[None]):
    """Preview an operation, then run it, and see what it did."""

    CSS_PATH = "app.tcss"
    TITLE = "Icon Manager"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("x", "run_previewed", "Run previewed"),
        ("r", "reload", "Reload config"),
        ("c", "cancel", "Cancel run"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.service: IconsAppService | None = None
        self.cancel = TuiCancel()
        self.progress = TuiProgress(lambda state: self.call_from_thread(self.show_progress, state), interval=0.1)
        self.log_handler = TuiLogHandler(self._log_from_any_thread)
        self.busy = False
        self.pressed_last = OPERATIONS[0][2]
        self.pending: tuple[str, str] | None = None
        """The operation a preview was shown for, waiting to be run."""

    # --- layout ---------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="body"):
            with Vertical(id="sidebar"):
                with VerticalScroll(id="operations"):
                    yield Static("Operations", classes="heading")
                    for label, scope, operation, _ in OPERATIONS:
                        yield Button(label, id=f"op-{operation}", classes=f"operation {scope}")
                with Vertical(id="actions"):
                    yield Button("Run previewed", variant="primary", id="apply", disabled=True)
                    yield Button("Cancel", variant="error", id="cancel", disabled=True)
            with Vertical(id="detail"):
                yield Static("Configuration", classes="heading")
                yield DataTable(id="problems", cursor_type="row")
                yield Static("Preview", classes="heading", id="table-heading")
                yield DataTable(id="changes", cursor_type="row")
                yield ProgressBar(id="progress", show_eta=False)
                yield RichLog(id="messages", markup=True, wrap=True, max_lines=1000)
        yield Footer()

    def on_mount(self) -> None:
        problems = self.query_one("#problems", DataTable)
        problems.add_columns("Severity", "File", "Where", "Problem")
        changes = self.query_one("#changes", DataTable)
        changes.add_columns("What", "Path", "Detail")
        self.query_one("#progress", ProgressBar).display = False
        logging.getLogger().addHandler(self.log_handler)
        self.start_loading()

    def on_unmount(self) -> None:
        logging.getLogger().removeHandler(self.log_handler)

    # --- messages -------------------------------------------------------

    def say(self, message: str) -> None:
        self.query_one("#messages", RichLog).write(message)

    def _log_from_any_thread(self, message: str, is_error: bool) -> None:
        colour = "red" if is_error else "yellow"
        # not call_from_thread: a warning may also come from the app's own thread
        self.call_later(self.say, f"[{colour}]{escape(message)}[/{colour}]")

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        for button in self.query(".operation").results(Button):
            button.disabled = busy
        self.query_one("#cancel", Button).disabled = not busy
        self.query_one("#apply", Button).disabled = busy or self.pending is None
        self.query_one("#progress", ProgressBar).display = busy
        if not busy and self.focused is None:
            # disabling the buttons took the focus from the one just pressed.
            # Back to that one, not on to "Run previewed": pressing Enter
            # twice must not carry out what was only meant to be looked at
            self.query_one(f"#op-{self.pressed_last}", Button).focus()

    def show_progress(self, state: ProgressState) -> None:
        bar = self.query_one("#progress", ProgressBar)
        bar.update(total=state.total, progress=state.done)
        if state.detail:
            self.sub_title = f"{state.operation}: {state.done}"

    # --- the configuration ----------------------------------------------

    def action_reload(self) -> None:
        if not self.busy:
            self.start_loading()

    def start_loading(self) -> None:
        # a preview made with the configuration from before must not be run
        # with the one that is read now
        self.forget_preview()
        self.set_busy(True)
        self.load_configuration()

    def forget_preview(self) -> None:
        self.pending = None
        self.query_one("#changes", DataTable).clear()
        self.query_one("#table-heading", Static).update("Preview")

    @work(thread=True, exclusive=True, group="config")
    def load_configuration(self) -> None:
        """Read the configuration, asking in a dialog where it has to.

        Runs in a worker because AppConfigFactory may ask questions, and the
        answers come from a modal screen on the app's own thread.
        """
        self.service = None
        try:
            self._load()
        except Exception as ex:
            self.call_from_thread(self.say, f"[red]{escape(str(ex))}[/red]")
        finally:
            self.call_from_thread(self.set_busy, False)

    def _load(self) -> None:
        self.call_from_thread(self.say, "[dim]Reading the configuration…[/dim]")
        folder = self._config_folder_from_app_config()
        self.call_from_thread(self.show_problems, self._configuration_problems(folder) if folder else [])

        prompt = TuiPrompt(lambda kind, message, info: self.call_from_thread(self._ask, kind, message, info))
        config = self._read_app_config(prompt)
        config.validate()
        service = IconsAppService(config)
        service.setup()
        failed = self._say_failures(service.create_settings())
        service.setup_and_merge_user_service()
        # kept even if a library could not be read: every preview reads it
        # again, so correcting the file is enough
        self.service = service
        ready = [user.name for user in config.user_configs if user.name not in failed]
        if ready:
            self.call_from_thread(self.say, f"[green]Ready[/green] — {escape(', '.join(ready))}")

    def _say_failures(self, results: Sequence[Result]) -> set[str]:
        """Show what failed, and return the configurations it failed for."""
        failed = [result for result in results if not result.succeeded()]
        for result in failed:
            for change in result.failures():
                message = escape(f"{result.config_name}: {change.detail}")
                self.call_from_thread(self.say, f"[red]{message}[/red]")
        return {result.config_name for result in failed}

    def _ask(self, kind: str, message: str, information: str | None) -> str | None:
        """Push the dialog and wait for it, on the app's own thread."""
        return self.app.push_screen_wait(AskScreen(kind, message, information))  # type: ignore[return-value]

    def _config_folder_from_app_config(self) -> Path | None:
        app_config = AppConfigFactory.app_config_file()
        if not app_config.exists():
            return None
        content, _ = read_json(Path(app_config.path))
        folder = (content or {}).get(AppConfigs.USER_CONFIGS.value)
        return Path(folder) if isinstance(folder, str) and folder else None

    def _configuration_problems(self, folder: Path) -> list[ConfigProblem]:
        exclude, app_name = AppConfigFactory.EXCLUDE_NAME, AppConfigFactory.APP_CONFIG_NAME
        return validate_everything(folder, exclude, app_name)

    def _read_app_config(self, prompt: TuiPrompt) -> AppConfig:
        app_config = AppConfigFactory.app_config_file()
        factory = AppConfigFactory(JsonSource(), ExcludeManagerFactory(JsonSource()), prompt)
        return factory.create(ConfigFile(app_config.path))

    def show_problems(self, problems: Sequence[ConfigProblem]) -> None:
        table = self.query_one("#problems", DataTable)
        table.clear()
        for problem in problems:
            colour = "red" if problem.severity is Severity.ERROR else "yellow"
            table.add_row(
                plain(problem.severity.value, colour),
                plain(problem.file),
                plain(problem.location),
                plain(problem.message),
            )
        errors = sum(1 for problem in problems if problem.severity is Severity.ERROR)
        warnings = len(problems) - errors
        if problems:
            self.say(f"Configuration: [red]{errors} error(s)[/red], [yellow]{warnings} warning(s)[/yellow]")
        else:
            self.say("Configuration: [green]no problems[/green]")

    # --- previewing and running -------------------------------------------

    def begin(self) -> None:
        """Get ready for a preview or a run, on the app's own thread.

        With a token of its own: a cancel is meant for what is running, and
        the token cannot be reset, so reusing it stopped everything after.
        """
        self.cancel = TuiCancel()
        if self.service is not None:
            self.service.reporting_to(self.progress, self.cancel)
        self.set_busy(True)

    @on(Button.Pressed, ".operation")
    def operation_pressed(self, event: Button.Pressed) -> None:
        if self.busy:
            return
        if self.service is None:
            self.say("[red]No configuration loaded[/red]")
            return
        operation = str(event.button.id).removeprefix("op-")
        label, _, _, preview = next(entry for entry in OPERATIONS if entry[2] == operation)
        self.pressed_last = operation
        self.forget_preview()
        self.begin()
        self.preview(self.service, operation, preview, label)

    @work(thread=True, exclusive=True, group="run")
    def preview(self, service: IconsAppService, operation: str, preview: str, label: str) -> None:
        """Ask the service what the operation would do, and show it.

        Reads the library again first: an operation before this one, or an
        editor beside it, may have changed the rules.
        """
        try:
            self._say_failures(service.create_settings())
            if operation in WORKS_ON_EXISTING:
                self._say_failures(service.find_existing_content())
            plans = service.plan_for_each(preview)
            self.call_from_thread(self.show_plans, plans, operation, label)
        except Exception as ex:
            self.call_from_thread(self.say, f"[red]{escape(f'{label} failed: {ex}')}[/red]")
        finally:
            self.call_from_thread(self.set_busy, False)

    def show_plans(self, plans: Sequence[Plan], operation: str, label: str) -> None:
        self.query_one("#table-heading", Static).update(f"Preview — {label}")
        table = self.query_one("#changes", DataTable)
        table.clear()
        for plan in plans:
            for change in plan.changes:
                colour = "yellow" if change.change is Change.SKIP else "cyan"
                table.add_row(plain(change.change.value, colour), plain(change.path), plain(change.detail))
        if self.cancel.is_cancelled():
            # it lists only part of what running it would do
            self.say(f"[bold]{label}[/bold]: preview stopped, so it can not be run")
            return
        total = sum(change.change is not Change.SKIP for plan in plans for change in plan.changes)
        self.say(f"[bold]{label}[/bold] would make {total} change(s) — nothing written yet")
        self.pending = (operation, label) if total else None

    @on(Button.Pressed, "#apply")
    def apply_pressed(self) -> None:
        self.action_run_previewed()

    def action_run_previewed(self) -> None:
        if self.busy or self.pending is None or self.service is None:
            return
        operation, label = self.pending
        self.pending = None
        self.begin()
        self.run_operation(self.service, operation, label)

    @work(thread=True, exclusive=True, group="run")
    def run_operation(self, service: IconsAppService, operation: str, label: str) -> None:
        """Carry the previewed operation out, reporting as it goes."""
        try:
            if operation in WORKS_ON_EXISTING:
                self._say_failures(service.find_existing_content())
            results = getattr(service, operation)()
            self.call_from_thread(self.show_results, results, label)
        except Exception as ex:
            self.call_from_thread(self.say, f"[red]{escape(f'{label} failed: {ex}')}[/red]")
        finally:
            self.call_from_thread(self.set_busy, False)

    def show_results(self, results: Sequence[Result], label: str) -> None:
        self.query_one("#table-heading", Static).update(f"Result — {label}")
        table = self.query_one("#changes", DataTable)
        table.clear()
        colours = {Outcome.DONE: "green", Outcome.FAILED: "red", Outcome.SKIPPED: "yellow"}
        counts: dict[Outcome, int] = {}
        for result in results:
            for change in result.changes:
                counts[change.outcome] = counts.get(change.outcome, 0) + 1
                colour = colours[change.outcome]
                table.add_row(
                    plain(change.outcome.value, colour),
                    plain(change.path),
                    plain(change.detail or change.change.value),
                )
        summary = ", ".join(f"{count} {outcome.value}" for outcome, count in sorted(counts.items()))
        stopped = " — stopped early" if self.cancel.is_cancelled() else ""
        self.say(f"[bold]{label}[/bold]: {summary or 'nothing to do'}{stopped}")
        self.sub_title = ""

    # --- cancelling -------------------------------------------------------

    def action_cancel(self) -> None:
        if self.busy:
            self.cancel_run()

    async def action_quit(self) -> None:
        # the worker thread outlives the screen; without this it would go on
        # writing after the user has left
        self.cancel.cancel()
        await super().action_quit()

    @on(Button.Pressed, "#cancel")
    def cancel_pressed(self) -> None:
        self.cancel_run()

    def cancel_run(self) -> None:
        self.cancel.cancel()
        self.say("[yellow]Stopping — the folder in progress finishes first[/yellow]")


def run() -> None:
    """Start the interface."""
    IconManagerApp().run()


__all__ = ["AskScreen", "IconManagerApp", "run"]
