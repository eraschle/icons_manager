import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from icon_manager.config.app import AppConfig, AppConfigFactory, AppConfigs
from icon_manager.data.json_source import JsonSource
from icon_manager.helpers.environment import get_converted_env_path
from icon_manager.helpers.logs import log_time
from icon_manager.helpers.resource import app_config_template_path
from icon_manager.interfaces.path import ConfigFile
from icon_manager.interfaces.progress import CancelToken, LoggingProgress
from icon_manager.interfaces.prompt import ConsolePrompt, UserPrompt
from icon_manager.plan import Plan, Result, plan_report, result_report
from icon_manager.problems import ConfigProblem, Severity, problem_report
from icon_manager.rules.factory.manager import ExcludeManagerFactory
from icon_manager.services.app_service import IconsAppService
from icon_manager.validation.configs import (
    libraries_of,
    read_json,
    validate_config_folder,
    validate_library,
)

log = logging.getLogger(__name__)


def console(level) -> logging.Handler:
    handler = logging.StreamHandler()
    handler.setLevel(level)
    # format_string = '%(levelname)-8s: %(name)-12s: %(funcName)s - %(message)s'
    # format_string = '%(levelname)-8s %(funcName)-30s>> %(message)s'
    format_string = "%(levelname)-8s  %(message)s"
    formatter = logging.Formatter(format_string)
    handler.setFormatter(formatter)
    return handler


def config_logger(level):
    logging.basicConfig(handlers=[console(level)], level=level)


def build_parser() -> argparse.ArgumentParser:
    description = "Helper to add icons to folders defined in a external JSON file."
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--library",
        "-l",
        action="store_true",
        help="Execute the options on icon library",
    )
    parser.add_argument(
        "--content",
        "-c",
        action="store_true",
        help="Execute the options on search contents",
    )
    # Options
    parser.add_argument(
        "--create",
        "-a",
        action="store_true",
        help="Creates the library configs or applies the icons to folders",
    )
    parser.add_argument(
        "--re-create",
        "-r",
        action="store_true",
        help="Re apply the icons to the folder. The icons get lost over OneDrive synchronization",
    )
    parser.add_argument(
        "--update",
        "-u",
        action="store_true",
        help="Updates library configs with the content of the template",
    )
    parser.add_argument(
        "--delete",
        "-d",
        action="store_true",
        help="Deletes the library configs or applied icons",
    )
    parser.add_argument(
        "--archive",
        "-v",
        action="store_true",
        help='Moves the library configs without rules into subfolder "archive"',
    )
    parser.add_argument(
        "--dry-run",
        "-n",
        action="store_true",
        help="Reports what would be written or deleted, and changes nothing",
    )
    parser.add_argument(
        "--tui",
        action="store_true",
        help="Opens the terminal interface (needs the 'tui' extra: pip install icons-manager[tui])",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Reports every problem in the configuration files and the icon library, then exits",
    )
    return parser


def get_namespace_from_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def get_app_config(config_file: ConfigFile, prompt: UserPrompt | None = None) -> AppConfig:
    exclude_factory = ExcludeManagerFactory(JsonSource())
    factory = AppConfigFactory(JsonSource(), exclude_factory, prompt)
    config = factory.create(config_file)
    config.validate()
    return config


def get_service() -> IconsAppService:
    app_config = AppConfigFactory.app_config_file()
    if not app_config.exists():
        app_template = ConfigFile(app_config_template_path())
        app_template.copy_to(app_config)
    # the composition root: the command line has a terminal, so it can ask
    app_config = get_app_config(app_config, ConsolePrompt())
    service = IconsAppService(app_config)
    return service


def config_folder_of(app_config: ConfigFile) -> Path | None:
    """The folder holding the user configs, read from the app config."""
    content, _ = read_json(Path(app_config.path))
    folder = (content or {}).get(AppConfigs.USER_CONFIGS.value)
    return Path(folder) if isinstance(folder, str) and folder else None


def run_tui() -> int:
    """Open the terminal interface.

    Imported here rather than at the top so the command line keeps working
    without the optional dependency, and says what to install if it is
    missing rather than failing with an import error.
    """
    try:
        from icon_manager.tui.app import run as run_app
    except ImportError:
        print("The terminal interface needs textual: pip install 'icons-manager[tui]'")
        return 1
    run_app()
    return 0


def run_check() -> int:
    """Report what is wrong with the configuration, and change nothing.

    Deliberately not through AppConfigFactory, even now that it takes a
    NoPrompt: create() writes the application configuration back and can put
    templates on disk, and a check has to leave everything as it found it.
    Reading one key is the whole of what it needs.

    Returns the exit code: non-zero when something would stop a real run.
    """
    app_config = AppConfigFactory.app_config_file()
    if not app_config.exists():
        return report([ConfigProblem(app_config.name, "", "the application configuration does not exist")])

    folder = config_folder_of(app_config)
    if folder is None:
        location = AppConfigs.USER_CONFIGS.value
        return report([ConfigProblem(app_config.name, location, "is missing or empty; it names the config folder")])

    problems = list(validate_config_folder(folder, AppConfigFactory.EXCLUDE_NAME, AppConfigFactory.APP_CONFIG_NAME))
    for library in libraries_of(folder, AppConfigFactory.EXCLUDE_NAME, AppConfigFactory.APP_CONFIG_NAME):
        problems.extend(validate_library(Path(get_converted_env_path(str(library)))))

    if not problems:
        print(f"No problems found in {folder}")
        return 0
    return report(problems)


