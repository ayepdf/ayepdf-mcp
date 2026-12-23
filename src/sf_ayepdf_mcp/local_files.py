"""Local file access, confined to the directories the user configured.

An agent may be steered by the text of a document it just read. Without a boundary, "merge ~/.ssh/id_ed25519" would
upload a private key, so there is no access at all until `AYEPDF_FILES_DIR` names a directory.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .catalog import Schema, takes_file_object, takes_file_string, variants
from .errors import AyePdfError


class LocalFiles:
    """Reads and writes files below `roots`; every other path is refused."""

    def __init__(self, roots: tuple[Path, ...]) -> None:
        self.roots = roots

    def _confined(self, raw: object) -> Path:
        """The real location of `raw`, with symlinks and `..` resolved before the check. Relative: to the first root."""
        if not self.roots:
            raise AyePdfError("Local files are switched off; set AYEPDF_FILES_DIR, or use url, file_id or base64.")
        if not isinstance(raw, str) or not raw or "\0" in raw:
            raise AyePdfError("A local path must be a non-empty string.")
        path = (self.roots[0] / raw).resolve()
        if not any(path.is_relative_to(root) for root in self.roots):
            raise AyePdfError(f"{raw!r} is outside the directories in AYEPDF_FILES_DIR.")
        return path

    def read(self, raw: object, max_bytes: Callable[[int], int]) -> tuple[str, bytes]:
        """(name, content). `max_bytes(size)` is the upload limit; it is checked before the file is loaded."""
        path = self._confined(raw)
        if not path.is_file():
            raise AyePdfError(f"{raw!r} does not exist or is not a regular file.")
        size = path.stat().st_size
        limit = max_bytes(size)
        if size > limit:
            raise AyePdfError(f"{raw!r} has {size} bytes; the limit of your plan is {limit} bytes.")
        try:
            return path.name, path.read_bytes()
        except OSError as exc:
            raise AyePdfError(f"{raw!r} could not be read: {exc.strerror}.") from exc

    def reserve(self, raw: object) -> Path:
        """Check a destination before anything is downloaded; `write` still refuses to overwrite."""
        path = self._confined(raw)
        if path.exists():
            raise AyePdfError(f"{raw!r} already exists; choose another name.")
        if not path.parent.is_dir():
            raise AyePdfError(f"The directory of {raw!r} does not exist.")
        return path

    @staticmethod
    def write(path: Path, content: bytes) -> None:
        """Create `path`. Mode `x` makes "never overwrite" hold even if the file appeared since `reserve`."""
        try:
            with path.open("xb") as handle:
                handle.write(content)
        except OSError as exc:
            raise AyePdfError(f"{path.name!r} could not be written: {exc.strerror}.") from exc


def inline_local_files(value: Any, schema: Schema, read: Callable[[object], tuple[str, bytes]]) -> Any:
    """Copy `value` with each `{"path": ...}` replaced by the file's content.

    The schema decides where a path is a path. A form field that happens to be called `path`, or a property with that
    name in the JSON Schema for `ai.extract`, must reach the API untouched.
    """
    if isinstance(value, list):
        items: Schema = next((v["items"] for v in variants(schema) if "items" in v), {})
        return [inline_local_files(item, items, read) for item in value]
    if not isinstance(value, dict):
        return value
    if takes_file_string(schema) and value.keys() == {"path"}:
        return _encode(read(value["path"])[1])
    target = next((v for v in variants(schema) if "properties" in v), {})
    if takes_file_object(target) and "path" in value:
        name, content = read(value["path"])
        rest = {key: item for key, item in value.items() if key != "path"}
        return {"filename": name, **rest, "base64": _encode(content)}
    properties = target.get("properties", {})
    return {key: inline_local_files(item, properties.get(key, {}), read) for key, item in value.items()}


def _encode(content: bytes) -> str:
    return base64.b64encode(content).decode("ascii")
