import logging
from collections.abc import Iterable, Sequence

from icon_manager.config.user import UserConfig
from icon_manager.helpers.resource import icon_setting_template_path
from icon_manager.interfaces.actions import DeleteAction
from icon_manager.interfaces.builder import FileCrawlerBuilder, ModelBuilder
from icon_manager.interfaces.path import File, FileModel, JsonFile, PathModel
from icon_manager.library.models import ArchiveFolder, IconFile, IconSetting, LibraryIconFile
from icon_manager.plan import AppliedChange, Change, Outcome, Plan, PlannedChange, Result
from icon_manager.rules.factory.manager import RuleManagerFactory
from icon_manager.rules.manager import RuleManager

log = logging.getLogger(__name__)


class RuleManagerBuilder(FileCrawlerBuilder[RuleManager]):
    """Builder for creating RuleManager instances from files."""

    def __init__(self, factory: RuleManagerFactory | None = None) -> None:
        """Initialize RuleManagerBuilder with a factory.

        Args:
            factory: Factory for creating RuleManager instances. A fresh one
                is built when omitted; it caches the config template, so it
                must not be shared between user configurations.
        """
        self.factory = factory or RuleManagerFactory()

    def can_build_file(self, file: File) -> bool:
        """Check if file can be built into a RuleManager.

        Args:
            file: File to check.

        Returns:
            True if file is a JSON file, False otherwise.
        """
        return JsonFile.is_model(file.path)

    def build_file_model(self, file: File) -> RuleManager | None:
        """Build a RuleManager from a file.

        Args:
            file: File to build from.

        Returns:
            RuleManager instance or None if creation fails.
        """
        return self.factory.create(JsonFile(file.path))


class LibraryIconFileBuilder(FileCrawlerBuilder[LibraryIconFile]):
    """Builder for creating LibraryIconFile instances from files."""

    def can_build_file(self, file: File) -> bool:
        """Check if file can be built into a LibraryIconFile.

        Args:
            file: File to check.

        Returns:
            True if file is a valid icon file, False otherwise.
        """
        return LibraryIconFile.is_model(file.name)

    def build_file_model(self, file: File) -> LibraryIconFile | None:
        """Build a LibraryIconFile from a file.

        Args:
            file: File to build from.

        Returns:
            LibraryIconFile instance or None if creation fails.
        """
        return LibraryIconFile(file.path)


class IconSettingBuilder(ModelBuilder[IconSetting]):
    """Builder for creating IconSetting instances from LibraryIconFile instances."""

    def __init__(
        self,
        icon_builder: LibraryIconFileBuilder | None = None,
        config_builder: RuleManagerBuilder | None = None,
    ) -> None:
        """Initialize IconSettingBuilder with builders for icons and configurations.

        Args:
            icon_builder: Builder for creating LibraryIconFile instances.
            config_builder: Builder for creating RuleManager instances.
        """
        super().__init__()
        self.icon_builder = icon_builder or LibraryIconFileBuilder()
        self.config_builder = config_builder or RuleManagerBuilder()
        self.rule_configs: dict[str, RuleManager] = {}

    def update_rules(self, rules: Iterable[File]):
        """Update rule configurations from rule files.

        Args:
            rules: Iterable of rule files to process.
        """
        rule_configs = self.config_builder.build_models(rules)
        for rule in rule_configs:
            self.rule_configs[rule.name] = rule

    def build_icons(self, files: Iterable[File]) -> list[LibraryIconFile]:
        """Build LibraryIconFile instances from icon files.

        Args:
            files: Iterable of icon files to build.

        Returns:
            List of LibraryIconFile instances.
        """
        return self.icon_builder.build_models(files)

    def get_rule_manager(self, model: LibraryIconFile) -> RuleManager | None:
        """Get rule manager for a library icon file.

        Args:
            model: LibraryIconFile to get rule manager for.

        Returns:
            RuleManager instance or None if not found.
        """
        return self.rule_configs.get(model.name_wo_extension, None)

    def can_build(self, entry: PathModel) -> bool:
        """Whether ``entry`` is a library icon that has a rule config.

        Args:
            entry: PathModel to check.

        Returns:
            True for a LibraryIconFile with an associated config.
        """
        if not isinstance(entry, LibraryIconFile):
            return False
        return self.get_rule_manager(entry) is not None

    def build_model(self, node: PathModel) -> IconSetting | None:
        """Pair a library icon with its rule config.

        Args:
            node: the LibraryIconFile to build from.

        Returns:
            IconSetting instance, or None if the icon has no config.
        """
        if not isinstance(node, LibraryIconFile):
            return None
        config = self.get_rule_manager(node)
        if config is None:
            return None
        return IconSetting(node, config)

    def update_config(self, setting: IconSetting, template_file: JsonFile) -> None:
        """Update configuration for an icon setting.

        Args:
            setting: IconSetting to update.
            template_file: Template file to use for updates.
        """
        config = setting.manager.config
        self.config_builder.factory.update(config, template_file)


