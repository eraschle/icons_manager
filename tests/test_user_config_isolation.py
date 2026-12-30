"""User configurations are processed in parallel and must not share state."""

from unittest.mock import Mock

import pytest

from icon_manager.config.user import UserConfig
from icon_manager.content.controller.icon_file import IconFileController
from icon_manager.content.controller.rules_apply import RulesApplyController
from icon_manager.library.controller import IconLibraryController
from icon_manager.services import app_service
from icon_manager.services.app_service import IconsAppService


@pytest.mark.parametrize("controller", [RulesApplyController, IconFileController, IconLibraryController])
def test_controllers_do_not_share_their_stateful_builder(controller):
    first = controller(Mock(spec=UserConfig))
    second = controller(Mock(spec=UserConfig))

    assert first.builder is not second.builder


OPERATIONS = [
    ("async_find_and_apply_matches", "find_and_apply"),
    ("async_find_existing_content", "find_existing"),
    ("async_delete_icon_settings", "delete_setting"),
]


@pytest.mark.parametrize("operation, delegate", OPERATIONS)
def test_parallel_operation_works_on_a_single_core(monkeypatch, operation, delegate):
    monkeypatch.setattr(app_service.os, "cpu_count", lambda: 1)
    service = IconsAppService(Mock())
    service.services = [Mock()]

    getattr(service, operation)()

    getattr(service.services[0], delegate).assert_called_once_with()


@pytest.mark.parametrize("operation, delegate", OPERATIONS)
def test_failing_configuration_is_logged_and_does_not_stop_the_others(caplog, operation, delegate):
    service = IconsAppService(Mock())
    service.services = [Mock(), Mock()]
    service.services[0].user_config.name = "broken.config"
    getattr(service.services[0], delegate).side_effect = OSError("disk gone")

    getattr(service, operation)()

    getattr(service.services[1], delegate).assert_called_once_with()
    assert "broken.config" in caplog.text
    assert "Traceback" in caplog.text
