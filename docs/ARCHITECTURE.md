# Architecture

The server translates MCP tool calls into calls to the public AyePDF API. It has no document logic of its own.

```
MCP client --stdio or HTTP--> server.py --> client.py --https--> AyePDF API
                                 |             |
                             catalog.py   local_files.py
                                 |
                            openapi.json
```

| Module | Responsibility |
|---|---|
| `openapi.json` | The public OpenAPI document, an unmodified export of `sf-pdf-api`. |
| `catalog.py` | Turns that document into operations, decides which are offered, and describes one to an agent. |
| `server.py` | Registers one tool per family plus `describe_operation`. |
| `client.py` | Builds the request, sends it, turns the answer into an envelope or a readable error. |
| `local_files.py` | The boundary around local files; replaces `{"path": ...}` with content. |
| `config.py` | Reads and checks the environment at start-up. |
| `cli.py` | Command line and transports. |

## Decisions

**One tool per family.** This follows `docs/DISTRIBUTION.md` section 3 (F24) in `sf-pdf-api`. A tool per operation would put
57 schemas in every conversation. A family tool takes an `operation` and a `params` object. The parameters are not in the
tool's schema, so `describe_operation` supplies them on request. A test keeps the tool list below 16,000 characters.

**Differences with that design.** `files` and `jobs` are tools as well: without them an agent cannot fetch a result or
follow a job. `scholar` is absent because the API does not export it yet; it appears by itself after a sync. The variables
are called `AYEPDF_*`, with `SFPDF_*` as an alias, because the product was renamed.

**The API validates, not this server.** The API's messages name the field and the fix. A second validation here would
differ from it sooner or later. There are three exceptions, where the API cannot help: ids that go into a URL path, unknown
query parameters (which the API ignores silently), and everything about local files.

**The schema decides where a path is a path.** `{"path": "x"}` is replaced only where the OpenAPI schema expects a document,
an attachment or a base64 image. A form field called `path` is sent as it is. Replacing every `path` would let a form value
upload a file.

**An idempotency key on every paid call.** If an answer gets lost or a proxy replaces it, the client cannot know whether the
operation ran. The error contains the key, and repeating the call with it does not charge twice. The server does not repeat by itself.

**Downloads go to disk.** The bytes of a PDF are useless to a model and fill its context. Without local files,
`files.download` is not offered and the agent passes the signed URL on.

**Withheld operations.** `account.rotate_webhook_secret` is never offered: its answer is a secret, and the old secret stops
working at once. `files.delete` needs `AYEPDF_ALLOW_DELETE=1`.

**Localhost only over HTTP.** The process holds one key for all callers and has no login. The SDK also checks the `Host`
header, which stops web pages from reaching it through DNS rebinding.

## Threats and answers

| Threat | Answer | Test |
|---|---|---|
| A document tells the agent to upload a private file | No access outside `AYEPDF_FILES_DIR`; checked after resolving `..` and symlinks | `test_local_files.py` |
| The key leaks through a log, error or redirect | Not in `repr`, not in errors, https only, redirects off, no proxy for localhost | `test_config.py`, `test_client.py`, `test_protocol.py` |
| An id like `../admin` reaches another endpoint | Ids are letters, digits, `_` and `-` | `test_client.py` |
| A result replaces an existing file | Files are created in exclusive mode | `test_local_files.py` |
| A lost answer is charged twice | Idempotency key | `test_client.py`, `test_e2e.py` |

Known limit: between the check of a path and its use, another local program could swap a directory for a symlink. Such a
program already has the user's rights, so this is accepted.
