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
from icon_manager.tui.bridge import ProgressState, TuiCancel, TuiProgress, TuiPrompt
from icon_manager.validation.configs import (
    libraries_of,
    read_json,
    validate_config_folder,
    validate_library,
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
                yield Static(self.information, id="dialog-information")
            yield Label(self.message)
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
        ("r", "reload", "Reload config"),
        ("c", "cancel", "Cancel run"),
    ]

    def __init__(self, config_folder: Path | None = None) -> None:
        super().__init__()
        self.config_folder = config_folder
        self.service: IconsAppService | None = None
        self.cancel = TuiCancel()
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
                yield RichLog(id="messages", markup=True, wrap=True)
        yield Footer()

    def on_mount(self) -> None:
        problems = self.query_one("#problems", DataTable)
        problems.add_columns("Severity", "File", "Where", "Problem")
        changes = self.query_one("#changes", DataTable)
        changes.add_columns("What", "Path", "Detail")
        self.query_one("#progress", ProgressBar).display = False
        self.load_configuration()

    # --- messages -------------------------------------------------------

    def say(self, message: str) -> None:
        self.query_one("#messages", RichLog).write(message)

    def set_busy(self, busy: bool) -> None:
        for button in self.query(".operation").results(Button):
            button.disabled = busy
        self.query_one("#cancel", Button).disabled = not busy
        self.query_one("#apply", Button).disabled = busy or self.pending is None
        self.query_one("#progress", ProgressBar).display = busy

    def show_progress(self, state: ProgressState) -> None:
        bar = self.query_one("#progress", ProgressBar)
        bar.update(total=state.total, progress=state.done)
        if state.detail:
            self.sub_title = f"{state.operation}: {state.done}"

    # --- the configuration ----------------------------------------------

    def action_reload(self) -> None:
        self.load_configuration()

    @work(thread=True, exclusive=True, group="config")
    def load_configuration(self) -> None:
        """Read the configuration, asking in a dialog where it has to.

        Runs in a worker because AppConfigFactory may ask questions, and the
        answers come from a modal screen on the app's own thread.
        """
        self.call_from_thread(self.say, "[dim]Reading the configuration…[/dim]")
        folder = self.config_folder or self._config_folder_from_app_config()
        problems = self._configuration_problems(folder) if folder else []
        self.call_from_thread(self.show_problems, problems)

        prompt = TuiPrompt(lambda kind, message, info: self.call_from_thread(self._ask, kind, message, info))
        try:
            config = self._read_app_config(prompt)
        except Exception as ex:
            self.call_from_thread(self.say, f"[red]{ex}[/red]")
            return
        service = IconsAppService(config)
        service.reporting_to(
            TuiProgress(lambda state: self.call_from_thread(self.show_progress, state)),
            self.cancel,
        )
        service.setup()
        service.create_settings()
        service.setup_and_merge_user_service()
        self.service = service
        names = ", ".join(user.name for user in config.user_configs)
        self.call_from_thread(self.say, f"[green]Ready[/green] — {names}")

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
        problems = list(validate_config_folder(folder, exclude, app_name))
        for library in libraries_of(folder, exclude, app_name):
            problems.extend(validate_library(library))
        return problems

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
                f"[{colour}]{problem.severity.value}[/{colour}]",
                problem.file,
                problem.location,
                problem.message,
            )
        errors = sum(1 for problem in problems if problem.severity is Severity.ERROR)
        warnings = len(problems) - errors
        if problems:
            self.say(f"Configuration: [red]{errors} error(s)[/red], [yellow]{warnings} warning(s)[/yellow]")
        else:
            self.say("Configuration: [green]no problems[/green]")

    # --- previewing and running -------------------------------------------

    @on(Button.Pressed, ".operation")
    def operation_pressed(self, event: Button.Pressed) -> None:
        operation = str(event.button.id).removeprefix("op-")
        preview = next(entry[3] for entry in OPERATIONS if entry[2] == operation)
        label = next(entry[0] for entry in OPERATIONS if entry[2] == operation)
        self.pending = (operation, label)
        self.preview(preview, label)

    @work(thread=True, exclusive=True, group="run")
    def preview(self, preview: str, label: str) -> None:
        """Ask the service what the operation would do, and show it."""
        service = self.service
        if service is None:
            self.call_from_thread(self.say, "[red]No configuration loaded[/red]")
            return
        self.call_from_thread(self.set_busy, True)
        try:
            plans = service.plan_for_each(preview)
        finally:
            self.call_from_thread(self.set_busy, False)
        self.call_from_thread(self.show_plans, plans, label)

    def show_plans(self, plans: Sequence[Plan], label: str) -> None:
        self.query_one("#table-heading", Static).update(f"Preview — {label}")
        table = self.query_one("#changes", DataTable)
        table.clear()
        for plan in plans:
            for change in plan.changes:
                colour = "yellow" if change.change is Change.SKIP else "cyan"
                table.add_row(f"[{colour}]{change.change.value}[/{colour}]", change.path, change.detail)
        total = sum(len(plan.changes) for plan in plans)
        self.say(f"[bold]{label}[/bold] would make {total} change(s) — nothing written yet")
        self.query_one("#apply", Button).disabled = total == 0

    @on(Button.Pressed, "#apply")
    def apply_pressed(self) -> None:
        if self.pending is None:
            return
        operation, label = self.pending
        self.cancel = TuiCancel()
        if self.service is not None:
            self.service.cancellation = self.cancel
            for service in self.service.services:
                service.cancellation = self.cancel
                service.rules.cancellation = self.cancel
        self.run_operation(operation, label)

    @work(thread=True, exclusive=True, group="run")
    def run_operation(self, operation: str, label: str) -> None:
        """Carry the previewed operation out, reporting as it goes."""
        service = self.service
        if service is None:
            return
        self.call_from_thread(self.set_busy, True)
        try:
            if operation in ("delete_icon_settings", "re_apply_matched_icons"):
                service.find_existing_content()
            results = getattr(service, operation)()
        except Exception as ex:
            self.call_from_thread(self.say, f"[red]{label} failed: {ex}[/red]")
            return
        finally:
            self.call_from_thread(self.set_busy, False)
        self.call_from_thread(self.show_results, results, label)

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
                    f"[{colour}]{change.outcome.value}[/{colour}]",
                    change.path,
                    change.detail or change.change.value,
                )
        summary = ", ".join(f"{count} {outcome.value}" for outcome, count in sorted(counts.items()))
        self.say(f"[bold]{label}[/bold]: {summary or 'nothing to do'}")
        self.pending = None
        self.query_one("#apply", Button).disabled = True
        self.sub_title = ""

    # --- cancelling -------------------------------------------------------

    def action_cancel(self) -> None:
        self.cancel_run()

    @on(Button.Pressed, "#cancel")
    def cancel_pressed(self) -> None:
        self.cancel_run()

    def cancel_run(self) -> None:
        self.cancel.cancel()
        self.say("[yellow]Stopping — the folder in progress finishes first[/yellow]")


def run(config_folder: Path | None = None) -> None:
    """Start the interface."""
    IconManagerApp(config_folder).run()


def make_app(config_folder: Path | None = None) -> IconManagerApp:
    """The app, unstarted. Used by the tests."""
    return IconManagerApp(config_folder)


__all__ = ["AskScreen", "IconManagerApp", "make_app", "run"]
