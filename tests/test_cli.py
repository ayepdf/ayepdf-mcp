"""The command line, in-process."""

import json
import runpy
import sys

import pytest
from conftest import KEY

from sf_ayepdf_mcp import __version__, cli


@pytest.fixture
def env(clean_env, stub):
    clean_env.setenv("AYEPDF_API_KEY", KEY)
    clean_env.setenv("AYEPDF_API_URL", stub.url)
    return clean_env


def test_version(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == __version__


def test_list_tools_needs_no_key(clean_env, capsys):
    assert cli.main(["--list-tools"]) == 0
    assert "- pdf.merge: Use to combine" in capsys.readouterr().out


def test_missing_key_stops_at_the_start(clean_env, capsys):
    assert cli.main([]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""  # stdout belongs to the protocol
    assert "AYEPDF_API_KEY is not set" in captured.err


def test_call_prints_json(env, capsys):
    assert cli.main(["--call", "account", "--args", '{"operation": "account.get"}']) == 0
    assert json.loads(capsys.readouterr().out)["output"]["plan"] == "free"


def test_a_refused_call_prints_the_reason(env, capsys):
    arguments = json.dumps({"operation": "jobs.get"})
    assert cli.main(["--call", "jobs", "--args", arguments]) == 1
    assert "jobs.get needs job_id" in capsys.readouterr().err


@pytest.mark.parametrize("raw", ["{", "[]"])
def test_call_arguments_must_be_a_json_object(env, capsys, raw):
    assert cli.main(["--call", "account", "--args", raw]) == 2
    assert "not a JSON object" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "expected"),
    [([], (("stdio",), {})), (["--http", "--port", "9"], (("streamable-http",), {"host": "127.0.0.1", "port": 9}))],
)
def test_transport(env, monkeypatch, argv, expected):
    started = []
    monkeypatch.setattr("mcp.server.mcpserver.MCPServer.run", lambda self, *a, **kw: started.append((a, kw)))
    assert cli.main(argv) == 0
    assert started == [expected]


def test_python_dash_m(clean_env, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["sf_ayepdf_mcp", "--list-tools"])
    with pytest.raises(SystemExit) as stop:
        runpy.run_module("sf_ayepdf_mcp", run_name="__main__")
    assert stop.value.code == 0
