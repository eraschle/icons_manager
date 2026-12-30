"""The command line as a process: exit codes, messages and Ctrl+C."""

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import icon_manager.__main__ as cli
from icon_manager.content.controller.desktop import DesktopIniCreator
from tests.conftest import add_icon, make_tree, write_json


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    add_icon(tmp_path / "library", "docs", name={"rules": [{"starts_with": ["docs"]}]})
    make_tree(tmp_path / "workspace", [f"docs{index}/" for index in range(400)])
    config = {"icons_path": str(tmp_path / "library"), "search_folders": [{"path": str(tmp_path / "workspace")}]}
    write_json(tmp_path / "configs/me.config", {"config": config})
    write_json(tmp_path / "appdata/Icon-Manager/app_config.config", {"user_configs": str(tmp_path / "configs")})
    return tmp_path


def written(home: Path) -> int:
    return len(list((home / "workspace").rglob("desktop.ini")))


def test_ctrl_c_stops_writing(home: Path, monkeypatch, capsys):
    write = DesktopIniCreator.write
    monkeypatch.setattr(DesktopIniCreator, "write", lambda self, *args: (time.sleep(0.05), write(self, *args)))
    before = signal.getsignal(signal.SIGINT)
    threading.Timer(0.2, lambda: os.kill(os.getpid(), signal.SIGINT)).start()

    assert cli.main(["--content", "--create"]) == 1

    assert 0 < written(home) < 400
    assert f"{written(home)} done" in capsys.readouterr().out
    assert signal.getsignal(signal.SIGINT) is before


def test_a_broken_rule_config_fails_the_run_and_is_named(home: Path, capsys):
    (home / "library/docs.json").write_text("{ not json")

    assert cli.main(["--content", "--create"]) == 1

    assert "docs.json" in capsys.readouterr().out


def test_a_missing_library_is_a_message_not_a_traceback(home: Path, capsys):
    (home / "library").rename(home / "elsewhere")

    assert cli.main(["--content", "--create"]) == 1

    assert "does not exist" in capsys.readouterr().out


def test_a_dry_run_that_could_not_look_exits_non_zero(home: Path, capsys):
    (home / "library/docs.json").write_text("{ not json")

    assert cli.main(["--content", "--create", "--dry-run"]) == 1

    assert "docs.json" in capsys.readouterr().out


def test_check_creates_nothing_when_nothing_is_there(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))

    assert cli.main(["--check"]) == 1

    assert list(tmp_path.iterdir()) == []


def test_the_terminal_interface_does_not_log_over_itself(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    monkeypatch.setattr(cli, "run_tui", lambda: 0)

    cli.main(["--tui"])

    assert root.handlers == []


def test_the_installed_command_starts():
    command = Path(sys.executable).with_name("icon-manager")
    if not command.exists():
        pytest.skip("the project is not installed in this environment")

    result = subprocess.run([command, "--help"], capture_output=True, text=True, check=False)

    assert result.returncode == 0
    assert "--content" in result.stdout
