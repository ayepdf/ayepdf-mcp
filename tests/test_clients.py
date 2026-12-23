"""The configuration examples of the README, used as they are by the real MCP clients on this machine (Linux).

    AYEPDF_TEST_CLIENTS=1 uv run pytest -m clients --no-cov

Each client runs with an empty home directory, so no account, setting or approval of the developer is read or changed.
A client that is not installed is skipped. The API key is made up; no operation is called.
"""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import tomllib
import urllib.request
from pathlib import Path

import pytest
import yaml
from conftest import free_port
from test_protocol import COMMAND
from websockets.sync.client import connect

pytestmark = [
    pytest.mark.clients,
    pytest.mark.skipif(not os.environ.get("AYEPDF_TEST_CLIENTS"), reason="AYEPDF_TEST_CLIENTS is not set"),
]

README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
KEY = "sfp_live_made-up-for-the-client-test"


def example(client: str, language: str) -> str:
    """The first code block after the heading of `client`."""
    found = re.search(rf"^\*\*{re.escape(client)}\*\*.*?```{language}\n(.*?)```", README, re.DOTALL | re.MULTILINE)
    assert found, f"the README has no {language} example for {client}"
    return found[1]


class Desk:
    """A home directory, and a `sf-ayepdf-mcp` on the PATH that records what a client sends to the real server."""

    def __init__(self, base: Path) -> None:
        self.home, self.project, self.files = base / "home", base / "project", base / "files"
        for path in (self.home, self.project, self.files, base / "bin"):
            path.mkdir()
        self.log = base / "log"
        shim = base / "bin/sf-ayepdf-mcp"
        shim.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "key=%s files=%s\\n" "$AYEPDF_API_KEY" "$AYEPDF_FILES_DIR" >> "{self.log}"\n'
            f'tee -a "{self.log}" | "{COMMAND}"\n'
        )
        shim.chmod(0o755)
        self.env = {
            "PATH": f"{shim.parent}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "LANG": "C.UTF-8",
            "AYEPDF_API_KEY": KEY,
        }

    def fill(self, text: str) -> str:
        """The only change to an example: a directory that exists."""
        return text.replace("/home/me/documents", str(self.files))

    def run(self, *command: str, **options) -> str:
        done = subprocess.run(
            command, cwd=self.project, env=self.env, capture_output=True, text=True, timeout=90, **options
        )
        return done.stdout + done.stderr

    def used(self) -> bool:
        """A client started the server with the right key and asked for the tools."""
        log = self.log.read_text() if self.log.exists() else ""
        return f"key={KEY} " in log and '"tools/list"' in log

    def wait_until_used(self, seconds: float = 60) -> None:
        deadline = time.monotonic() + seconds
        while not self.used():
            assert time.monotonic() < deadline, (
                self.log.read_text() if self.log.exists() else "the server never started"
            )
            time.sleep(0.5)

    def knows_the_files_dir(self) -> bool:
        return f"files={self.files}\n" in self.log.read_text()


@pytest.fixture
def desk(tmp_path):
    return Desk(tmp_path)


def program(*candidates: str) -> str:
    """The first installed one. A path where a name is ambiguous: other tools also install a `cursor-agent`."""
    found = next(filter(None, map(shutil.which, candidates)), None)
    return found or pytest.skip(f"{candidates[0]} is not installed")


def test_claude_code(desk):
    claude = program("claude")
    server = json.loads(desk.fill(example("Claude Code", "json")))["mcpServers"]["ayepdf"]
    desk.run(claude, "mcp", "add-json", "ayepdf", json.dumps(server), "--scope", "user")
    assert "Connected" in desk.run(claude, "mcp", "list")
    assert f"key={KEY} files={desk.files}" in desk.log.read_text()  # `mcp list` connects, but does not ask for tools


def test_codex(desk):
    codex = program("codex")
    config = desk.fill(example("Codex", "toml"))
    assert tomllib.loads(config)
    (desk.home / ".codex").mkdir()
    (desk.home / ".codex/config.toml").write_text(config)
    process = subprocess.Popen(
        [codex, "app-server"], cwd=desk.project, env=desk.env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        for message in (
            {"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test", "version": "1"}}},
            {"method": "initialized"},
            {"id": 2, "method": "mcpServerStatus/list", "params": {}},
        ):
            process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        answer = next(line for line in process.stdout if json.loads(line).get("id") == 2)
    finally:
        process.terminate()
        process.communicate(timeout=10)
    assert len(json.loads(answer)["result"]["data"][0]["tools"]) == 9
    assert desk.used()
    assert desk.knows_the_files_dir()


def test_hermes(desk):
    hermes = program("hermes")
    config = desk.fill(example("Hermes", "yaml"))
    assert yaml.safe_load(config)
    (desk.home / ".hermes").mkdir()
    (desk.home / ".hermes/config.yaml").write_text(config)
    (desk.home / ".hermes/.env").write_text(f"AYEPDF_API_KEY={desk.env.pop('AYEPDF_API_KEY')}\n")
    assert "Tools discovered: 9" in desk.run(hermes, "mcp", "test", "ayepdf")
    assert desk.used()
    assert desk.knows_the_files_dir()


def cursor_config(desk: Desk, *, key: str) -> dict:
    return json.loads(desk.fill(example("Claude Code", "json")).replace("${AYEPDF_API_KEY}", key))


