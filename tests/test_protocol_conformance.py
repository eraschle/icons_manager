"""Guard against protocol methods being inherited as silent no-ops.

The interface classes in this project are ``typing.Protocol`` subclasses that
are also used as explicit base classes. That combination has a trap: a method
declared with a bare ``...`` body is inherited by the subclass as a real
method that does nothing and returns ``None``.

A caller using the documented interface name then gets no ``AttributeError``
and no work done. Commit 97fff04 renamed several implementation methods
without renaming the protocol declarations, and these stubs hid the breakage
for the whole test suite, which reported "called 0 times" instead of an
obvious signature error.

Marking the declarations ``@abstractmethod`` makes a missing implementation
fail at instantiation instead. These tests check that the project keeps doing
that.
"""

import inspect

import pytest

from icon_manager.content.controller.desktop import DesktopIniController
from icon_manager.content.controller.icon_file import IconFileController
from icon_manager.content.controller.icon_folder import IconFolderController
from icon_manager.content.controller.rules_apply import RulesApplyController
from icon_manager.interfaces.controller import IConfigHandler, ISettingsHandler
from icon_manager.interfaces.managers import (
    IAttributeRuleController,
    IConfigManager,
    IConfigRuleController,
    IRuleController,
)
from icon_manager.library.controller import IconLibraryController
from icon_manager.rules.base import IFilterRule, ISingleRule
from icon_manager.rules.manager import AttributeRuleHandler, ConfigRuleController, ExcludeManager, RuleManager
from icon_manager.services.app_service import IconsAppService
from icon_manager.services.base import IConfigService, IServiceProtocol
from icon_manager.services.config_service import ConfigService

PROTOCOLS = [
    IConfigHandler,
    IConfigManager,
    IConfigRuleController,
    IConfigService,
    IAttributeRuleController,
    IFilterRule,
    IRuleController,
    IServiceProtocol,
    ISettingsHandler,
    ISingleRule,
]

IMPLEMENTERS = [
    AttributeRuleHandler,
    ConfigRuleController,
    ConfigService,
    DesktopIniController,
    ExcludeManager,
    IconFileController,
    IconFolderController,
    IconLibraryController,
    IconsAppService,
    RuleManager,
    RulesApplyController,
]


def _is_stub(func) -> bool:
    """True when the callable's body is nothing but ``...`` or ``pass``."""
    try:
        source = inspect.getsource(func)
    except (OSError, TypeError):
        return False
    body = source.split(":", 1)[-1]
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    lines = [line for line in lines if not line.startswith(('"""', "'''"))]
    return bool(lines) and lines[-1] in ("...", "pass") or (
        bool(lines) and lines[-1].endswith("...")
    )


def _declared_members(protocol) -> dict:
    """Public methods and properties the protocol declares itself."""
    members = {}
    for name, value in vars(protocol).items():
        if name.startswith("_"):
            continue
        func = value.fget if isinstance(value, property) else value
        if inspect.isfunction(func):
            members[name] = func
    return members


@pytest.mark.parametrize("protocol", PROTOCOLS, ids=lambda p: p.__name__)
def test_protocol_stubs_are_abstract(protocol):
    """Every stub declaration must be abstract, so it cannot be inherited."""
    leaked = [
        name
        for name, func in _declared_members(protocol).items()
        if _is_stub(func) and not getattr(func, "__isabstractmethod__", False)
    ]
    assert not leaked, (
        f"{protocol.__name__} declares {leaked} with a '...' body but without "
        "@abstractmethod. A subclass that does not implement them inherits a "
        "silent no-op returning None instead of failing."
    )


@pytest.mark.parametrize("impl", IMPLEMENTERS, ids=lambda c: c.__name__)
def test_implementers_inherit_no_stub(impl):
    """No implementer may rely on a protocol's stub body for real behaviour."""
    leaked = []
    for name in dir(impl):
        if name.startswith("_"):
            continue
        owner = next((k for k in impl.__mro__ if name in k.__dict__), None)
        if owner is None or owner is impl or owner not in PROTOCOLS:
            continue
        value = owner.__dict__[name]
        func = value.fget if isinstance(value, property) else value
        if inspect.isfunction(func) and _is_stub(func):
            leaked.append(f"{name} (declared by {owner.__name__})")
    assert not leaked, (
        f"{impl.__name__} does not implement {leaked}; calling them silently "
        "does nothing and returns None."
    )


def test_config_service_matches_its_protocol():
    """ConfigService must provide every operation IConfigService declares.

    This is the specific divergence that commit 97fff04 introduced: the
    protocol kept find_and_apply_matches / find_existing_content /
    delete_content while the implementation was renamed to find_and_apply /
    find_existing / delete_setting.
    """
    for name in _declared_members(IConfigService):
        assert hasattr(ConfigService, name), (
            f"IConfigService declares {name!r} but ConfigService does not "
            "implement it."
        )
