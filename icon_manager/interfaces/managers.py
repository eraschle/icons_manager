import logging
from abc import abstractmethod
from collections.abc import Iterable, Sequence
from typing import Generic, TypeVar

from icon_manager.rules.base import (ISingleRule, Operator, RuleAttribute,
                                     RuleProtocol)

log = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=object, contravariant=True)


class IRuleController(Generic[TModel], RuleProtocol[TModel]):
    """Base protocol for anything that decides whether an entry is allowed.

    Notes
    -----
    Every member is abstract, so a subclass that fails to implement one
    cannot be instantiated. A bare ``...`` body would instead be inherited
    as a silent no-op returning ``None``.
    """

    operator: Operator

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def is_empty(self) -> bool:
        ...

    @abstractmethod
    def clean_empty(self) -> None: ...

    @abstractmethod
    def is_allowed(self, entry: TModel) -> bool: ...

    @abstractmethod
    def setup_rules(self, values: Iterable[str]) -> None: ...


class IAttributeRuleController(IRuleController[TModel]):
    attribute: RuleAttribute
    operator: Operator
    rules: Sequence[ISingleRule]

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def is_empty(self) -> bool: ...

    @abstractmethod
    def clean_empty(self) -> None: ...

    @abstractmethod
    def is_allowed(self, entry: TModel) -> bool: ...

    @abstractmethod
    def setup_rules(self, values: Iterable[str]) -> None: ...


class IConfigRuleController(IRuleController[TModel]):
    operator: Operator
    controllers: Sequence[IAttributeRuleController]

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def is_empty(self) -> bool: ...

    @abstractmethod
    def clean_empty(self) -> None:
        ...

    @abstractmethod
    def is_allowed(self, entry: TModel) -> bool: ...

    @abstractmethod
    def setup_rules(self, values: Iterable[str]) -> None:
        ...


class IConfigManager(IRuleController[TModel]):

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def is_empty(self) -> bool:
        ...

    @abstractmethod
    def clean_empty(self) -> None:
        ...

    @abstractmethod
    def is_allowed(self, entry: TModel) -> bool:
        ...

    @abstractmethod
    def setup_rules(self, values: Iterable[str]) -> None:
        ...