def test_cursor_cli(desk):
    """The CLI does not fill in variables, so the README says to write the key itself."""
    cursor = program("/usr/bin/cursor-agent")
    config = cursor_config(desk, key=KEY)
    project = re.sub(r"[^a-zA-Z0-9]+", "-", str(desk.project)).strip("-")
    approvals = desk.home / ".cursor/projects" / project / "mcp-approvals.json"
    approvals.parent.mkdir(parents=True)
    # What the CLI stores when the user approves the server.
    approved = json.dumps(
        {"path": str(desk.project), "server": config["mcpServers"]["ayepdf"]}, separators=(",", ":")
    ).encode()
    approvals.write_text(json.dumps([f"ayepdf-{hashlib.sha256(approved).hexdigest()[:16]}"]))
    (desk.home / ".cursor/mcp.json").write_text(json.dumps(config))
    assert "Tools for ayepdf (9)" in desk.run(cursor, "mcp", "list-tools", "ayepdf", stdin=subprocess.DEVNULL)
    assert desk.used()
    assert desk.knows_the_files_dir()


@pytest.fixture
def screen(desk):
    """An invisible screen; `start(*command)` runs an application on it and returns its debugging port."""
    xvfb = program("Xvfb")
    read, write = os.pipe()
    processes = [subprocess.Popen([xvfb, "-displayfd", str(write), "-screen", "0", "1400x900x24"], pass_fds=[write])]
    os.close(write)
    with os.fdopen(read) as pipe:
        display = pipe.readline().strip()

    def start(*command: str) -> int:
        port = free_port()
        # No session bus: the applications must not talk to the developer's desktop.
        env = desk.env | {"DISPLAY": f":{display}", "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
        options = [f"--user-data-dir={desk.home}/data", f"--extensions-dir={desk.home}/ext", "--password-store=basic"]
        options += ["--ozone-platform=x11", "--disable-workspace-trust", "--skip-welcome", "--no-sandbox"]
        command = [*command, *options, f"--remote-debugging-port={port}", str(desk.project)]
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        processes.append(subprocess.Popen(command, env=env, start_new_session=True, **quiet))
        return port

    yield start
    for process in reversed(processes):
        if process.args[0] == xvfb:
            process.terminate()
        else:
            os.killpg(process.pid, signal.SIGKILL)  # its profile is thrown away
        process.wait(20)


def test_cursor_editor(desk, screen):
    editor = program("/usr/share/cursor/cursor")
    (desk.home / ".cursor").mkdir()
    (desk.home / ".cursor/mcp.json").write_text(json.dumps(cursor_config(desk, key="${env:AYEPDF_API_KEY}")))
    screen(editor)
    desk.wait_until_used()
    assert desk.knows_the_files_dir()


class Window:
    """The first window of VS Code, operated with the keyboard."""

    KEYS = {"F1": 112, "Enter": 13, "ArrowDown": 40}

    def __init__(self, port: int) -> None:
        self.count = 0
        self.socket = self.until(lambda: self.connect(port))

    @staticmethod
    def until(probe, seconds: float = 60):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if result := probe():
                    return result
            except OSError:
                pass
            time.sleep(0.3)
        raise TimeoutError

    @staticmethod
    def connect(port: int):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as answer:
            pages = [target for target in json.load(answer) if "workbench" in target["url"]]
        return connect(pages[0]["webSocketDebuggerUrl"], max_size=None).__enter__() if pages else None

    def send(self, method: str, **params):
        self.count += 1
        self.socket.send(json.dumps({"id": self.count, "method": method, "params": params}))
        while (answer := json.loads(self.socket.recv(timeout=20))).get("id") != self.count:
            pass
        return answer["result"]

    def evaluate(self, expression: str):
        return self.send("Runtime.evaluate", expression=expression, returnByValue=True)["result"].get("value")

    def press(self, key: str) -> None:
        for kind in ("rawKeyDown", "keyUp"):
            code = self.KEYS[key]
            self.send("Input.dispatchKeyEvent", type=kind, key=key, code=key, windowsVirtualKeyCode=code)

    def type(self, text: str) -> None:
        self.send("Input.insertText", text=text)

    def choose(self, label: str) -> None:
        """Move down the open list, which may still be loading, until a row that starts with `label` has the focus."""

        def focused() -> bool:
            row = self.evaluate("document.querySelector('.quick-input-widget .monaco-list-row.focused')?.ariaLabel")
            if (row or "").startswith(label):
                return True
            self.press("ArrowDown")
            return False

        try:
            self.until(focused, 30)
        except TimeoutError:
            pytest.fail(
                f"no {label!r} in: " + str(self.evaluate("document.querySelector('.quick-input-widget').innerText"))
            )
        self.press("Enter")


def test_vs_code(desk, screen):
    editor = program("/usr/share/code/code", "/opt/visual-studio-code/code")
    (desk.project / ".vscode").mkdir()
    (desk.project / ".vscode/mcp.json").write_text(example("VS Code", "json"))
    del desk.env["AYEPDF_API_KEY"]  # VS Code asks for it
    window = Window(screen(editor))
    window.until(lambda: window.evaluate("!!document.querySelector('.monaco-workbench .explorer-folders-view')"))
    time.sleep(3)  # the commands of the chat extension are registered after the window is drawn
    window.press("F1")
    window.until(lambda: window.evaluate("!!document.querySelector('.quick-input-widget input')"))
    window.type("MCP: List Servers")
    window.choose("MCP: List Servers")
    window.choose("Show locally")
    window.choose("ayepdf")
    window.choose("Start Server")
    window.until(lambda: window.evaluate("document.querySelector('.quick-input-widget input')?.type === 'password'"))
    window.type(KEY)
    window.press("Enter")
    desk.wait_until_used()
