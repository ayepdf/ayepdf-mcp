"""Every operation through the real MCP command against the real API, started from a checkout on this machine.

    AYEPDF_API_CHECKOUT=~/Code/sf-pdf-api uv run pytest -m e2e --no-cov

The API gets a throw-away database and made-up secrets. No live service is touched and nothing is billed, unless you set
AYEPDF_E2E_MISTRAL_KEY or AYEPDF_E2E_OPENROUTER_KEY: then the `ai.*` operations get real answers about a made-up invoice,
for a few cents.
"""

import asyncio
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import free_port
from mcp import Client, StdioServerParameters
from test_protocol import COMMAND, environment

from sf_ayepdf_mcp.catalog import Catalog

CHECKOUT = os.environ.get("AYEPDF_API_CHECKOUT", "")
PROVIDER = "mistral" if os.environ.get("AYEPDF_E2E_MISTRAL_KEY") else "openrouter"
AI_KEY = os.environ.get(f"AYEPDF_E2E_{PROVIDER.upper()}_KEY", "")
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not CHECKOUT, reason="AYEPDF_API_CHECKOUT is not set")]

ADMIN_SECRET = "e2e-admin-secret"
# Where the documented example needs a particular document: (fixture, changed params).
SPECIAL = {
    "barcodes.read": ("barcodes-2p.pdf", {}),
    "convert.image": ("photo.png", {}),
    "convert.images-to-pdf": ("photo.png", {}),
    "convert.ocr": ("scan-3p.pdf", {}),
    "convert.pdf-to-csv": ("tables.pdf", {"pages": "1"}),
    "convert.pdf-to-xlsx": ("tables.pdf", {"pages": "1"}),
    "forms.fields": ("form.pdf", {}),
    "forms.fill": ("form.pdf", {}),
    "pdf.pages.reorder": ("text-5p.pdf", {"order": "5,4,3,2,1"}),
    "pdf.watermark": ("text-5p.pdf", {"text": None, "image": {"path": "photo.png"}}),
    "pdf.attachments": ("text-5p.pdf", {"set": [{"path": "sample.md"}]}),
}
DOCUMENT_OPERATIONS = [op for op in Catalog.bundled().operations.values() if op.idempotent and op.family != "ai"]


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    """(url, key) of a fresh API with a funded account on the starter plan."""
    checkout = Path(CHECKOUT).expanduser()
    port = free_port()
    names = ("KEY_PEPPER", "FILE_SIGNING_KEY")
    api_environment = {name: os.environ[name] for name in ("PATH", "HOME")} | {
        "SFPDF_ADMIN_SECRET": ADMIN_SECRET,
        "SFPDF_DATA_DIR": str(tmp_path_factory.mktemp("api")),
        **{f"SFPDF_{name}": f"e2e-{name.lower()}-0123456789abcdef" for name in names},
        "SFPDF_AI_PROVIDER": PROVIDER,
        f"SFPDF_{PROVIDER.upper()}_API_KEY": AI_KEY,
    }
    subprocess.run(["uv", "sync", "--locked", "--quiet"], cwd=checkout, env=api_environment, check=True)
    command = [".venv/bin/python", "-m", "sf_service.server", "--port", str(port), "--log-level", "warning"]
    process = subprocess.Popen(command, cwd=checkout, env=api_environment)
    try:
        yield f"http://127.0.0.1:{port}", _funded_key(checkout, f"http://127.0.0.1:{port}")
    finally:
        process.terminate()
        process.wait(30)


def _funded_key(checkout: Path, url: str) -> str:
    """Use the API's own smoke client, which knows how to sign an admin request."""
    spec = importlib.util.spec_from_file_location("ayepdf_smoke", checkout / "scripts/smoke.py")
    smoke_module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = smoke_module
    spec.loader.exec_module(smoke_module)
    smoke = smoke_module.Smoke(url, ADMIN_SECRET, "e2e")
    smoke.wait_ready(60)
    account_id, key = smoke.new_account("mcp")
    period = {"period_start": "2020-01-01T00:00:00.000Z", "period_end": "2099-01-01T00:00:00.000Z"}
    smoke.admin(
        "POST", "/v1/admin/subscriptions", {"account_id": account_id, "plan": "starter", "reference": "s", **period}
    )
    return key


@pytest.fixture
def documents(root):
    fixtures = Path(CHECKOUT).expanduser() / "tests/fixtures"
    for name in {"text-5p.pdf", "photo.png", "sample.md"} | {fixture for fixture, _ in SPECIAL.values()}:
        shutil.copy(fixtures / name, root)
    return root


@pytest.fixture
def session(api, documents):
    """Run `use(call)` in one MCP session; `call` returns the structured result, or raises with the tool's error."""
    url, key = api
    server = StdioServerParameters(
        command=COMMAND, env=environment(url, documents) | {"AYEPDF_API_KEY": key, "AYEPDF_ALLOW_DELETE": "1"}
    )

    def run(use):
        async def connected():
            async with Client(server) as client:

                async def call(operation, params=None, **extra):
                    arguments = {"operation": operation, "params": params or {}, **extra}
                    result = await client.call_tool(operation.partition(".")[0], arguments)
                    if result.is_error:
                        raise RuntimeError(result.content[0].text)
                    return result.structured_content

                return await use(call)

        return asyncio.run(connected())

    return run


