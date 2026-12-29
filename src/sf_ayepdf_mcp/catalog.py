"""The operations of the API, read from the bundled OpenAPI document.

Nothing here lists an operation by name except the ones that are withheld on purpose. A new operation in the document
becomes available, documented and tested by running `scripts/sync_openapi.py`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

Schema = dict[str, Any]

IDEMPOTENCY_HEADER = "Idempotency-Key"
DOWNLOAD = "files.download"
DELETE = "files.delete"
# Its answer is a live signing secret, which would end up in the model's context; the old one stops working.
NEVER_EXPOSED = frozenset({"account.rotate_webhook_secret"})

_METHODS = ("get", "post", "put", "patch", "delete")
_JSON = "application/json"
_PATH_PROPERTY: Schema = {
    "type": "string",
    "description": "Local file inside AYEPDF_FILES_DIR, sent as base64. Use instead of base64, url or file_id.",
}
_SAVE_TO_PROPERTY: Schema = {
    "type": "string",
    "description": "Local path inside AYEPDF_FILES_DIR to write the file to. An existing file is never overwritten.",
}


@dataclass(frozen=True)
class Operation:
    """One API operation, with every `$ref` in its schemas already resolved."""

    id: str
    method: str
    path: str
    summary: str
    params: Schema  # path, query and body parameters as one JSON Schema object
    path_params: frozenset[str]
    has_body: bool
    idempotent: bool  # accepts an Idempotency-Key
    example: Any
    result_example: Any

    @property
    def family(self) -> str:
        """`pdf` for `pdf.pages.rotate`; one MCP tool per family."""
        return self.id.partition(".")[0]


class Catalog:
    """The operations that this server offers, by id and by family."""

    def __init__(self, document: Mapping[str, Any], *, allow_delete: bool = False, local_files: bool = False) -> None:
        withheld = set(NEVER_EXPOSED)
        if not allow_delete:
            withheld.add(DELETE)
        if not local_files:
            withheld.add(DOWNLOAD)  # it could not write anywhere; the signed URL in a result does the job
        self._local_files = local_files
        self.operations = {op.id: op for op in _operations(document) if op.id not in withheld}

    @classmethod
    def bundled(cls, *, allow_delete: bool = False, local_files: bool = False) -> Catalog:
        """The catalog of the OpenAPI document that ships in this package."""
        return cls(bundled_document(), allow_delete=allow_delete, local_files=local_files)

    def families(self) -> dict[str, list[Operation]]:
        """The operations grouped by family, both in the order of the document."""
        grouped: dict[str, list[Operation]] = {}
        for op in self.operations.values():
            grouped.setdefault(op.family, []).append(op)
        return grouped

    def describe(self, operation: str) -> dict[str, Any]:
        """What an agent needs to call `operation`. The local-file forms are only shown when the server allows them."""
        op = self.operations[operation]
        params = _with_local_files(op.params) if self._local_files else op.params
        if op.id == DOWNLOAD:
            params["properties"]["save_to"] = _SAVE_TO_PROPERTY
            params["required"] = [*params["required"], "save_to"]
        return {
            "operation": op.id,
            "summary": op.summary,
            "endpoint": f"{op.method} {op.path}",
            "params": params,
            "example": op.example,
            "result_example": op.result_example,
        }


def bundled_document() -> dict[str, Any]:
    """The public OpenAPI document as exported by the API repository."""
    document: dict[str, Any] = json.loads(files(__package__).joinpath("openapi.json").read_text(encoding="utf-8"))
    return document


def takes_file_object(schema: Schema) -> bool:
    """A document or attachment: an object that carries its bytes in a `base64` property."""
    return "base64" in schema.get("properties", {})


def takes_file_string(schema: Schema) -> bool:
    """A string that holds base64, such as the image of a watermark. The API says so in the description only."""
    return "base64" in schema.get("description", "") and "string" in {v.get("type") for v in variants(schema)}


def variants(schema: Schema) -> list[Schema]:
    """The alternatives of an `anyOf`, or the schema itself."""
    alternatives: list[Schema] = schema.get("anyOf", [schema])
    return alternatives


def _operations(document: Mapping[str, Any]) -> list[Operation]:
    """Every `/v1/` operation; the health probes are for monitoring, not for agents."""
    return [
        _operation(document, path, method, item[method])
        for path, item in document["paths"].items()
        if path.startswith("/v1/")
        for method in _METHODS
        if method in item
    ]


def _operation(document: Mapping[str, Any], path: str, method: str, spec: Mapping[str, Any]) -> Operation:
    parameters = spec.get("parameters", [])
    arguments = [p for p in parameters if p["in"] in ("path", "query")]
    body = _resolve(document, spec.get("requestBody", {}).get("content", {}).get(_JSON, {}))
    body_schema = body.get("schema", {})
    params = _params_schema(document, arguments, body_schema)
    example = body.get("example") or next(iter(body_schema.get("examples", [])), None)
    return Operation(
        id=spec["operationId"],
        method=method.upper(),
        path=path,
        summary=spec["summary"],
        params=params,
        path_params=frozenset(p["name"] for p in arguments if p["in"] == "path"),
        has_body=bool(body),
        idempotent=any(p["name"] == IDEMPOTENCY_HEADER for p in parameters),
        example=example or {p["name"]: p["schema"]["examples"][0] for p in arguments if p["required"]},
        result_example=spec["responses"]["200"].get("content", {}).get(_JSON, {}).get("example"),
    )


def _params_schema(
    document: Mapping[str, Any], arguments: list[Mapping[str, Any]], body_schema: Mapping[str, Any]
) -> Schema:
    """One JSON Schema object for path, query and body parameters of an operation."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {p["name"]: _resolve(document, p["schema"]) for p in arguments}
        | body_schema.get("properties", {}),
        "required": [p["name"] for p in arguments if p["required"]] + body_schema.get("required", []),
    }


def _resolve(document: Mapping[str, Any], node: Any) -> Any:
    """Copy `node` with every local `$ref` replaced by its target. The API's schemas are not recursive."""
    if isinstance(node, list):
        return [_resolve(document, item) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return _resolve(document, document["components"]["schemas"][node["$ref"].rpartition("/")[2]])
    return {key: _resolve(document, value) for key, value in node.items()}


def _with_local_files(schema: Schema) -> Schema:
    """Copy `schema` with the `path` form added wherever the client accepts a local file."""
    if takes_file_string(schema):
        return {
            "description": schema["description"],
            "anyOf": [
                *variants({k: v for k, v in schema.items() if k != "description"}),
                {"type": "object", "properties": {"path": _PATH_PROPERTY}, "required": ["path"]},
            ],
        }
    result = dict(schema)
    if "properties" in schema:
        result["properties"] = {name: _with_local_files(sub) for name, sub in schema["properties"].items()}
    if takes_file_object(schema):
        result["properties"]["path"] = _PATH_PROPERTY
        result["required"] = [name for name in schema.get("required", []) if name not in ("base64", "filename")]
    if "items" in schema:
        result["items"] = _with_local_files(schema["items"])
    if "anyOf" in schema:
        result["anyOf"] = [_with_local_files(sub) for sub in schema["anyOf"]]
    return result
