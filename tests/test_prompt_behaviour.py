"""The questions loading a configuration can ask, and who answers them.

The interactive path - asking where the user configs live, offering to look
somewhere else, naming a new one - had no test at all, because driving
``input()`` from a test means patching a built-in. With the question stated
by the application and answered by whoever is asked, a test can say what it
expects to be asked and what it answers.
"""

import json
from pathlib import Path

import pytest

from icon_manager.config.app import AppConfigFactory
from icon_manager.data.json_source import JsonSource
from icon_manager.interfaces.path import ConfigFile
from icon_manager.interfaces.prompt import (
    NoPrompt,
    PromptNotAvailableError,
    ScriptedPrompt,
)
from icon_manager.rules.factory.manager import ExcludeManagerFactory
from tests.conftest import write_json


def app_config(folder: Path, user_configs: str | None) -> ConfigFile:
    content = {} if user_configs is None else {"user_configs": user_configs}
    path = write_json(folder / AppConfigFactory.APP_CONFIG_NAME, content)
    return ConfigFile(str(path))


def user_config_file(path: Path, library: Path, workspace: Path) -> Path:
    return write_json(
        path,
        {"config": {"icons_path": str(library), "search_folders": [{"path": str(workspace)}]}},
    )


def factory(prompt) -> AppConfigFactory:
    return AppConfigFactory(JsonSource(), ExcludeManagerFactory(JsonSource()), prompt)


class TestScriptedPrompt:
    def test_it_answers_in_order(self):
        prompt = ScriptedPrompt("/first", True, "a-name")

        assert prompt.ask_for_folder("where?") == "/first"
        assert prompt.confirm("really?") is True
        assert prompt.ask_for_name("called?") == "a-name"

    def test_it_records_what_it_was_asked(self):
        prompt = ScriptedPrompt("/x")

        prompt.ask_for_folder("where are the configs?", information="the saved path is gone")

        # the information is what explains the question, so it is what is recorded
        assert prompt.asked == ["the saved path is gone"]

    def test_running_out_of_answers_is_an_error(self):
        prompt = ScriptedPrompt("/only-one")
        prompt.ask_for_folder("where?")

        with pytest.raises(AssertionError, match="no answer left"):
            prompt.ask_for_folder("and now?")

    def test_answering_a_yes_no_with_a_path_is_an_error(self):
        prompt = ScriptedPrompt("/a-path")

        with pytest.raises(AssertionError, match="was asked for bool"):
            prompt.confirm("really?")


class TestNoPromptRefusesInsteadOfHanging:
    @pytest.mark.parametrize(
        "ask",
        [
            lambda prompt: prompt.ask_for_folder("where?"),
            lambda prompt: prompt.ask_for_name("called?"),
            lambda prompt: prompt.confirm("really?"),
        ],
        ids=["folder", "name", "confirm"],
    )
    def test_every_question_raises(self, ask):
        with pytest.raises(PromptNotAvailableError):
            ask(NoPrompt("--check"))

    def test_the_error_says_what_was_asked_and_for_what(self):
        with pytest.raises(PromptNotAvailableError) as caught:
            NoPrompt("--check").ask_for_folder("where?", information="no path is configured")

        assert caught.value.what_for == "--check"
        assert caught.value.question == "no path is configured"
        assert "--check" in str(caught.value)


class TestLoadingAConfigurationWithoutAPath:
    """What used to be four input() calls inside AppConfigFactory."""

    def test_an_empty_path_is_asked_for(self, tmp_path: Path, library: Path, workspace: Path):
        configs = tmp_path / "configs"
        user_config_file(configs / "me.config", library, workspace)
        prompt = ScriptedPrompt(str(configs))

        config = factory(prompt).create(app_config(tmp_path, user_configs=""))

        assert [user.name for user in config.user_configs] == ["me.config"]
        assert "No path for the user configuration exists" in prompt.asked[0]

    def test_a_path_that_no_longer_exists_is_asked_for_again(self, tmp_path: Path, library: Path, workspace: Path):
        configs = tmp_path / "configs"
        user_config_file(configs / "me.config", library, workspace)
        prompt = ScriptedPrompt(str(configs))

        config = factory(prompt).create(app_config(tmp_path, user_configs=str(tmp_path / "gone")))

        assert [user.name for user in config.user_configs] == ["me.config"]
        assert "does NOT exists" in prompt.asked[0]

    def test_the_answer_is_written_back_to_the_app_config(self, tmp_path: Path, library: Path, workspace: Path):
        configs = tmp_path / "configs"
        user_config_file(configs / "me.config", library, workspace)
        file = app_config(tmp_path, user_configs="")

        factory(ScriptedPrompt(str(configs))).create(file)

        stored = json.loads(Path(file.path).read_text(encoding="utf-8"))
        assert stored["user_configs"] == str(configs)

    def test_an_empty_folder_offers_to_look_elsewhere(self, tmp_path: Path, library: Path, workspace: Path):
        empty, configs = tmp_path / "empty", tmp_path / "configs"
        empty.mkdir()
        user_config_file(configs / "me.config", library, workspace)
        # yes, change the folder -> then the new path
        prompt = ScriptedPrompt(True, str(configs))

        config = factory(prompt).create(app_config(tmp_path, user_configs=str(empty)))

        assert [user.name for user in config.user_configs] == ["me.config"]
        assert "Change path" in prompt.asked[0]

    def test_declining_the_change_creates_a_template_under_the_asked_name(self, tmp_path: Path):
        empty = tmp_path / "empty"
        empty.mkdir()
        # no, keep the folder -> then the name for the new config
        prompt = ScriptedPrompt(False, "mine")

        with pytest.raises(ValueError, match="No search folders are specified"):
            factory(prompt).create(app_config(tmp_path, user_configs=str(empty)))

        # the template is written even though the run then has nothing usable
        assert (empty / "mine.config").is_file()
        assert (empty / AppConfigFactory.EXCLUDE_NAME).is_file()

    def test_an_empty_name_is_asked_for_again(self, tmp_path: Path):
        empty = tmp_path / "empty"
        empty.mkdir()
        prompt = ScriptedPrompt(False, "", "second-try")

        with pytest.raises(ValueError, match="No search folders are specified"):
            factory(prompt).create(app_config(tmp_path, user_configs=str(empty)))

        assert (empty / "second-try.config").is_file()


class TestLoadingAConfigurationWithNobodyToAsk:
    """What --check, a scheduled run or CI gets instead of a hang."""

    def test_a_missing_path_is_refused_with_the_question(self, tmp_path: Path):
        with pytest.raises(PromptNotAvailableError, match="No path for the user configuration"):
            factory(NoPrompt("--check")).create(app_config(tmp_path, user_configs=""))

    def test_an_empty_folder_is_refused(self, tmp_path: Path):
        empty = tmp_path / "empty"
        empty.mkdir()

        with pytest.raises(PromptNotAvailableError, match="Change path"):
            factory(NoPrompt("--check")).create(app_config(tmp_path, user_configs=str(empty)))

    def test_a_sound_configuration_needs_no_prompt_at_all(self, tmp_path: Path, library: Path, workspace: Path):
        configs = tmp_path / "configs"
        user_config_file(configs / "me.config", library, workspace)

        config = factory(NoPrompt("--check")).create(app_config(tmp_path, user_configs=str(configs)))

        assert [user.name for user in config.user_configs] == ["me.config"]
