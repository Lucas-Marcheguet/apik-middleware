"""The private OpenAPI reference of the apps' JSON-2 endpoint, and FastAPI's own
docs switched off (spec §5.6)."""

import json

import pytest

from domain.errors import (
    AppDisabled,
    GatewayDenied,
    InstanceMisconfigured,
    InvalidApiKey,
    OdooAuthFailed,
    OdooTimeout,
    OdooUnreachable,
)
from domain.permission import RIGHT_METHODS
from routes.apps import json2
from services.json2_reference import JSON2_ERRORS, build_json2_reference

URL = "/api-docs/json-2"
PATH = "/app/{app_uuid}/json/2/{model}/{method}"
DEFAULT_CAP = 50 * 1024 * 1024  # json2_max_request_bytes default
METHODS = sorted(m for methods in RIGHT_METHODS.values() for m in methods)


def operation(doc: dict) -> dict:
    return doc["paths"][PATH]["post"]


def parameter(doc: dict, name: str) -> dict:
    (param,) = [p for p in operation(doc)["parameters"] if p["name"] == name]
    return param


def error_examples(doc: dict) -> list[dict]:
    """Every example body of every documented error response (not 200)."""
    values = []
    for status, response in operation(doc)["responses"].items():
        if status == "200":
            continue
        for media in response.get("content", {}).values():
            values += [e["value"] for e in media.get("examples", {}).values()]
    return values


async def test_requires_session(client):
    r = await client.get(URL)
    assert r.status_code == 401
    assert set(r.json()) == {"detail"}


async def test_served_to_logged_in_user(client, make_user):
    alice = await make_user("alice")
    r = await client.get(URL, headers=alice.headers)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["openapi"] == "3.1.0"
    assert PATH in doc["paths"]


def test_document_shape():
    doc = build_json2_reference()
    assert doc["openapi"] == "3.1.0"
    assert doc["info"]["title"] == "Apik middleware — JSON-2 API for apps"
    assert doc["info"]["version"] == "1"
    # The client sets the servers (base URL of the deployment).
    assert "servers" not in doc
    assert list(doc["paths"]) == [PATH]
    assert list(doc["paths"][PATH]) == ["post"]
    assert doc["components"]["securitySchemes"]["ApiKey"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
    }
    assert doc["security"] == [{"ApiKey": []}]
    assert parameter(doc, "app_uuid")["schema"] == {"type": "string", "format": "uuid"}
    assert parameter(doc, "model")["schema"]["type"] == "string"
    assert parameter(doc, "model")["example"] == "res.partner"
    body = operation(doc)["requestBody"]["content"]["application/json"]["schema"]
    assert body["type"] == "object"
    assert body["properties"]["ids"]["type"] == "array"
    assert body["properties"]["ids"]["items"] == {"type": "integer"}
    assert body["properties"]["context"]["type"] == "object"
    assert body["additionalProperties"] is True


def test_document_is_stable_json():
    # Pure and deterministic: same input, same document, JSON-serialisable.
    first = json.dumps(build_json2_reference(), sort_keys=False)
    assert first == json.dumps(build_json2_reference(), sort_keys=False)


def test_methods_match_mapping():
    doc = build_json2_reference()
    schema = parameter(doc, "method")["schema"]
    assert schema["type"] == "string"
    assert schema["enum"] == METHODS
    description = doc["info"]["description"]
    for right, methods in RIGHT_METHODS.items():
        # One table row per right, listing every method it covers.
        (row,) = [
            line for line in description.splitlines()
            if line.startswith(f"| `{right.value}` |")
        ]
        for method in methods:
            assert f"`{method}`" in row, (right, method)


def test_every_error_documented():
    doc = build_json2_reference()
    names = {example["name"] for example in error_examples(doc)}
    for short in (
        "InvalidApiKey",
        "AppDisabled",
        "AccessDenied",
        "ValidationError",
        "RequestTooLarge",
        "InternalError",
        "OdooUnreachable",
        "OdooTimeout",
        "InstanceMisconfigured",
        "InstanceAuthFailed",
    ):
        assert f"apik_middleware.{short}" in names, short
    responses = operation(doc)["responses"]
    for status in ("200", "401", "403", "413", "422", "500", "502", "504"):
        assert status in responses, status
    # Each error example sits under its own status and has the JSON-2 shape.
    for error in JSON2_ERRORS:
        media = responses[str(error.status)]["content"]["application/json"]
        assert media["schema"] == {"$ref": "#/components/schemas/Json2Error"}
        (value,) = [
            e["value"] for e in media["examples"].values() if e["value"]["name"] == error.name
        ]
        assert set(value) == {"name", "message", "arguments", "context"}
        assert value["message"] == error.example_message(DEFAULT_CAP)
    # Odoo's own errors: status and name relayed from Odoo.
    assert "status and name relayed from Odoo" in responses["default"]["description"]
    description = doc["info"]["description"]
    for error in JSON2_ERRORS:
        assert f"`{error.name}`" in description, error.name


def test_error_list_matches_endpoint():
    """The documented list is exactly what json2.py answers. json2.py has no
    mapping table: `_error_response` is driven with each exception it handles,
    and InternalError is its fallback (`call_odoo`). A new error in json2.py
    must be added here and to JSON2_ERRORS."""
    produced = {}
    for exc in (
        InvalidApiKey(),
        AppDisabled(),
        GatewayDenied("denied"),
        json2.BodyError("bad body"),
        json2.RequestTooLarge(10, b""),
        OdooUnreachable(),
        OdooTimeout(),
        InstanceMisconfigured(),
        OdooAuthFailed(),
    ):
        response = json2._error_response(exc)
        produced[json.loads(response.body)["name"]] = response.status_code
    assert json2._error_response(ValueError()) is None
    produced["apik_middleware.InternalError"] = 500
    assert {e.name: e.status for e in JSON2_ERRORS} == produced
    assert len(JSON2_ERRORS) == len(produced)


def test_examples_cover_methods():
    doc = build_json2_reference()
    media = operation(doc)["requestBody"]["content"]["application/json"]
    assert sorted(media["examples"]) == METHODS
    for method, example in media["examples"].items():
        assert isinstance(example["value"], dict), method
        assert example["summary"], method


def test_request_cap_in_description():
    doc = build_json2_reference(max_request_bytes=2 * 1024 * 1024)
    assert "2 MB" in doc["info"]["description"]
    responses = operation(doc)["responses"]
    (value,) = [
        e["value"] for e in responses["413"]["content"]["application/json"]["examples"].values()
    ]
    assert value["message"] == f"Request body exceeds {2 * 1024 * 1024} bytes"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_fastapi_docs_off(client, path):
    r = await client.get(path)
    assert r.status_code == 404


def test_document_is_a_fresh_copy():
    doc = build_json2_reference()
    media = operation(doc)["requestBody"]["content"]["application/json"]
    media["examples"]["write"]["value"]["ids"].append(999)
    again = operation(build_json2_reference())["requestBody"]["content"]
    assert again["application/json"]["examples"]["write"]["value"]["ids"] == [7]
