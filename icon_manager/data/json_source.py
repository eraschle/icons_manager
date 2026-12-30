import json
from typing import Any

from icon_manager.data.base import Source
from icon_manager.interfaces.path import JsonFile
from icon_manager.problems import ConfigFileError


class JsonSource(Source[JsonFile, dict[str, Any]]):
    def read(self, source: JsonFile) -> dict[str, Any]:
        """Parse ``source``; an unreadable one is named in the error.

        utf-8-sig, because Windows editors like to add a byte order mark.
        """
        try:
            with open(source.path, encoding="utf-8-sig") as config_file:
                return json.load(config_file)
        except ValueError as ex:
            raise ConfigFileError(source.path, f"not valid JSON in UTF-8: {ex}") from ex

    def write(self, source: JsonFile, content: dict[str, Any]):
        with open(source.path, encoding="utf-8", mode="w") as config_file:
            json.dump(fp=config_file, obj=content, indent=4)
