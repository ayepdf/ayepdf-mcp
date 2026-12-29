# ayepdf-mcp

An [MCP](https://modelcontextprotocol.io) server for the AyePDF API. It lets an AI agent (Claude, Codex, Cursor,
VS Code, Hermes, ...) work on documents: merge, split, redact, watermark and protect PDFs, convert to and from PDF, run
OCR, fill forms, read barcodes, and extract data with AI.

Install package name: `sf-ayepdf-mcp` (GitLab). CLI: `ayepdf-mcp` (alias `sf-ayepdf-mcp`).

- 57 operations in 9 tools, so the tool list stays small in the agent's context.
- Works on URLs, uploaded files and, if you allow it, files in directories you choose.
- Runs on your own machine, over stdio or HTTP on localhost.

## Install

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and an AyePDF API key. uv brings Python 3.11 or
newer itself. Create the key on the Account page of AyePDF, under "API keys"; it starts with `sfp_live_`.

The package is not published yet, so install it from a copy of this repository:

```bash
uv tool install /path/to/sf-ayepdf-mcp
ayepdf-mcp --version   # same binary as sf-ayepdf-mcp
```

`command not found`? Run `uv tool update-shell` and open a new terminal.

Check the key before you connect an agent. This call is free:

```bash
export AYEPDF_API_KEY="sfp_live_..."
ayepdf-mcp --call account --args '{"operation": "account.get"}'
```

You should see your plan and credits. To update later: `uv tool install --reinstall /path/to/sf-ayepdf-mcp`.
To remove: `uv tool uninstall sf-ayepdf-mcp`.

## Connect your agent

The examples read the key from your environment, so it does not end up in a file that you may commit.
`AYEPDF_FILES_DIR` is optional; leave it out if the agent should not touch local files.

**Claude Code**: put this in `.mcp.json` in your project, or use `claude mcp add-json ayepdf '{...}' --scope user` with
the inner object.

```json
{
  "mcpServers": {
    "ayepdf": {
      "command": "ayepdf-mcp",
      "env": { "AYEPDF_API_KEY": "${AYEPDF_API_KEY}", "AYEPDF_FILES_DIR": "/home/me/documents" }
    }
  }
}
```

**Codex**: `~/.codex/config.toml`

```toml
[mcp_servers.ayepdf]
command = "ayepdf-mcp"
env_vars = ["AYEPDF_API_KEY"]
env = { AYEPDF_FILES_DIR = "/home/me/documents" }
```

**Cursor**: `~/.cursor/mcp.json`. Same as Claude Code, but write the key as `"${env:AYEPDF_API_KEY}"`. That works in the
editor. The command line version (`cursor-agent`) does not fill in variables; there you write the key itself, and approve
the server when it asks.

**VS Code**: `.vscode/mcp.json`. VS Code asks for the key once and stores it safely.

```json
{
  "inputs": [{ "id": "ayepdf-key", "type": "promptString", "description": "AyePDF API key", "password": true }],
  "servers": {
    "ayepdf": { "type": "stdio", "command": "ayepdf-mcp", "env": { "AYEPDF_API_KEY": "${input:ayepdf-key}" } }
  }
}
```

**Hermes**: `~/.hermes/config.yaml`, with the key in `~/.hermes/.env`

```yaml
mcp_servers:
  ayepdf:
    command: ayepdf-mcp
    env:
      AYEPDF_API_KEY: ${AYEPDF_API_KEY}
      AYEPDF_FILES_DIR: /home/me/documents
```

**Claude Desktop**: Settings > Developer > Edit Config. Use the Claude Code example with two changes: the full path of
the command (`which ayepdf-mcp`), and the key itself, because Claude Desktop does not read your shell's variables.
Keep that file private.

Restart the application afterwards.

## Use it

Ask in plain language:

- "Merge `contract.pdf` and `annex.pdf` and save the result as `complete.pdf`."
- "Turn https://example.com/report.pdf into Markdown and summarise it."
- "Black out every nine-digit number in `letter.pdf`."
- "Which form fields does `application.pdf` have? Fill in my name and flatten it."
- "How many credits do I have left?"

