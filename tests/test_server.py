"""The tools as an MCP client sees them, connected in-process."""

import asyncio

import pytest
from mcp import Client

from sf_ayepdf_mcp.catalog import Catalog
from sf_ayepdf_mcp.server import build_server

FAMILIES = {"account", "ai", "barcodes", "convert", "files", "forms", "jobs", "pdf"}


@pytest.fixture
def mcp(make_client):
    """Run `use(client)` against a server built with the given options."""

    def run(use, *, allow_delete=False, local_files=True, **settings):
        server = build_server(
            make_client(**settings), Catalog.bundled(allow_delete=allow_delete), local_files=local_files
        )

        async def session():
            async with Client(server) as client:
                return await use(client)

        return asyncio.run(session())

    return run


def tools(mcp, **options):
    result = mcp(lambda client: client.list_tools(), **options)
    return {tool.name: tool for tool in result.tools}


def test_one_tool_per_family_plus_describe(mcp):
    assert set(tools(mcp)) == FAMILIES | {"describe_operation"}


def test_a_family_tool_lists_its_operations_and_accepts_only_those(mcp):
    tool = tools(mcp)["forms"]
    names = ["forms.create", "forms.fields", "forms.fill"]
    assert tool.input_schema["properties"]["operation"]["enum"] == names
    assert all(f"- {name}: Use to" in tool.description for name in names)


def test_the_tool_list_stays_small_enough_for_a_context_window(mcp):
    size = sum(len(tool.model_dump_json(by_alias=True, exclude_none=True)) for tool in tools(mcp).values())
    assert size < 16_000  # characters, about 4000 tokens


def test_hints_tell_a_client_what_needs_confirmation(mcp):
    read_only = {name for name, tool in tools(mcp).items() if tool.annotations.read_only_hint}
    assert read_only == {"account", "jobs", "describe_operation"}
    assert not tools(mcp)["files"].annotations.destructive_hint


def test_delete_appears_only_when_allowed(mcp):
    def operations(**options):
        return tools(mcp, **options)["files"].input_schema["properties"]["operation"]["enum"]

    assert operations() == ["files.upload", "files.download"]
    assert "files.delete" in operations(allow_delete=True)
    assert tools(mcp, allow_delete=True)["files"].annotations.destructive_hint


def test_call_returns_structured_data(mcp, stub):
    result = mcp(
        lambda client: client.call_tool("pdf", {"operation": "pdf.info", "params": {"source": {"file_id": "f"}}})
    )
    assert not result.is_error
    assert result.structured_content["output"]["url"].startswith(stub.url)


def test_params_may_be_left_out(mcp):
    result = mcp(lambda client: client.call_tool("account", {"operation": "account.get"}))
    assert result.structured_content["output"]["plan"] == "free"


def test_describe(mcp):
    result = mcp(lambda client: client.call_tool("describe_operation", {"operation": "pdf.merge"}))
    assert result.structured_content["endpoint"] == "POST /v1/pdf/merge"
    assert result.structured_content["params"]["required"] == ["sources"]


@pytest.mark.parametrize(
    ("tool", "arguments", "reason"),
    [
        ("pdf", {"operation": "pdf.info", "params": {"source": {"path": "/etc/passwd"}}}, "outside the directories"),
        ("files", {"operation": "files.delete", "params": {"file_id": "f"}}, "Input should be"),
        ("account", {"operation": "account.rotate_webhook_secret"}, "Input should be"),
        ("describe_operation", {"operation": "admin.keys.create"}, "Input should be"),
        ("pdf", {"operation": "ai.ask"}, "Input should be"),
    ],
)
def test_refusals_reach_the_agent_with_their_reason_and_never_the_api(mcp, stub, tool, arguments, reason):
    result = mcp(lambda client: client.call_tool(tool, arguments))
    assert result.is_error
    assert reason in result.content[0].text
    assert stub.seen == []
