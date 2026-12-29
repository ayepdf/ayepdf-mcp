"""The client against a loopback HTTP server: requests as they arrive, and answers of every kind."""

import base64
import socket

import pytest
from conftest import ACCOUNT, KEY, LIMIT

from sf_ayepdf_mcp.catalog import Catalog
from sf_ayepdf_mcp.errors import AyePdfError

OPERATIONS = Catalog.bundled(allow_delete=True, local_files=True).operations
SOURCE = {"source": {"url": "https://example.com/a.pdf"}}


@pytest.fixture
def call(make_client):
    client = make_client()
    return lambda operation, params=None, key=None: client.call(OPERATIONS[operation], params or {}, key)


def error(status, code="document_error", details=None):
    return status, {
        "ok": False,
        "error": {"code": code, "message": "Broken.", "details": details or {}},
        "request_id": "r1",
    }


@pytest.mark.parametrize("op", [o for o in OPERATIONS.values() if o.id != "files.download"], ids=lambda op: op.id)
def test_the_documented_example_of_every_operation_reaches_its_endpoint(call, stub, op):
    call(op.id, op.example)
    seen = stub.last
    path = op.path
    for name in op.path_params:
        path = path.replace(f"{{{name}}}", op.example[name])
    assert (seen.method, seen.path) == (op.method, path)
    assert seen.headers["authorization"] == f"Bearer {KEY}"
    assert seen.body == (op.example if op.has_body else None)
    assert ("idempotency-key" in seen.headers) == op.idempotent


def test_query_parameters_are_sent_and_null_ones_dropped(call, stub):
    call("account.usage", {"from": "2026-12-01", "to": None})
    assert stub.last.path == "/v1/account/usage?from=2026-12-01"


def test_a_misspelled_query_parameter_is_refused(call, stub):
    with pytest.raises(AyePdfError, match="no parameter form"):
        call("account.usage", {"form": "2026-12-01"})
    assert stub.seen == []


@pytest.mark.parametrize("job_id", [None, "", "../account", "a/b", "a?b", "..", "%2e%2e", 5])
def test_an_id_cannot_reach_another_endpoint(call, stub, job_id):
    with pytest.raises(AyePdfError, match="needs job_id"):
        call("jobs.get", {"job_id": job_id})
    assert stub.seen == []


def test_signed_urls_become_absolute_and_other_text_stays(call, stub):
    output = call("pdf.info", SOURCE)["output"]
    absolute = f"{stub.url}/v1/files/fil_1?sig=abc"
    assert output == {"url": absolute, "files": [{"url": absolute}], "text": "/v1/files/x"}


def test_every_call_gets_its_own_idempotency_key_and_a_given_one_is_used(call, stub):
    call("pdf.info", SOURCE)
    call("pdf.info", SOURCE)
    call("pdf.info", SOURCE, "mine")
    keys = [seen.headers["idempotency-key"] for seen in stub.seen]
    assert len(set(keys)) == 3
    assert keys[2] == "mine"


def test_idempotency_key_is_refused_where_the_api_ignores_it(call):
    with pytest.raises(AyePdfError, match="does not take an idempotency_key"):
        call("account.get", key="mine")


def test_api_errors_keep_code_message_details_and_request_id(call, stub):
    stub.answer(*error(429, "rate_limited", {"retry_after": 7}))
    with pytest.raises(AyePdfError) as caught:
        call("pdf.info", SOURCE)
    assert str(caught.value) == 'rate_limited: Broken. details={"retry_after": 7} request_id=r1'


def test_error_without_details(call, stub):
    stub.answer(*error(422))
    with pytest.raises(AyePdfError, match="^document_error: Broken. request_id=r1$"):
        call("pdf.info", SOURCE)


@pytest.mark.parametrize(("status", "body"), [(502, b"<html>"), (200, b"[]"), (200, b"{}"), (500, b"\xff")])
def test_an_answer_that_is_not_an_envelope(call, stub, status, body):
    stub.answer(status, body)
    with pytest.raises(AyePdfError, match=f"unexpected answer .HTTP {status}"):
        call("pdf.info", SOURCE)


def test_a_non_object_error_field_is_treated_as_a_lost_answer(call, stub):
    stub.answer(400, {"ok": False, "error": "broken", "request_id": "r1"})
    with pytest.raises(AyePdfError, match="unexpected answer .HTTP 400"):
        call("pdf.info", SOURCE)


