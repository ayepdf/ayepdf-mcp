"""Command line: run the server, or try a tool without an MCP client."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult

from . import __version__
from .catalog import Catalog
from .client import AyePdfClient
from .config import ConfigError, Settings
from .server import build_server

HTTP_HOST = "127.0.0.1"  # not an option: whoever reaches the port spends the owner's credits


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ayepdf-mcp", description="MCP server for the AyePDF API (stdio by default).")
    parser.add_argument("--version", action="version", version=__version__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--http", action="store_true", help=f"serve streamable HTTP on http://{HTTP_HOST}:PORT/mcp")
    mode.add_argument("--list-tools", action="store_true", help="print the tools and exit; needs no API key")
    mode.add_argument("--call", metavar="TOOL", help="call one tool, print the result as JSON and exit")
    parser.add_argument("--port", type=int, default=8765, help="port for --http (default: 8765)")
    parser.add_argument("--args", default="{}", metavar="JSON", help="arguments for --call, as a JSON object")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of `ayepdf-mcp` (also installed as `sf-ayepdf-mcp`); returns the exit code."""
    options = _parser().parse_args(argv)
    try:
        # Listing calls nothing, so it works before there is a key; the other settings decide what is listed.
        no_key = {"AYEPDF_API_KEY": "unused", "SFPDF_API_KEY": ""}
        settings = Settings.from_env({**os.environ, **no_key} if options.list_tools else None)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    with AyePdfClient(settings) as client:
        catalog = Catalog.bundled(allow_delete=settings.allow_delete, local_files=bool(settings.file_roots))
        server = build_server(client, catalog)
        if options.list_tools:
            return _list_tools(server)
        if options.call:
            return _call(server, options.call, options.args)
        if options.http:
            server.run("streamable-http", host=HTTP_HOST, port=options.port)
        else:
            server.run("stdio")
    return 0


def _list_tools(server: MCPServer) -> int:
    for tool in asyncio.run(server.list_tools()):
        print(f"{tool.name}\n{tool.description}\n")
    return 0


def _call(server: MCPServer, tool: str, raw: str) -> int:
    try:
        arguments = json.loads(raw)
        if not isinstance(arguments, dict):
            raise ValueError("not an object")
    except ValueError as exc:
        print(f"error: --args is not a JSON object: {exc}", file=sys.stderr)
        return 2
    try:
        result = asyncio.run(server.call_tool(tool, arguments))
    except ToolError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    assert isinstance(result, CallToolResult)  # noqa: S101 - the other type is for tools that ask the user something
    print(json.dumps(result.structured_content, indent=2, ensure_ascii=False))
    return 0
