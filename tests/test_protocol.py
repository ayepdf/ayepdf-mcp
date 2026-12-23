"""The installed command as a real subprocess, over both transports."""

import asyncio
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import httpx2
import pytest
from conftest import KEY, free_port
from mcp import Client, StdioServerParameters

COMMAND = shutil.which("sf-ayepdf-mcp") or pytest.fail("the package is not installed in this environment")


def environment(url: str, root: Path) -> dict[str, str]:
    """Only what the server needs: nothing of the developer's shell can redirect it to a live service."""
    return {
        "PATH": os.environ["PATH"],
        "AYEPDF_API_KEY": KEY,
        "AYEPDF_API_URL": url,
        "AYEPDF_FILES_DIR": str(root),
    }


async def exercise(client: Client) -> None:
    """List, describe, call with data back, and be refused with a reason."""
    listed = await client.list_tools()
    assert len(listed.tools) == 9
    described = await client.call_tool("describe_operation", {"operation": "pdf.info"})
    result = await client.call_tool("pdf", {"operation": "pdf.info", "params": described.structured_content["example"]})
    assert result.structured_content["output"]["files"]
    refused = await client.call_tool("pdf", {"operation": "pdf.info", "params": {"source": {"path": "/etc/passwd"}}})
    assert refused.is_error
    assert "outside the directories" in refused.content[0].text
    assert KEY not in str((listed, described, result, refused))


def test_stdio(stub, root):
    async def session():
        async with Client(StdioServerParameters(command=COMMAND, env=environment(stub.url, root))) as client:
            assert client.server_info.name == "sf-ayepdf-mcp"
            await exercise(client)

    asyncio.run(session())
    assert [seen.path for seen in stub.seen] == ["/v1/pdf/info"]


@pytest.fixture
def http_server(stub, root):
    port = free_port()
    process = subprocess.Popen([COMMAND, "--http", "--port", str(port)], env=environment(stub.url, root))
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    else:
        process.kill()
        pytest.fail("the HTTP server did not start")
    yield port
    process.terminate()
    process.wait(10)


def test_streamable_http(http_server):
    async def session():
        async with Client(f"http://127.0.0.1:{http_server}/mcp") as client:
            await exercise(client)

    asyncio.run(session())


def test_http_refuses_a_foreign_host_header(http_server):
    """DNS rebinding: a web page that resolves its own name to 127.0.0.1 must not spend the owner's credits."""
    answer = httpx2.post(f"http://127.0.0.1:{http_server}/mcp", headers={"Host": "evil.example"}, json={})
    assert answer.status_code == 421
