"""Shared fixtures: a loopback stand-in for the API, and settings that never read the developer's environment."""

import json
import socket
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from sf_ayepdf_mcp.client import AyePdfClient
from sf_ayepdf_mcp.config import Settings

KEY = "sfp_live_not-a-real-key"
LIMIT = 1000
ACCOUNT = {
    "ok": True,
    "operation": "account.get",
    "request_id": "req_1",
    "output": {"plan": "free", "limits": {"max_upload_bytes": LIMIT}},
    "usage": {"credits": 0, "remaining": 5},
}


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return int(probe.getsockname()[1])


@dataclass
class Seen:
    """One request as it arrived at the stub."""

    method: str
    path: str
    headers: dict[str, str]
    body: Any


@dataclass
class Stub:
    """Answers `/v1/account` and echoes a success envelope for the rest, unless `reply` holds something else."""

    url: str = ""
    seen: list[Seen] = field(default_factory=list)
    reply: tuple[int, dict[str, str], bytes] | None = None

    def answer(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.reply = (status, headers or {}, raw)

    @property
    def last(self) -> Seen:
        return self.seen[-1]


@pytest.fixture
def stub() -> Iterator[Stub]:
    state = Stub()

    class Handler(BaseHTTPRequestHandler):
        def _handle(self) -> None:
            raw = self.rfile.read(int(self.headers.get("content-length", 0)))
            headers = {k.lower(): v for k, v in self.headers.items()}
            state.seen.append(Seen(self.command, self.path, headers, json.loads(raw) if raw else None))
            if state.reply and self.path != "/v1/account":
                status, extra, body = state.reply
            else:
                url = "/v1/files/fil_1?sig=abc"
                ok = {"ok": True, "output": {"url": url, "files": [{"url": url}], "text": "/v1/files/x"}}
                status, extra, body = 200, {}, json.dumps(ACCOUNT if self.path == "/v1/account" else ok).encode()
            self.send_response(status)
            for name, value in extra.items():
                self.send_header(name, value)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_DELETE = _handle

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """The directory the server may use; its parent is out of bounds."""
    path = tmp_path / "root"
    path.mkdir()
    return path


@pytest.fixture
def make_client(stub: Stub, root: Path) -> Iterator[Callable[..., AyePdfClient]]:
    clients: list[AyePdfClient] = []

    def make(**overrides: Any) -> AyePdfClient:
        settings = Settings(**{"api_key": KEY, "api_url": stub.url, "file_roots": (root,), "timeout_s": 5} | overrides)
        clients.append(AyePdfClient(settings).__enter__())
        return clients[-1]

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """No AyePDF setting of the developer's shell can reach a test."""
    for prefix in ("AYEPDF", "SFPDF"):
        for name in ("API_KEY", "API_URL", "FILES_DIR", "ALLOW_DELETE", "TIMEOUT_S"):
            monkeypatch.delenv(f"{prefix}_{name}", raising=False)
    return monkeypatch