def test_redirects_are_not_followed(call, stub):
    stub.answer(302, b"", {"location": f"{stub.url}/v1/elsewhere"})
    with pytest.raises(AyePdfError, match="HTTP 302"):
        call("pdf.info", SOURCE)
    assert len(stub.seen) == 1


def test_a_lost_answer_names_the_key_that_makes_a_repeat_free(make_client):
    with socket.create_server(("127.0.0.1", 0)) as silent:  # accepts, never answers
        client = make_client(api_url=f"http://127.0.0.1:{silent.getsockname()[1]}", timeout_s=0.2)
        with pytest.raises(AyePdfError, match='did not answer in time .*idempotency_key "again"') as caught:
            client.call(OPERATIONS["pdf.info"], SOURCE, "again")
    assert KEY not in str(caught.value)


def test_an_unreachable_api_without_a_paid_call_has_no_key_hint(make_client):
    with socket.create_server(("127.0.0.1", 0)) as closed:
        port = closed.getsockname()[1]
    with pytest.raises(AyePdfError, match=r"could not be reached \(ConnectError\)\.$"):
        make_client(api_url=f"http://127.0.0.1:{port}").call(OPERATIONS["account.get"], {})


def test_local_files_are_sent_as_base64_and_the_limit_is_asked_once(call, stub, root):
    (root / "a.pdf").write_bytes(b"%PDF-a")
    source = {"source": {"path": "a.pdf"}}
    call("pdf.info", source)
    call("pdf.info", source)
    assert stub.last.body == {"source": {"filename": "a.pdf", "base64": base64.b64encode(b"%PDF-a").decode()}}
    assert [seen.path for seen in stub.seen] == ["/v1/account", "/v1/pdf/info", "/v1/pdf/info"]


def test_a_file_above_the_plan_limit_is_not_uploaded(call, stub, root):
    (root / "big.pdf").write_bytes(b"x" * (LIMIT + 1))
    with pytest.raises(AyePdfError, match=f"limit of your plan is {LIMIT} bytes"):
        call("pdf.info", {"source": {"path": "big.pdf"}})
    assert [seen.path for seen in stub.seen] == ["/v1/account"]


def test_download_writes_the_file(call, stub, root):
    stub.answer(200, b"%PDF-result", {"content-type": "application/pdf"})
    result = call("files.download", {"file_id": "fil_1", "save_to": "out.pdf"})
    assert (root / "out.pdf").read_bytes() == b"%PDF-result"
    assert result["output"] == {"saved_to": str(root / "out.pdf"), "bytes": 11, "content_type": "application/pdf"}
    assert stub.last.path == "/v1/files/fil_1"


def test_download_needs_a_destination(call, stub):
    with pytest.raises(AyePdfError, match="needs save_to"):
        call("files.download", {"file_id": "fil_1"})
    assert stub.seen == []


def test_a_failed_download_leaves_no_file(call, stub, root):
    stub.answer(*error(404, "not_found"))
    with pytest.raises(AyePdfError, match="not_found"):
        call("files.download", {"file_id": "fil_1", "save_to": "out.pdf"})
    assert list(root.iterdir()) == []


def test_an_unreadable_answer_to_a_paid_call_also_names_the_key(call, stub):
    """A proxy may time out after the API did the work."""
    stub.answer(502, b"<html>Bad gateway</html>")
    with pytest.raises(AyePdfError, match='HTTP 502.*idempotency_key "again"'):
        call("pdf.info", SOURCE, "again")


@pytest.mark.parametrize("key", ["", "k\u00e9", "a\nb", "x" * 129])
def test_a_malformed_idempotency_key_is_refused(call, stub, key):
    with pytest.raises(AyePdfError, match="1 to 128 printable ASCII"):
        call("pdf.info", SOURCE, key)
    assert stub.seen == []


def test_a_proxy_setting_does_not_receive_the_key_of_a_loopback_api(make_client, stub, monkeypatch):
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")  # nothing listens there
    make_client().call(OPERATIONS["account.get"], {})
    assert len(stub.seen) == 1


def test_the_plan_limit_is_asked_again_when_a_file_no_longer_fits(call, stub, root, monkeypatch):
    (root / "small.pdf").write_bytes(b"x")
    (root / "big.pdf").write_bytes(b"x" * (LIMIT + 1))
    call("pdf.info", {"source": {"path": "small.pdf"}})
    monkeypatch.setitem(ACCOUNT["output"]["limits"], "max_upload_bytes", LIMIT * 2)  # the plan was upgraded
    call("pdf.info", {"source": {"path": "big.pdf"}})
    assert stub.last.path == "/v1/pdf/info"
