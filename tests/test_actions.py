from unittest.mock import Mock

import pytest

from icon_manager.config.user import UserConfig
from icon_manager.interfaces.actions import Action
from icon_manager.interfaces.path import PathModel


class _RecordingAction(Action[PathModel]):
    def __init__(self, config, entries):
        super().__init__(config, entries, "Recorded")
        self.executed: list[PathModel] = []

    def can_execute(self, entry: PathModel) -> bool:
        return True

    def execute_action(self, entry: PathModel) -> None:
        self.executed.append(entry)


def _entry(is_file: bool = True) -> PathModel:
    entry = Mock(spec=PathModel)
    entry.is_file.return_value = is_file
    entry.is_dir.return_value = not is_file
    return entry


class TestAsyncExecute:
    @pytest.fixture
    def user_config(self):
        config = Mock(spec=UserConfig)
        config.name = "test_config"
        return config

    def test_async_execute_without_entries_does_nothing(self, user_config):
        action = _RecordingAction(user_config, [])

        action.async_execute()

        assert action.executed == []
        assert action.any_executed() is False

    def test_async_execute_runs_every_entry(self, user_config):
        entries = [_entry(), _entry(), _entry()]
        action = _RecordingAction(user_config, entries)

        action.async_execute()

        assert sorted(map(id, action.executed)) == sorted(map(id, entries))
        assert set(map(id, action.files)) == set(map(id, entries))

    def test_async_execute_without_config_does_not_fail(self):
        entries = [_entry(is_file=False)]
        action = _RecordingAction(None, entries)

        action.async_execute()

        assert action.folders == entries
