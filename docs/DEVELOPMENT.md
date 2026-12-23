# Development

```bash
uv sync
uv run ruff format . && uv run ruff check .
uv run mypy
uv run pytest
```

## Tests

| File | Kind | Proves |
|---|---|---|
| `test_config.py` | unit | settings, aliases, refusals |
| `test_catalog.py` | contract | every operation has a valid schema that accepts its own example |
| `test_local_files.py` | unit, security, property-based | the file boundary holds |
| `test_client.py` | integration | requests as they arrive at a loopback HTTP server; all error paths |
| `test_server.py` | integration | the tools as an MCP client sees them, in-process |
| `test_cli.py` | unit | the command line |
| `test_protocol.py` | protocol | the installed command as a subprocess, over stdio and HTTP |
| `test_e2e.py` | end to end | every operation against the real API |

The offline tests need no key and no network, and fail below 100% branch coverage. The end-to-end tests are skipped unless
you point them at a checkout of the API:

```bash
AYEPDF_API_CHECKOUT=~/Code/sf-pdf-api uv run pytest -m e2e --no-cov
```

They start that API with an empty database and made-up secrets, take about a minute and a half, and touch no live service.
The checkout needs the API's system packages (Tesseract for OCR). The five `ai.*` operations are tested up to the AI
provider: the local API has none, so a real AI answer is not covered.

## A new version of the API

```bash
uv run python scripts/sync_openapi.py ~/Code/sf-pdf-api
uv run python scripts/generate_tools_doc.py
uv run pytest
AYEPDF_API_CHECKOUT=~/Code/sf-pdf-api uv run pytest -m e2e --no-cov
```

New operations become available without a code change. Before you release, check two things:

- Does a new operation return a secret or destroy something? Then add it to `NEVER_EXPOSED` in `catalog.py`, or put it behind
  a setting like `files.delete`.
- Does it take a file in a new way? `takes_file_object` and `takes_file_string` recognise a property called `base64` and a
  string whose description mentions base64.

## Release

Raise `version` in `pyproject.toml`, run `uv lock` and `uv build`, and test the wheel:

```bash
uvx --from dist/sf_ayepdf_mcp-*.whl sf-ayepdf-mcp --version
```