def report(problems: Sequence[ConfigProblem]) -> int:
    """Print the problems and return the exit code they imply."""
    print(problem_report(problems))
    errors = sum(1 for problem in problems if problem.severity is Severity.ERROR)
    print(f"\n{errors} error(s), {len(problems) - errors} warning(s)")
    return 1 if errors else 0


# Every writing option and the preview that covers it. A dry run that
# silently skipped an option would be worse than none, so the table is the
# single source for both the real run and the preview, and
# test_cli_behaviour asserts that nothing writes without an entry here.
LIBRARY_OPERATIONS: tuple[tuple[str, str, str], ...] = (
    ("create", "create_library_configs", "plan_create_icon_configs"),
    ("update", "update_library_configs", "plan_update_icon_configs"),
    ("archive", "archive_icons_and_configs", "plan_archive_library"),
    ("delete", "delete_library_configs", "plan_delete_icon_configs"),
)

CONTENT_OPERATIONS: tuple[tuple[str, str, str], ...] = (
    ("delete", "delete_icon_settings", "plan_delete_content"),
    ("re_create", "re_apply_matched_icons", "plan_re_apply_icons"),
    ("create", "find_and_apply_matches", "plan_apply_matches"),
)


def requested(args: argparse.Namespace, operations: tuple[tuple[str, str, str], ...]) -> list[tuple[str, str]]:
    """The (operation, preview) pairs the options ask for, in table order."""
    return [(run, preview) for option, run, preview in operations if getattr(args, option)]


def run_library_options(service: IconsAppService, args: argparse.Namespace) -> list[Result]:
    """Operations on the icon library itself.

    Run in this order so a single invocation stays meaningful: new icons get
    a config, existing configs are refreshed against the template, icons
    without rules are archived, and only then are configs deleted.
    """
    return [result for operation, _ in requested(args, LIBRARY_OPERATIONS) for result in getattr(service, operation)()]


def run_content_options(service: IconsAppService, args: argparse.Namespace) -> list[Result]:
    """Operations on the searched folders.

    Deleting and re-applying both work from what is already on disk, so they
    need find_existing_content first; applying matches crawls on its own.
    """
    service.setup_and_merge_user_service()
    if args.delete or args.re_create:
        service.find_existing_content()
    return [result for operation, _ in requested(args, CONTENT_OPERATIONS) for result in getattr(service, operation)()]


def plan_library_options(service: IconsAppService, args: argparse.Namespace) -> list[Plan]:
    return [plan for _, preview in requested(args, LIBRARY_OPERATIONS) for plan in service.plan_for_each(preview)]


def plan_content_options(service: IconsAppService, args: argparse.Namespace) -> list[Plan]:
    """Preview the content options, reading the same state a real run does."""
    service.setup_and_merge_user_service()
    if args.delete or args.re_create:
        service.find_existing_content()
    return [plan for _, preview in requested(args, CONTENT_OPERATIONS) for plan in service.plan_for_each(preview)]


def run_dry(service: IconsAppService, args: argparse.Namespace) -> None:
    """Report what the requested options would do, and write nothing."""
    service.setup()
    service.create_settings()
    if args.library:
        plans = plan_library_options(service, args)
    elif args.content:
        plans = plan_content_options(service, args)
    else:
        log.warning("Nothing to do: pass --library or --content (see --help)")
        return
    report = plan_report(plans)
    print(report if report else "Nothing would change")


def run(service: IconsAppService, args: argparse.Namespace) -> int:
    """Read the icon library, then apply the requested options.

    Returns the exit code: non-zero when something the user asked for could
    not be done. Failures used to reach only the log, so a run that wrote
    nothing and a run that wrote everything ended the same way.
    """
    if args.dry_run:
        run_dry(service, args)
        return 0
    service.setup()
    service.create_settings()
    if args.library:
        results = run_library_options(service, args)
    elif args.content:
        results = run_content_options(service, args)
    else:
        log.warning("Nothing to do: pass --library or --content (see --help)")
        return 0
    return report_results(results)


def report_results(results: Sequence[Result]) -> int:
    """Print what happened and return the exit code it implies.

    An empty list means nothing ran at all - a cancelled run breaks out
    before the first configuration - and saying so beats printing nothing.
    """
    if not results:
        print("Nothing was done")
        return 0
    print(result_report(results))
    failed = sum(len(result.failures()) for result in results)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    config_logger(logging.INFO)
    args = get_namespace_from_args(argv)
    if args.tui:
        return run_tui()
    if args.check:
        # before get_service(), which would create templates and ask for paths
        return run_check()
    start_time = datetime.now()
    service = get_service()
    cancel = CancelToken()
    service.reporting_to(LoggingProgress(log), cancel)
    try:
        code = run(service, args)
    except KeyboardInterrupt:
        # the handler only sets the flag; the loops notice it and the run
        # finishes with what it managed, rather than dying mid-write
        cancel.cancel()
        log.warning("Stopping: finishing the folder in progress")
        code = 1
    log.info(log_time("Execution-Time".upper(), start_time))
    return code


if __name__ == "__main__":
    sys.exit(main())
