"""HTTP client for the AyePDF API: one operation in, one response envelope out."""

from __future__ import annotations

import json
import re
import uuid
from types import TracebackType
from typing import Any, Self

import httpx2

from . import __version__
from .catalog import DOWNLOAD, IDEMPOTENCY_HEADER, Operation
from .config import Settings
from .errors import AyePdfError
from .local_files import LocalFiles, inline_local_files

Envelope = dict[str, Any]

_PATH_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
_IDEMPOTENCY_KEY = re.compile(r"[ -~]{1,128}")


class _LostAnswer(AyePdfError):
    """The API may have done the work, but its answer did not arrive. The API's own errors are not of this type."""


class AyePdfClient:
    """Calls operations with the configured key. Safe to share between threads."""

    def __init__(self, settings: Settings) -> None:
        self._files = LocalFiles(settings.file_roots)
        self._origin = settings.api_url
        self._cached_upload_limit = 0  # 0 = unknown; filled from account.get when a file may exceed it
        # Redirects stay off: following one would hand the Authorization header to wherever it points.
        self._http = httpx2.Client(
            base_url=settings.api_url,
            timeout=settings.timeout_s,
            follow_redirects=False,
            # Plain http means loopback; a proxy from the environment would receive the key unencrypted.
            trust_env=settings.api_url.startswith("https:"),
            headers={
                "Authorization": f"Bearer {settings.api_key}",
                "User-Agent": f"ayepdf-mcp/{__version__}",
            },
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None) -> None:
        self._http.close()

    def call(self, op: Operation, params: dict[str, Any], idempotency_key: str | None = None) -> Envelope:
        """Run `op` and return the API's envelope, with absolute download URLs.

        Every operation that costs credits carries an idempotency key, generated when the caller gives none. If the
        answer gets lost, the error names the key: repeating the call with it does not charge a second time.
        """
        if op.id == DOWNLOAD:
            return self._download(op, params)
        if not op.idempotent:
            if idempotency_key is not None:
                raise AyePdfError(f"{op.id} does not take an idempotency_key; leave it out.")
            return self._run(op, params, {})
        key = f"mcp-{uuid.uuid4()}" if idempotency_key is None else idempotency_key
        if not _IDEMPOTENCY_KEY.fullmatch(key):
            raise AyePdfError("An idempotency_key has 1 to 128 printable ASCII characters.")
        try:
            return self._run(op, params, {IDEMPOTENCY_HEADER: key})
        except _LostAnswer as exc:
            hint = f'Repeat the same call with idempotency_key "{key}" to avoid being charged twice.'
            raise AyePdfError(f"{exc} {hint}") from exc

    def _run(self, op: Operation, params: dict[str, Any], headers: dict[str, str]) -> Envelope:
        envelope: Envelope = self._absolute_urls(_envelope(self._send(op, params, headers)))
        return envelope

    def _download(self, op: Operation, params: dict[str, Any]) -> Envelope:
        """Write the file to disk: its bytes are of no use in a model's context."""
        params = dict(params)
        if "save_to" not in params:
            raise AyePdfError("files.download needs save_to, a path inside AYEPDF_FILES_DIR.")
        target = self._files.reserve(params.pop("save_to"))
        response = self._send(op, params, {})
        if not response.is_success:
            _envelope(response)
        self._files.write(target, response.content)
        content_type = response.headers.get("content-type", "application/octet-stream")
        return {
            "ok": True,
            "operation": op.id,
            "output": {
                "saved_to": str(target),
                "bytes": len(response.content),
                "content_type": content_type,
            },
        }

    def _send(self, op: Operation, params: dict[str, Any], headers: dict[str, str]) -> httpx2.Response:
        path, rest = _fill_path(op, params)
        body = query = None
        if op.has_body:
            body = inline_local_files(rest, op.params, lambda raw: self._files.read(raw, self._plan_upload_limit))
        else:
            query = _query(op, rest)
        return self._request(op.method, path, headers=headers, json=body, params=query)

    def _request(self, method: str, path: str, **options: Any) -> httpx2.Response:
        try:
            return self._http.request(method, path, **options)
        except httpx2.HTTPError as exc:
            reason = "did not answer in time" if isinstance(exc, httpx2.TimeoutException) else "could not be reached"
            raise _LostAnswer(f"The AyePDF API {reason} ({type(exc).__name__}).") from exc

    def _plan_upload_limit(self, size: int) -> int:
        """Bytes the current plan accepts.

        Refreshed only when `size` exceeds the cached value (the plan may have been upgraded).
        """
        if size > self._cached_upload_limit:
            account = _envelope(self._request("GET", "/v1/account"))
            self._cached_upload_limit = int(account["output"]["limits"]["max_upload_bytes"])
        return self._cached_upload_limit

    def _absolute_urls(self, node: Any) -> Any:
        """The API returns signed URLs relative to itself; only this client knows the origin."""
        if isinstance(node, dict):
            return {
                key: self._origin + value
                if key == "url" and isinstance(value, str) and value.startswith("/v1/files/")
                else self._absolute_urls(value)
                for key, value in node.items()
            }
        if isinstance(node, list):
            return [self._absolute_urls(item) for item in node]
        return node


def _fill_path(op: Operation, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """(path, remaining params). An id with a slash or dots could reach another endpoint, so it is refused."""
    path, rest = op.path, dict(params)
    for name in op.path_params:
        value = rest.pop(name, None)
        if not isinstance(value, str) or not _PATH_SEGMENT.fullmatch(value):
            raise AyePdfError(f"{op.id} needs {name}, an id of letters, digits, _ and -.")
        path = path.replace(f"{{{name}}}", value)
    return path, rest


def _query(op: Operation, params: dict[str, Any]) -> dict[str, Any]:
    """The API ignores unknown query parameters, which would hide a typo; it rejects them in a body by itself."""
    if unknown := params.keys() - op.params["properties"].keys():
        raise AyePdfError(f"{op.id} has no parameter {', '.join(sorted(unknown))}.")
    return {name: value for name, value in params.items() if value is not None}


def _envelope(response: httpx2.Response) -> Envelope:
    """The decoded success envelope; an error envelope becomes an exception that keeps the API's own code and advice."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or "ok" not in body:
        # A 5xx page is from a proxy in front of the API; anything else that is not an envelope is another website.
        advice = "try again later" if response.is_server_error else "check AYEPDF_API_URL"
        raise _LostAnswer(f"The AyePDF API sent an unexpected answer (HTTP {response.status_code}); {advice}.")
    if response.is_success and body["ok"]:
        return body
    error = body.get("error")
    if not isinstance(error, dict):
        raise _LostAnswer(
            f"The AyePDF API sent an unexpected answer (HTTP {response.status_code}); check AYEPDF_API_URL."
        )
    details = f" details={json.dumps(error['details'])}" if error.get("details") else ""
    raise AyePdfError(f"{error.get('code')}: {error.get('message')}{details} request_id={body.get('request_id')}")
