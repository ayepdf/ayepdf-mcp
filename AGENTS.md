# AGENTS.md: sf-ayepdf-mcp

MCP server for the public AyePDF API (`sf-pdf-api`). Python 3.11+, uv, mcp 2.x. Read `docs/ARCHITECTURE.md` first.

- Verify with a clean import path (Hermes may export `PYTHONPATH` that pulls an older `mcp`):
  `env -u PYTHONPATH -u PYTHONHOME uv run ruff format --check . && env -u PYTHONPATH -u PYTHONHOME uv run ruff check . && env -u PYTHONPATH -u PYTHONHOME uv run mypy && env -u PYTHONPATH -u PYTHONHOME uv run pytest`.
  Coverage stays at 100%.
- After a change in `client.py`, `catalog.py` or `local_files.py`, also run the end-to-end tests (`docs/DEVELOPMENT.md`).
- `src/sf_ayepdf_mcp/openapi.json` is an export. Never edit it; use `scripts/sync_openapi.py`.
- Do not name operations in code. The exceptions are the withheld ones and `files.download`.
- Raise `AyePdfError` for everything an agent should read; the SDK hides the text of other exceptions.
- stdout belongs to the MCP protocol. Never print to it in server mode.
- Nothing is published to PyPI or MCP directories without an explicit go from the owner. GitHub
  `ayepdf/ayepdf-mcp` (public mirror of this package) is an allowed publish target when asked.
