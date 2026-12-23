"""Settings from the environment, validated at start-up so that a bad setup fails before the first tool call."""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx2

DEFAULT_API_URL = "https://pdf-api.valintix.com"
DEFAULT_TIMEOUT_S = 180.0
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
_TRUE, _FALSE = frozenset({"1", "true", "yes", "on"}), frozenset({"", "0", "false", "no", "off"})


class ConfigError(Exception):
    """The environment is incomplete or contradictory; the message says what to change."""


@dataclass(frozen=True)
class Settings:
    """Validated configuration of one server process."""

    api_key: str = field(repr=False)  # never in a repr, so never in a log line or traceback
    api_url: str = DEFAULT_API_URL
    file_roots: tuple[Path, ...] = ()
    allow_delete: bool = False
    timeout_s: float = DEFAULT_TIMEOUT_S

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Read `AYEPDF_*`. The API's older names `SFPDF_API_KEY` and `SFPDF_API_URL` work as well."""
        env = os.environ if env is None else env
        api_key = _aliased(env, "API_KEY")
        if not api_key:
            raise ConfigError("AYEPDF_API_KEY is not set; create a key on the AyePDF account page and export it.")
        if api_key.startswith("${"):  # otherwise the tools are listed as usual and only the first call fails
            raise ConfigError(
                f"AYEPDF_API_KEY is the text {api_key!r}: this application does not fill in variables. "
                "Put the key itself in its configuration and keep that file private."
            )
        if not (api_key.isascii() and api_key.isprintable()) or " " in api_key:
            raise ConfigError("AYEPDF_API_KEY contains spaces or unprintable characters; copy the key again.")
        return cls(
            api_key=api_key,
            api_url=_api_url(_aliased(env, "API_URL") or DEFAULT_API_URL),
            file_roots=_file_roots(env.get("AYEPDF_FILES_DIR", "")),
            allow_delete=_flag(env, "AYEPDF_ALLOW_DELETE"),
            timeout_s=_seconds(env.get("AYEPDF_TIMEOUT_S", "")),
        )


def _aliased(env: Mapping[str, str], suffix: str) -> str:
    """The value of `AYEPDF_<suffix>`, else of the older `SFPDF_<suffix>`; two different values are a mistake."""
    new, old = (env.get(f"{prefix}_{suffix}", "").strip() for prefix in ("AYEPDF", "SFPDF"))
    if new and old and new != old:
        raise ConfigError(f"AYEPDF_{suffix} and SFPDF_{suffix} are both set to different values; remove one of them.")
    return new or old


def _api_url(raw: str) -> str:
    """An https origin. Plain http is for loopback only: the API key travels in a header of every request."""
    try:
        url = httpx2.URL(raw)  # the parser that will also send the request, so both read the URL the same way
    except httpx2.InvalidURL:
        url = httpx2.URL("")
    secure = url.scheme == "https" or (url.scheme == "http" and url.host in _LOOPBACK)
    if not secure or not url.host or url.userinfo or url.query or url.fragment:
        raise ConfigError("AYEPDF_API_URL must be an https URL without credentials or query (http only for localhost).")
    return raw.rstrip("/")


def _file_roots(raw: str) -> tuple[Path, ...]:
    """The directories the server may read from and write to, separated like PATH. Empty: no local file access."""
    roots = []
    for entry in filter(None, (part.strip() for part in raw.split(os.pathsep))):
        path = Path(entry).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise ConfigError(f"AYEPDF_FILES_DIR: {entry!r} is not an existing directory with an absolute path.")
        roots.append(path.resolve())
    return tuple(roots)


def _flag(env: Mapping[str, str], name: str) -> bool:
    value = env.get(name, "").strip().lower()
    if value not in _TRUE | _FALSE:
        raise ConfigError(f"{name} must be 1 or 0.")
    return value in _TRUE


def _seconds(raw: str) -> float:
    if not raw.strip():
        return DEFAULT_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise ConfigError("AYEPDF_TIMEOUT_S must be a positive number of seconds.")
    return value