The agent picks an operation, asks `describe_operation` for its parameters, and runs it. A result is a download link that
works without a key until it expires, or a local file if you asked to save it.

| Tool | What it does | Cost |
|---|---|---|
| `pdf` | merge, split, rotate, crop, compress, watermark, redact, protect, unlock, repair, ... (26 operations) | credits |
| `convert` | PDF to text, Markdown, HTML, JSON, CSV, XLSX or images; HTML, Markdown, text, SVG or images to PDF; OCR | credits |
| `forms` | list, create and fill form fields | credits |
| `barcodes` | create and read QR codes and barcodes | credits |
| `ai` | ask, classify, extract, parse, read invoices | credits, more than the others |
| `files` | upload a file once and reuse it; download a result | free |
| `jobs` | follow large documents, which are processed in the background | free |
| `account` | plan, credits, usage and key list | free |
| `describe_operation` | parameters and examples of one operation | free |

Every operation in one line: [docs/TOOLS.md](docs/TOOLS.md).

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `AYEPDF_API_KEY` | required | Your API key. |
| `AYEPDF_FILES_DIR` | empty | Directories the agent may read from and write to, separated by `:` (`;` on Windows). Empty: no local files. |
| `AYEPDF_ALLOW_DELETE` | `0` | `1` adds `files.delete`, which removes a stored file from AyePDF before it expires. |
| `AYEPDF_API_URL` | `https://pdf-api.valintix.com` | Another AyePDF environment. Must be https, except on localhost. |
| `AYEPDF_TIMEOUT_S` | `180` | Seconds to wait for one answer. |

`SFPDF_API_KEY` and `SFPDF_API_URL`, the names in the current API documentation, work too.

### HTTP instead of stdio

```bash
ayepdf-mcp --http --port 8765    # http://127.0.0.1:8765/mcp
```

The port has no password: every program on your computer that can reach it uses your key and credits. The server
therefore listens on localhost only, and that cannot be changed.

## Safety

- **Documents are uploaded.** Every file the agent works on goes to the AyePDF API. Do not point `AYEPDF_FILES_DIR` at
  your home directory; make a folder with only the documents you want to use.
- The server refuses every path outside those directories, also through `..` or a symbolic link, and never overwrites a
  file.
- A document can contain text that tries to instruct your agent. Keep confirmation on for tools that cost credits.
- A download link works for everyone who has it, until it expires.
- Replacing the webhook secret is not available here, because the new secret would end up in the conversation. Use the
  API or the Account page.

## Troubleshooting

| Message | What to do |
|---|---|
| `AYEPDF_API_KEY is not set` | The application does not see your variable. Start it from a terminal where it is set, or see Claude Desktop above. |
| `this application does not fill in variables` | Write the key itself in the configuration of that application, and keep the file private. |
| `unauthorized` | The key is wrong, expired or revoked. Create a new one. |
| `forbidden ... "reason": "scope"` | The key may not use this family. Create a key with that scope. |
| `provider_error ... "reason": "not_configured"` | This AyePDF environment has no AI provider; the other tools work. No credits are charged. |
| `insufficient_credits` | Buy credits, or wait for the next period. |
| `rate_limited` | Wait the number of seconds in `retry_after`. |
| `Local files are switched off` | Set `AYEPDF_FILES_DIR` and restart the application. |
| `did not answer in time` | Repeat with the `idempotency_key` from the message; you are not charged twice. For a large file use `"async": true`. |
| `unexpected answer (HTTP 502)` or `504` | A proxy in front of the API replaced its answer. Try again later, with the `idempotency_key` from the message. |
| `unexpected answer`, another number | `AYEPDF_API_URL` does not point to the API. |

To see what an agent would see, without an agent:

```bash
ayepdf-mcp --list-tools
ayepdf-mcp --call describe_operation --args '{"operation": "pdf.merge"}'
```

## Development

```bash
uv sync
uv run pytest          # offline, about 6 seconds, 100% branch coverage required
```

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the tests against the real API and for updating to a new API version,
and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how it works and why.
