"""Reading files for a caller that is only trusted with some folders."""

import os
import stat
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from .errors import SpecError

STEP_SUFFIXES = (".step", ".stp")
CHECK_SUFFIXES = (".yaml", ".yml")


class NotAllowedError(SpecError):
    """The file is outside the allowed folders, too large or of the wrong kind."""


@dataclass(frozen=True)
class AllowedFile:
    path: Path  # where it really is, with every link followed
    content: bytes


class AllowedFolders:
    """Reads files inside the given folders, and nothing else.

    A file is read once, here, and later steps work on that copy. Otherwise it
    could be swapped for a link to somewhere else after it had been checked.
    """

    def __init__(self, folders: Iterable[str | os.PathLike[str]]) -> None:
        given = [Path(os.path.abspath(folder)) for folder in folders]
        if not given:
            raise NotAllowedError("at least one folder must be allowed")
        for folder in given:
            if not folder.is_dir():
                raise NotAllowedError(f"cannot allow {folder}: there is no such folder")
        self.folders = tuple(Path(os.path.realpath(folder)) for folder in given)
        # A path may be written with the name the folder was given, or its real one.
        self._names = (*given, *self.folders)

    def read(self, path: str | os.PathLike[str], suffixes: Collection[str], max_bytes: int) -> AllowedFile:
        """Read a file. A relative path starts from the first allowed folder."""
        text = os.fspath(path)
        if not text.strip() or "\0" in text:
            raise NotAllowedError(f"not a file name: {text!r}")
        wanted = Path(os.path.abspath(self.folders[0] / text))
        # This comes before anything touches the disk. On Windows, only looking at
        # a network path such as \\host\share sends the user's credentials there.
        # The message is the same whether or not the file exists.
        if not any(wanted.is_relative_to(name) for name in self._names):
            raise self._outside(text)
        real = Path(os.path.realpath(wanted))
        if not self._holds(real):
            raise self._outside(text)
        if real.suffix.lower() not in suffixes:
            raise NotAllowedError(f"{text}: expected a file ending in {' or '.join(suffixes)}")
        return AllowedFile(real, self._read(real, text, max_bytes))

    def _read(self, real: Path, text: str, max_bytes: int) -> bytes:
        # Without NONBLOCK, opening a named pipe would wait for ever. NOFOLLOW and
        # BINARY do not exist on every system.
        flags = os.O_RDONLY
        for name in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY", "O_CLOEXEC"):
            flags |= getattr(os, name, 0)
        try:
            descriptor = os.open(real, flags)
        except FileNotFoundError as error:
            raise NotAllowedError(f"file not found: {text}") from error
        except OSError as error:
            raise NotAllowedError(f"cannot read {text}: {error.strerror}") from error
        with os.fdopen(descriptor, "rb") as file:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise NotAllowedError(f"{text} is not an ordinary file")
            # A folder on the way may have become a link since the path was checked.
            now = Path(os.path.realpath(real))
            if not self._holds(now) or not os.path.samestat(info, os.stat(now)):
                raise self._outside(text)
            content = file.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise NotAllowedError(f"{text} is larger than the limit of {max_bytes / 1e6:g} MB")
        return content

    def _holds(self, real: Path) -> bool:
        return any(real.is_relative_to(folder) for folder in self.folders)

    def _outside(self, text: str) -> NotAllowedError:
        allowed = ", ".join(map(str, self.folders))
        return NotAllowedError(
            f"{text} is outside the allowed folders ({allowed}). "
            "Only the person who starts the server can allow more, with --allow-dir"
        )
