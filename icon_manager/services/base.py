from abc import abstractmethod
from collections.abc import Iterable
from typing import Protocol

from icon_manager.config.user import UserConfig
from icon_manager.rules.manager import ExcludeManager


class IConfigService(Protocol):
    """Protocol for configuration service operations.

    This protocol defines the service-level operations for managing the
    complete icon configuration workflow of a single user configuration.
    It covers creating settings, managing exclude filters, and coordinating
    the various icon management operations.

    The service acts as the main orchestrator for icon management tasks,
    coordinating between different controllers and managers.

    Notes
    -----
    This protocol deliberately does not extend ``IConfigHandler``. A service
    *coordinates* a handler rather than being one: its settings entry point
    (``create_icon_settings``) crawls the icon library itself and takes no
    arguments, whereas ``IConfigHandler.create_settings`` receives an already
    crawled content mapping. ``IconLibraryController`` is the real
    ``IConfigHandler``, and the service delegates to it.

    Every method is abstract, so a subclass that fails to implement one
    cannot be instantiated. Declaring them with a bare ``...`` body instead
    would make the missing method a silent no-op returning ``None``.
    """

    user_config: UserConfig

    @abstractmethod
    def create_icon_settings(self) -> None:
        """Crawl the icon library and build the icon settings.

        Notes
        -----
        Unlike :meth:`IConfigHandler.create_settings` this method performs
        the crawling itself and therefore takes no content argument.
        """
        ...

    @abstractmethod
    def create_icon_configs(self) -> None:
        """Create configuration files for icons that don't have them."""
        ...

    @abstractmethod
    def update_icon_configs(self) -> None:
        """Update all icon configuration files with template data."""
        ...

    @abstractmethod
    def delete_icon_configs(self) -> None:
        """Delete all icon configuration files."""
        ...

    @abstractmethod
    def archive_library(self) -> None:
        """Archive empty settings in the library."""
        ...

    @abstractmethod
    def update_before_and_after(self, before_and_after: Iterable[str]) -> None:
        """Update before/after configuration values.

        Parameters
        ----------
        before_and_after : Iterable[str]
            Iterable of before/after configuration values that should be
            merged with existing settings.

        Notes
        -----
        These values are typically used for rule filtering and icon
        application timing configuration.
        """
        ...

    @abstractmethod
    def set_exclude_manager(self, exclude: ExcludeManager) -> None:
        """Set the exclude manager for filtering operations.

        Parameters
        ----------
        exclude : ExcludeManager
            ExcludeManager instance that defines which folders and files
            should be excluded from icon operations.

        Notes
        -----
        The exclude manager should be configured with appropriate
        rules before being set on the service.
        """
        ...

    @abstractmethod
    def find_and_apply(self) -> None:
        """Find matching folders and apply icon configurations.

        Notes
        -----
        This method performs the core icon management workflow:

        1. Crawls through configured search directories
        2. Applies exclude rules to filter unwanted folders
        3. Matches folders against icon rules
        4. Creates and applies icon configurations

        This is typically the main operation for applying icons to folders.
        """
        ...

    @abstractmethod
    def find_existing(self) -> None:
        """Find and catalog existing icon content.

        Notes
        -----
        This method scans for existing desktop.ini files, icon folders,
        and icon files that were previously created by the icon manager.
        It builds internal catalogs of existing content for management
        operations like cleanup or re-application.
        """
        ...

    @abstractmethod
    def re_apply_icons(self) -> None:
        """Re-apply icons to previously configured folders.

        Notes
        -----
        This method finds folders that already have icon configurations
        and re-applies the icon settings. Useful for updating existing
        configurations after rule or icon changes.
        """
        ...

    @abstractmethod
    def delete_setting(self) -> None:
        """Delete all icon-related content.

        Notes
        -----
        This method removes all desktop.ini files, icon folders, and
        icon files that were created by the icon manager. It effectively
        cleans up all traces of icon management from the file system.
        """
        ...


class IServiceProtocol(Protocol):
    """Protocol for high-level service operations.

    This protocol defines the interface for application-level services
    that coordinate multiple configuration services. It provides methods
    for batch operations across multiple user configurations and manages
    the overall application workflow.

    Implementations typically manage collections of IConfigService instances
    and coordinate operations across them.
    """

    @abstractmethod
    def create_settings(self) -> None:
        """Create settings for all managed configurations.

        Notes
        -----
        This method initializes settings for all user configurations
        managed by the service. It typically delegates to individual
        configuration services to create their respective settings.
        """
        ...

    @abstractmethod
    def create_library_configs(self) -> None:
        """Create library configuration files.

        Notes
        -----
        This method creates configuration templates and files for
        the icon library across all managed configurations. It ensures
        that all necessary configuration files exist for proper operation.
        """
        ...

    @abstractmethod
    def update_library_configs(self) -> None:
        """Update existing library configuration files.

        Notes
        -----
        This method applies updates to existing library configuration
        files to ensure they have the latest structure and settings.
        Useful when the application configuration format changes.
        """
        ...

    @abstractmethod
    def delete_library_configs(self) -> None:
        """Delete all library configuration files.

        Notes
        -----
        This method removes all library configuration files across
        all managed configurations. Used for cleanup or reset operations.
        """
        ...

    @abstractmethod
    def archive_icons_and_configs(self) -> None:
        """Archive unused icons and configuration files.

        Notes
        -----
        This method identifies unused or empty icon configurations
        and moves them to archive locations. Helps maintain a clean
        library by removing unused resources.
        """
        ...

    @abstractmethod
    def find_and_apply_matches(self, overwrite: bool) -> None:
        """Find and apply icon matches across all configurations.

        Parameters
        ----------
        overwrite : bool
            Whether to overwrite existing icon configurations.
            If True, existing configurations will be replaced.
            If False, existing configurations will be preserved.

        Notes
        -----
        This method coordinates the icon application process across
        all managed user configurations, applying the specified
        overwrite policy consistently.
        """
        ...

    @abstractmethod
    def find_existing_content(self) -> None:
        """Find existing icon content across all configurations.

        Notes
        -----
        This method scans for existing icon-related content across
        all managed user configurations. It builds a comprehensive
        catalog of existing desktop.ini files, icon folders, and
        icon files for management purposes.
        """
        ...

    @abstractmethod
    def re_apply_matched_icons(self) -> None:
        """Re-apply icons to previously matched folders.

        Notes
        -----
        This method re-applies icon configurations to folders that
        were previously processed by the icon manager. Useful for
        refreshing configurations after icon library updates or
        rule changes across all managed configurations.
        """
        ...

    @abstractmethod
    def delete_icon_settings(self) -> None:
        """Delete all icon settings and related content.

        Notes
        -----
        This method performs a comprehensive cleanup by removing
        all icon-related settings, files, and configurations across
        all managed user configurations. It effectively resets the
        system to a clean state.
        """
        ...
