"""Contract with the bundled OpenAPI document: every operation is usable from what `describe` returns."""

import json

import jsonschema
import pytest

from sf_ayepdf_mcp.catalog import DELETE, DOWNLOAD, NEVER_EXPOSED, Catalog, bundled_document, describe

CATALOG = Catalog.bundled(allow_delete=True)
ALL = list(CATALOG.operations.values())


def test_every_public_operation_is_offered_except_the_withheld_ones():
    document = bundled_document()
    public = {
        spec["operationId"]
        for path, item in document["paths"].items()
        if path.startswith("/v1/")
        for spec in item.values()
    }
    assert set(CATALOG.operations) == public - NEVER_EXPOSED
    assert set(Catalog.bundled().operations) == public - NEVER_EXPOSED - {DELETE}
    assert public >= NEVER_EXPOSED | {DELETE, DOWNLOAD}, "a renamed operation would no longer be withheld"


def test_no_admin_or_health_route_is_reachable():
    assert not [op.path for op in ALL if not op.path.startswith("/v1/") or "admin" in op.path]


def test_families():
    assert set(CATALOG.families()) == {"account", "ai", "barcodes", "convert", "files", "forms", "jobs", "pdf"}


@pytest.mark.parametrize("op", ALL, ids=lambda op: op.id)
@pytest.mark.parametrize("local_files", [True, False], ids=["local", "remote"])
def test_description_is_a_valid_self_contained_schema_that_accepts_its_own_example(op, local_files):
    described = describe(op, local_files=local_files)
    schema = described["params"]
    jsonschema.Draft202012Validator.check_schema(schema)
    assert "$ref" not in json.dumps(schema)
    example = dict(described["example"])
    if op.id == DOWNLOAD and local_files:
        example["save_to"] = "out.pdf"
    jsonschema.validate(example, schema)


@pytest.mark.parametrize(
    "op", [op for op in ALL if op.method == "POST" and op.id != "files.upload"], ids=lambda o: o.id
)
def test_every_paid_operation_is_protected_against_double_charging(op):
    assert op.idempotent


def test_path_form_is_documented_only_with_local_files():
    merge = CATALOG.operations["pdf.merge"]
    assert "AYEPDF_FILES_DIR" not in json.dumps(describe(merge, local_files=False))
    schema = describe(merge, local_files=True)["params"]
    jsonschema.validate({"sources": [{"path": "a.pdf"}, {"path": "b.pdf"}]}, schema)


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("pdf.watermark", {"source": {"path": "a.pdf"}, "image": {"path": "logo.png"}}),
        ("pdf.watermark", {"source": {"path": "a.pdf"}, "image": "aGk="}),
        ("pdf.attachments", {"source": {"path": "a.pdf"}, "set": [{"path": "b.csv"}]}),
        (
            "pdf.overlay",
            {"source": {"path": "a"}, "items": [{"type": "image", "value": {"path": "p"}, "x": 1, "y": 1}]},
        ),
        ("files.upload", {"path": "a.pdf"}),
    ],
)
def test_path_form_validates_wherever_the_client_accepts_it(operation, params):
    jsonschema.validate(params, describe(CATALOG.operations[operation], local_files=True)["params"])


def test_describe_does_not_change_the_catalog():
    before = json.dumps(CATALOG.operations["pdf.watermark"].params)
    describe(CATALOG.operations["pdf.watermark"], local_files=True)
    assert json.dumps(CATALOG.operations["pdf.watermark"].params) == before