class IconLibraryController:
    """Controller for managing icon library operations.

    This controller handles the creation, management, and archiving of icon settings,
    including their associated configuration files and rule management.
    """

    icons_extensions = [
        IconFile.extension(with_point=False),
        JsonFile.extension(with_point=False),
    ]

    def __init__(self, user_config: UserConfig, builder: IconSettingBuilder | None = None) -> None:
        self.builder = builder or IconSettingBuilder()
        self.user_config = user_config
        self.library_icons: Iterable[LibraryIconFile] = []
        self._settings: list[IconSetting] = []

    def settings(self, clean_empty: bool = True) -> Sequence[IconSetting]:
        """Get icon settings with optional filtering.

        Args:
            clean_empty: Whether to filter out empty settings.

        Returns:
            Sequence of IconSetting instances.
        """
        if clean_empty:
            return list(filter(lambda ico: not ico.is_empty(), self._settings))
        return self._settings

    def create_icon_settings(self, before_or_after: Iterable[str]) -> Sequence[IconSetting]:
        """Create icon settings with before/after configuration.

        Args:
            before_or_after: Iterable of before/after settings.

        Returns:
            Sequence of configured IconSetting instances.
        """
        # settings = copy.deepcopy(self.settings(clean_empty=True))
        settings = self.settings(clean_empty=True)
        for setting in settings:
            setting.setup_rules(before_or_after)
        return settings

    def remove_archived_files(self, files: Iterable[File]) -> list[File]:
        library_path = self.user_config.icons_path
        archive = ArchiveFolder.get_archive_folder(library_path)
        return list(filter(lambda file: not archive.is_archive(file.path), files))

    def create_settings(self, content: dict[str, list[File]]):
        """Create settings from content dictionary.

        Args:
            content: Dictionary mapping file extensions to file lists.
        """
        rules = content.get(JsonFile.extension(with_point=False), [])
        rules = self.remove_archived_files(rules)
        self.builder.update_rules(rules=rules)
        icons = content.get(LibraryIconFile.extension(with_point=False), [])
        icons = self.remove_archived_files(icons)
        self.library_icons = self.builder.build_icons(icons)
        self._settings = self.builder.build_models(self.library_icons)
        self.clean_empty_rules()
        self._settings.sort(key=lambda ele: ele.order_key)

    def clean_empty_rules(self):
        """Clean empty rules from all settings."""
        for setting in self._settings:
            setting.manager.clean_empty()

    def create_icon_configs(self) -> Result:
        """Create configuration files for icons that don't have them."""
        template = JsonFile(icon_setting_template_path())
        changes: list[AppliedChange] = []
        for icon_file in self.library_icons:
            icon_config = icon_file.get_config()
            if icon_config.exists():
                continue
            changes.append(self._attempt(Change.CONFIG, icon_config.path, template.copy_to, icon_config))
        return Result("Create library configs", self.user_config.name, changes)

    def update_icon_configs(self) -> Result:
        """Update all icon configuration files with template data."""
        template = JsonFile(icon_setting_template_path())
        changes = [
            self._attempt(Change.CONFIG, setting.manager.config.path, self.builder.update_config, setting, template)
            for setting in self._settings
        ]
        return Result("Update library configs", self.user_config.name, changes)

    def delete_icon_configs(self) -> Result:
        """Delete all icon configuration files."""
        configs = [setting.manager.config for setting in self._settings]
        action = DeleteAction(None, configs)
        action.execute()
        if action.any_executed():
            log.info(action.get_log_message(RuleManager))
        return action.result("Delete library configs")

    def archive_library(self) -> Result:
        """Archive empty settings in the library."""
        changes: list[AppliedChange] = []
        for setting in self._settings:
            if not setting.is_empty():
                continue
            for file in setting.archive_files():
                changes.append(self._attempt(Change.ARCHIVE, file.path, self.archive_file, file))
        return Result("Archive library", self.user_config.name, changes)

    @staticmethod
    def _attempt(change: Change, path: str, write, *args) -> AppliedChange:
        """Carry out one write and say how it turned out.

        The library wrote without an Action, so a failing copy ended the
        whole operation and the caller learned nothing about it.
        """
        try:
            write(*args)
        except Exception as ex:
            log.exception("%s: %s", path, ex)
            return AppliedChange(change, path, Outcome.FAILED, str(ex))
        return AppliedChange(change, path, Outcome.DONE)

    def archive_file(self, file: FileModel):
        """Archive a single file.

        Args:
            file: File to archive.
        """
        folder = self.get_archive_folder(file)
        archive = folder.get_archive_file(file)
        file.copy_to(archive)
        file.remove()

    def get_archive_folder(self, icon: FileModel):
        """Get or create archive folder for an icon.

        Args:
            icon: Icon file to get archive folder for.

        Returns:
            ArchiveFolder instance.
        """
        folder = ArchiveFolder.get_archive_folder(icon)
        if not folder.exists():
            folder.create()
        return folder

    # --- previews -------------------------------------------------------
    # Each reads the same state its operation writes from, so a dry run and
    # a real run cannot disagree about what would happen.

    def plan_create_icon_configs(self) -> Plan:
        changes = [
            PlannedChange(Change.CONFIG, icon.get_config().path, "a new rule config from the template")
            for icon in self.library_icons
            if not icon.get_config().exists()
        ]
        return Plan("Create library configs", self.user_config.name, changes)

    def plan_update_icon_configs(self) -> Plan:
        changes = [
            PlannedChange(Change.CONFIG, setting.manager.config.path, "refreshed from the template")
            for setting in self._settings
        ]
        return Plan("Update library configs", self.user_config.name, changes)

    def plan_delete_icon_configs(self) -> Plan:
        configs = [setting.manager.config for setting in self._settings]
        return DeleteAction(None, configs).plan("Delete library configs", self.user_config.name)

    def plan_archive_library(self) -> Plan:
        changes: list[PlannedChange] = []
        for setting in self._settings:
            if not setting.is_empty():
                continue
            for file in setting.archive_files():
                destination = ArchiveFolder.get_archive_folder(file).get_archive_path(file)
                changes.append(PlannedChange(Change.ARCHIVE, file.path, f"to {destination}"))
        return Plan("Archive library", self.user_config.name, changes)

    def setting_by_icon(self, icon: IconFile) -> IconSetting | None:
        """Find setting by icon file.

        Args:
            icon: Icon file to find setting for.

        Returns:
            IconSetting instance or None if not found.
        """
        for setting in self._settings:
            if setting.icon.name != icon.name:
                continue
            return setting
        return None
