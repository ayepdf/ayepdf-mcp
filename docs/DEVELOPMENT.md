# Development

```bash
uv sync
env -u PYTHONPATH -u PYTHONHOME uv run ruff format . && env -u PYTHONPATH -u PYTHONHOME uv run ruff check .
env -u PYTHONPATH -u PYTHONHOME uv run mypy
env -u PYTHONPATH -u PYTHONHOME uv run pytest
```

Unset `PYTHONPATH` / `PYTHONHOME` when running under Hermes or another agent shell: those variables can
shadow this project's `.venv` and pull an older `mcp`, which makes `tools/list` look too large and fails
`test_the_tool_list_stays_small_enough_for_a_context_window` even though the code is fine.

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
| `test_docs.py` | documentation | README and `TOOLS.md` match the code |
| `test_e2e.py` | end to end | every operation against the real API, started locally |
| `test_live.py` | live | a deployed API with a real key; credits add up |
| `test_clients.py` | clients | the README examples in the real applications |

The offline tests need no key and no network, and fail below 100% branch coverage. The last three are skipped unless you
ask for them.

### Against the real API, locally

```bash
AYEPDF_API_CHECKOUT=~/Code/sf-pdf-api uv run pytest -m e2e --no-cov
```

They start that API with an empty database and made-up secrets, take about a minute and a half, and touch no live service.
The checkout needs the API's system packages (Tesseract for OCR).

Without an AI provider the five `ai.*` operations are tested up to the refusal "not configured". With a Mistral key (EU endpoint) or an OpenRouter key (`AYEPDF_E2E_OPENROUTER_KEY`) they
answer questions about a made-up invoice, and the test checks the facts in the answers. That costs a few cents:

```bash
AYEPDF_E2E_MISTRAL_KEY=... AYEPDF_API_CHECKOUT=~/Code/sf-pdf-api uv run pytest -m e2e --no-cov -k real_ai
```

### Against a deployed API

Spends 3 credits. Use a key that expires within an hour, with the scope `convert`, and revoke it afterwards.

```bash
AYEPDF_LIVE_KEY=sfp_live_... uv run pytest -m live --no-cov
```

`AYEPDF_LIVE_URL` selects another environment than production.

### In the real applications (Linux)

```bash
AYEPDF_TEST_CLIENTS=1 uv run pytest -m clients --no-cov
```

Claude Code, Codex, Hermes, the Cursor CLI, the Cursor editor and VS Code each get the example from the README, in an empty
home directory. The test passes when the application starts the server with the right key and asks for its tools. Applications
that are not installed are skipped; the two editors need `Xvfb`. Claude Desktop is not in this test: it starts MCP servers
only after you log in.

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

## Publish on PyPI

The package is private for now. The classifier `Private :: Do Not Upload` makes PyPI refuse it, so it cannot be published by
accident. The names `sf-ayepdf-mcp` and `ayepdf-mcp` were both free on 2026-12-24.

To publish, once the owner says so:

1. Choose a licence. Add a `LICENSE` file and `license = "..."` in `pyproject.toml`; without one, nobody may use the package.
2. Remove the classifier.
3. In `README.md`, change the install command to `uv tool install sf-ayepdf-mcp`, and remove the links to `docs/`: they do not
   work on PyPI.
4. Decide on the API address. `DEFAULT_API_URL` is `https://pdf-api.valintix.com`; changing it later requires a new version.
5. Create the PyPI account with two-factor authentication, and a token.
6. Follow "Release" above, then run `uvx twine check dist/*` and `uv publish`. A version can never be uploaded twice.