@pytest.mark.parametrize("op", DOCUMENT_OPERATIONS, ids=lambda op: op.id)
def test_document_operation(session, op):
    fixture, changes = SPECIAL.get(op.id, ("text-5p.pdf", {}))
    params = {key: value for key, value in (op.example | changes).items() if value is not None}
    if "source" in params:
        params["source"] = {"path": fixture}
    if "sources" in params:
        params["sources"] = [{"path": fixture}] * 2

    async def use(call):
        if op.id == "pdf.unlock":
            protected = await call("pdf.protect", {"source": {"path": fixture}, "user_password": params["password"]})
            params["source"] = {"file_id": protected["output"]["file_id"]}
        return await call(op.id, params)

    result = session(use)
    assert result["ok"] is True
    assert result["operation"] == op.id
    assert result["output"]
    assert result["usage"]["credits"] >= 1


def test_create_merge_download_delete(session, documents):
    async def use(call):
        made = await call("convert.markdown-to-pdf", {"markdown": "# Invoice 42\n\nTotal: 99"})
        merged = await call("pdf.merge", {"sources": [{"file_id": made["output"]["file_id"]}, {"path": "text-5p.pdf"}]})
        file_id = merged["output"]["file_id"]
        saved = await call("files.download", {"file_id": file_id, "save_to": "merged.pdf"})
        info = await call("pdf.info", {"source": {"path": "merged.pdf"}})
        text = await call("convert.pdf-to-text", {"source": {"path": "merged.pdf"}, "pages": "1"})
        await call("files.delete", {"file_id": file_id})
        with pytest.raises(RuntimeError, match="not_found"):
            await call("files.download", {"file_id": file_id, "save_to": "gone.pdf"})
        return saved, info, text

    saved, info, text = session(use)
    content = (documents / "merged.pdf").read_bytes()
    assert content.startswith(b"%PDF-")
    assert saved["output"]["bytes"] == len(content)
    assert info["output"]["pages"] == 6
    assert "Invoice 42" in str(text["output"])
    assert not (documents / "gone.pdf").exists()


def test_a_job_can_be_polled_to_its_result(session):
    async def use(call):
        job = (await call("pdf.info", {"source": {"path": "text-5p.pdf"}, "async": True}))["job"]
        for _ in range(100):
            state = (await call("jobs.get", {"job_id": job["id"]}))["job"]
            if state["status"] == "completed":
                return await call("jobs.result", {"job_id": job["id"]})
            await asyncio.sleep(0.1)
        raise AssertionError(state)

    assert session(use)["output"]["pages"] == 5


def test_repeating_a_call_with_its_key_is_not_charged_again(session):
    async def use(call):
        balances = []
        for _ in range(2):
            await call("pdf.info", {"source": {"path": "text-5p.pdf"}}, idempotency_key="e2e-repeat")
            balances.append((await call("account.get"))["output"]["subscription_credits"])
        return balances

    first, second = session(use)
    assert first == second


def test_account_reads_and_upload(session):
    async def use(call):
        uploaded = await call("files.upload", {"path": "text-5p.pdf"})
        return uploaded, await call("account.usage"), await call("account.keys")

    uploaded, usage, keys = session(use)
    assert uploaded["output"]["filename"] == "text-5p.pdf"
    assert usage["output"]["usage"]
    assert len(keys["output"]["keys"]) == 1


@pytest.mark.skipif(bool(AI_KEY), reason="this API has an AI provider")
@pytest.mark.parametrize(
    "op", [op for op in Catalog.bundled().operations.values() if op.family == "ai"], ids=lambda o: o.id
)
def test_the_ai_example_is_accepted_up_to_the_missing_provider(session, op):
    """The local API has no AI provider and says so; a request it could not read would be `invalid_request`."""

    async def use(call):
        with pytest.raises(RuntimeError, match="provider_error.*not_configured"):
            await call(op.id, op.example | {"source": {"path": "text-5p.pdf"}})

    session(use)


INVOICE = """# Invoice INV-2026-0042

Vendor: Blue Heron Bikes B.V. Date: 2026-12-01. Due date: 2026-12-31.

| Description | Quantity | Unit price | Amount |
|---|---|---|---|
| Brake service | 2 | 50.00 | 100.00 |

Subtotal: EUR 100.00

VAT 21%: EUR 21.00

Total due: EUR 121.00
"""
SCHEMA = {
    "type": "object",
    "properties": {"invoice_number": {"type": "string"}, "total": {"type": "number"}},
    "required": ["invoice_number", "total"],
}


@pytest.mark.skipif(not AI_KEY, reason="no AYEPDF_E2E_MISTRAL_KEY or AYEPDF_E2E_OPENROUTER_KEY")
@pytest.mark.parametrize(
    ("operation", "params", "is_right"),
    [
        (
            "ai.ask",
            {"question": "What is the total amount due?", "document_type": "invoice", "tier": "pro"},
            lambda out: "121" in out["answer"] and out["citations"][0]["page"] == 1,
        ),
        ("ai.classify", {"labels": ["invoice", "contract", "letter"]}, lambda out: out["label"] == "invoice"),
        (
            "ai.extract",
            {"schema": SCHEMA},
            lambda out: out["data"] == {"invoice_number": "INV-2026-0042", "total": 121},
        ),
        ("ai.invoice", {"tier": "pro"}, lambda out: "Blue Heron" in str(out["data"]) and "121" in str(out["data"])),
        ("ai.parse", {}, lambda out: "INV-2026-0042" in out["markdown"]),
    ],
)
def test_a_real_ai_answer_is_right(session, operation, params, is_right):
    async def use(call):
        invoice = await call("convert.markdown-to-pdf", {"markdown": INVOICE})
        return await call(operation, {"source": {"file_id": invoice["output"]["file_id"]}, **params})

    result = session(use)
    assert is_right(result["output"]), result["output"]
    assert result["usage"]["model"]


def test_the_bundled_openapi_document_matches_the_api():
    script = Path(__file__).parents[1] / "scripts/sync_openapi.py"
    subprocess.run([sys.executable, script, Path(CHECKOUT).expanduser(), "--check"], check=True)
