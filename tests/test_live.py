"""The installed MCP command against a deployed AyePDF API, with a real key. Spends 3 credits.

    AYEPDF_LIVE_KEY=sfp_live_... uv run pytest -m live --no-cov

AYEPDF_LIVE_URL selects another environment than production.
"""

import asyncio
import os

import httpx2
import pytest
from mcp import Client, StdioServerParameters
from test_protocol import COMMAND, environment

from sf_ayepdf_mcp.config import DEFAULT_API_URL

KEY = os.environ.get("AYEPDF_LIVE_KEY", "")
URL = os.environ.get("AYEPDF_LIVE_URL", DEFAULT_API_URL)
pytestmark = [pytest.mark.live, pytest.mark.skipif(not KEY, reason="AYEPDF_LIVE_KEY is not set")]


def credits(account):
    return account["output"]["subscription_credits"] + account["output"]["pack_credits"]


def test_a_document_is_made_read_and_downloaded_and_the_credits_add_up(root):
    server = StdioServerParameters(
        command=COMMAND, env=environment(URL, root) | {"AYEPDF_API_KEY": KEY, "AYEPDF_ALLOW_DELETE": "1"}
    )

    async def session():
        async with Client(server) as client:

            async def call(operation, params=None):
                arguments = {"operation": operation, "params": params or {}}
                result = await client.call_tool(operation.partition(".")[0], arguments)
                assert not result.is_error, result.content[0].text
                assert KEY not in str(result)
                return result.structured_content

            before = await call("account.get")
            made = await call("convert.markdown-to-pdf", {"markdown": "# Live test"})
            file_id = made["output"]["file_id"]
            shared = httpx2.get(made["output"]["url"])  # the signed link needs no key
            saved = await call("files.download", {"file_id": file_id, "save_to": "live.pdf"})
            text = await call("convert.pdf-to-text", {"source": {"path": "live.pdf"}})
            await call("files.delete", {"file_id": file_id})
            return before, made, shared, saved, text, await call("account.get")

    before, made, shared, saved, text, after = asyncio.run(session())
    content = (root / "live.pdf").read_bytes()
    assert content.startswith(b"%PDF-")
    assert shared.content == content
    assert saved["output"]["bytes"] == len(content)
    assert "Live test" in str(text["output"])
    spent = made["usage"]["credits"] + text["usage"]["credits"]
    assert spent > 0
    assert credits(before) - credits(after) == spent


def test_a_wrong_key_is_refused_with_a_reason(root):
    server = StdioServerParameters(command=COMMAND, env=environment(URL, root))

    async def session():
        async with Client(server) as client:
            return await client.call_tool("account", {"operation": "account.get"})

    result = asyncio.run(session())
    assert result.is_error
    assert "unauthorized" in result.content[0].text
