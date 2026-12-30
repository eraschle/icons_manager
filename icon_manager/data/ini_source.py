import codecs
from collections.abc import Iterable

from icon_manager.data.base import Source
from icon_manager.interfaces.path import FileModel


def _encoding_of(raw: bytes) -> str:
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return "utf-8-sig"


class TextLineSource(Source[FileModel, Iterable[str]]):
    """Reads and writes a text file as a sequence of lines.

    Typed to FileModel rather than DesktopIniFile: nothing here is specific
    to desktop.ini, and importing that type made the data layer depend on
    the content layer above it.

    A desktop.ini comes in several encodings: Windows writes UTF-16 with a
    byte order mark, older programs the ANSI code page. Reading therefore
    never fails on the encoding - the caller looks for an ASCII marker, and a
    foreign file must not stop a run over thousands of folders.

    Written as plain ASCII where that is enough, otherwise as UTF-16 with a
    byte order mark: without one Windows reads the ANSI code page, so an icon
    path with an umlaut in UTF-8 would point at a file that does not exist.

    Lines are returned without their terminator and written with
    one each, so a file survives a read/write round trip unchanged - read
    kept the newlines while write re-joined them, which appended a blank
    line on every rewrite.
    """

    def read(self, source: FileModel) -> Iterable[str]:
        with open(source.path, "rb") as file:
            raw = file.read()
        return raw.decode(_encoding_of(raw), errors="replace").splitlines()

    def write(self, source: FileModel, content: Iterable[str]) -> None:
        text = "".join(f"{line}\n" for line in content)
        with open(source.path, mode="w", encoding="ascii" if text.isascii() else "utf-16") as file:
            file.write(text)
