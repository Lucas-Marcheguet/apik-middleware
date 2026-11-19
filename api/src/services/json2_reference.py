"""The OpenAPI 3.1 reference of the apps' JSON-2 endpoint (spec §5.6).

Served to logged-in users only and rendered by the client with Scalar. The
method list and the rights table come from `RIGHT_METHODS`, the errors from
`JSON2_ERRORS`, the limits from the settings: the document cannot drift from
the code. The prose is written by hand.

`build_json2_reference` is pure: no database, no settings read, no clock. The
same arguments always give the same document.
"""

import copy
from dataclasses import dataclass

from config.settings import Settings
from domain.app import DEBUG_WINDOW
from domain.call_log import PAYLOAD_MAX_BYTES
from domain.errors import (
    AppDisabled,
    InstanceMisconfigured,
    InvalidApiKey,
    OdooAuthFailed,
    OdooTimeout,
    OdooUnreachable,
)
from domain.permission import RIGHT_METHODS, Right

PATH = "/app/{app_uuid}/json/2/{model}/{method}"
ERROR_SCHEMA_REF = "#/components/schemas/Json2Error"

DEFAULT_MAX_REQUEST_BYTES: int = Settings.model_fields["json2_max_request_bytes"].default
DEFAULT_PAYLOAD_RETENTION_DAYS: int = Settings.model_fields[
    "log_payload_retention_days"
].default


@dataclass(frozen=True, slots=True)
class Json2Error:
    """An error the middleware itself answers on the JSON-2 endpoint."""

    name: str
    status: int
    when: str  # Markdown, one table cell: no `|`, no line break
    message: str  # example message; `{max_request_bytes}` is filled in

    def example_message(self, max_request_bytes: int) -> str:
        return self.message.format(max_request_bytes=max_request_bytes)


# Every error of spec §5.4 the middleware answers itself, as returned by
# routes/apps/json2.py. Used for the responses, their examples and the
# description's error table. Odoo's own errors are relayed and not listed.
JSON2_ERRORS: tuple[Json2Error, ...] = (
    Json2Error(
        "apik_middleware.InvalidApiKey",
        401,
        "The `X-API-Key` header is missing (\"Missing API key\"), or the key is "
        "unknown (\"Invalid API key\"), revoked (\"API key revoked\") or "
        "expired (\"API key expired\"). Also when `app_uuid` is malformed, unknown, or names an app "
        "the key does not belong to.",
        InvalidApiKey.message,
    ),
    Json2Error(
        "apik_middleware.AppDisabled",
        403,
        "The app is disabled.",
        AppDisabled.message,
    ),
    Json2Error(
        "apik_middleware.AccessDenied",
        403,
        "The model is unknown, unavailable or not enabled for apps on this "
        "instance; the method is not in the rights mapping; or the key lacks "
        "the right that covers the method.",
        "API key lacks the 'write' right on model res.partner",
    ),
    Json2Error(
        "apik_middleware.RequestTooLarge",
        413,
        "The request body is larger than the request cap.",
        "Request body exceeds {max_request_bytes} bytes",
    ),
    Json2Error(
        "apik_middleware.ValidationError",
        422,
        "The body is not a JSON object, `ids` is not a list of integers, or "
        "`context` is not an object; or, on XML-RPC instances only, the body "
        "cannot be encoded for XML-RPC (for example an integer above 2147483647).",
        "ids must be a list of integers",
    ),
    Json2Error(
        "apik_middleware.InternalError",
        500,
        "An unexpected error in the middleware. Details go to the server log, "
        "never to the app.",
        "Internal error",
    ),
    Json2Error(
        "apik_middleware.OdooUnreachable",
        502,
        "The Odoo instance cannot be reached, or gave an answer that is not a "
        "valid Odoo answer.",
        OdooUnreachable.message,
    ),
    Json2Error(
        "apik_middleware.InstanceMisconfigured",
        502,
        "The instance is reached through XML-RPC and has no Odoo login set.",
        InstanceMisconfigured.message,
    ),
    Json2Error(
        "apik_middleware.InstanceAuthFailed",
        502,
        "Odoo rejected the **instance's** credentials (expired or revoked Odoo "
        "API key, wrong login). Not a problem with your key.",
        OdooAuthFailed.message,
    ),
    Json2Error(
        "apik_middleware.OdooTimeout",
        504,
        "The Odoo instance did not answer in time.",
        OdooTimeout.message,
    ),
)

_STATUS_TEXT = {
    401: "Unauthorized: the API key or the app UUID is not valid",
    403: "Forbidden: refused by the middleware before Odoo",
    413: "Payload Too Large",
    422: "Unprocessable: the body is not a valid JSON-2 body",
    500: "Internal error",
    502: "Bad Gateway: the Odoo instance failed or is misconfigured",
    504: "Gateway Timeout",
}

# Errors Odoo raises itself, relayed with Odoo's status and name (spec §8);
# not part of JSON2_ERRORS. Messages in Odoo 19's wording: a write on a deleted
# res.partner, and a contact created without a name. Over XML-RPC the whole
# fault string arrives on one line.
_MISSING = (
    "Record does not exist or has been deleted.\n(Record: res.partner(9999,), User: 2)"
)
_CONSTRAINT = "The operation cannot be completed: Contacts require a name"
_ODOO_ERROR_EXAMPLES = {
    "MissingError": {
        "summary": "404 odoo.exceptions.MissingError (JSON-2 instance)",
        "description": "Writing or deleting a record that no longer exists.",
        "value": {
            "name": "odoo.exceptions.MissingError",
            "message": _MISSING,
            "arguments": [_MISSING],
            "context": {},
        },
    },
    "ValidationError": {
        "summary": "422 odoo.exceptions.ValidationError (JSON-2 instance)",
        "description": "A constraint of the model failed, here a contact "
        "created without a name. Not to be confused "
        "with `apik_middleware.ValidationError`, which is about the body.",
        "value": {
            "name": "odoo.exceptions.ValidationError",
            "message": _CONSTRAINT,
            "arguments": [_CONSTRAINT],
            "context": {},
        },
    },
    "UserError": {
        "summary": "422 odoo.exceptions.UserError (XML-RPC instance)",
        "description": "On XML-RPC instances every `UserError`, including "
        "`MissingError` and `ValidationError`, arrives as a 422 `UserError`.",
        "value": {
            "name": "odoo.exceptions.UserError",
            "message": _MISSING.replace("\n", " "),
            "arguments": [_MISSING.replace("\n", " ")],
            "context": {},
        },
    },
}

# One request example per method of the mapping, with Odoo 19 JSON-2
# parameter names, on res.partner. A new method in RIGHT_METHODS needs one here.
_REQUEST_EXAMPLES = {
    "create": {
        "summary": "Create records",
        "description": "`vals_list` is a list of value dictionaries, one per "
        "record. The result is the list of the new ids.",
        "value": {
            "vals_list": [
                {
                    "name": "Azure Interior",
                    "is_company": True,
                    "email": "info@azure.example.com",
                }
            ]
        },
    },
    "fields_get": {
        "summary": "Describe fields",
        "description": "The definition of the model's fields. `allfields` limits "
        "the fields, `attributes` the attributes returned for each.",
        "value": {
            "allfields": ["name", "email", "country_id"],
            "attributes": ["string", "type", "required", "relation"],
        },
    },
    "name_search": {
        "summary": "Search by display name",
        "description": "Returns `[id, display_name]` pairs, as an autocomplete "
        "field does.",
        "value": {
            "name": "Azure",
            "domain": [["is_company", "=", True]],
            "limit": 5,
        },
    },
    "read": {
        "summary": "Read records by id",
        "description": "Reads the records of `ids`. `fields` limits the fields "
        "returned.",
        "value": {"ids": [7, 18], "fields": ["name", "email", "phone"]},
    },
    "read_group": {
        "summary": "Group and aggregate",
        "description": "Counts companies per country. Odoo 19 documents "
        "`read_group` as deprecated; it is the grouping method the `read` "
        "right covers.",
        "value": {
            "domain": [["is_company", "=", True]],
            "fields": ["country_id"],
            "groupby": ["country_id"],
        },
    },
    "search": {
        "summary": "Search ids",
        "description": "Returns the ids of the matching records.",
        "value": {
            "domain": [["is_company", "=", True]],
            "offset": 0,
            "limit": 20,
            "order": "name asc",
        },
    },
    "search_count": {
        "summary": "Count records",
        "description": "Returns the number of matching records.",
        "value": {"domain": [["is_company", "=", True]]},
    },
    "search_read": {
        "summary": "Search and read",
        "description": "Search and read in one call, here with a `context` "
        "that asks for French labels.",
        "value": {
            "domain": [["is_company", "=", True], ["country_id.code", "=", "BE"]],
            "fields": ["name", "email", "city"],
            "limit": 10,
            "order": "name asc",
            "context": {"lang": "fr_FR"},
        },
    },
    "unlink": {
        "summary": "Delete records",
        "description": "Deletes the records of `ids`. The result is `true`.",
        "value": {"ids": [42]},
    },
    "write": {
        "summary": "Update records",
        "description": "Writes the same `vals` on every record of `ids`. The "
        "result is `true`.",
        "value": {"ids": [7], "vals": {"phone": "+32 2 290 34 90"}},
    },
}

_RESPONSE_EXAMPLES = {
    "search_read": {
        "summary": "search_read: a list of records",
        "value": [
            {"id": 7, "name": "Azure Interior", "email": "info@azure.example.com",
             "city": "Brussels"},
        ],
    },
    "create": {"summary": "create: the new ids", "value": [42]},
    "write": {"summary": "write or unlink: true", "value": True},
    "search_count": {"summary": "search_count: a number", "value": 12},
}


_BODY_SCHEMA = {
    "type": "object",
    "description": "`ids` and `context` are reserved keys; every "
    "other key is a named parameter of the method, passed to "
    "Odoo unchanged.",
    "properties": {
        "ids": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "The records the method acts on. "
            "Booleans are not accepted as integers.",
        },
        "context": {
            "type": "object",
            "additionalProperties": True,
            "description": "The Odoo context, e.g. "
            '`{"lang": "fr_FR"}`.',
        },
    },
    "additionalProperties": True,
}


def _size(n: int) -> str:
    """A byte count as written in the prose: "50 MB", "512 KB" or "1000 bytes"."""
    if n % (1024 * 1024) == 0:
        return f"{n // (1024 * 1024)} MB"
    if n % 1024 == 0:
        return f"{n // 1024} KB"
    return f"{n} bytes"


def _methods() -> list[str]:
    return sorted(m for methods in RIGHT_METHODS.values() for m in methods)


def _rights_table() -> str:
    rows = ["| Right | Methods allowed |", "|---|---|"]
    for right in Right:  # enum order: read, create, write, unlink
        methods = ", ".join(f"`{m}`" for m in sorted(RIGHT_METHODS.get(right, ())))
        rows.append(f"| `{right.value}` | {methods} |")
    return "\n".join(rows)


def _errors_table(max_request_bytes: int) -> str:
    rows = ["| Status | `name` | When | Example `message` |", "|---|---|---|---|"]
    for error in JSON2_ERRORS:
        rows.append(
            f"| {error.status} | `{error.name}` | {error.when} | "
            f"{error.example_message(max_request_bytes)} |"
        )
    rows.append(
        "| Odoo's status | Odoo's exception name, e.g. "
        "`odoo.exceptions.MissingError` | Odoo raised an error while running "
        "the method: status and name relayed from Odoo. | Odoo's message |"
    )
    return "\n".join(rows)


def _description(max_request_bytes: int, payload_retention_days: int) -> str:
    debug_hours = int(DEBUG_WINDOW.total_seconds() // 3600)
    return f"""\
Call the models and methods of an Odoo instance from your app, through the
Apik middleware. One endpoint, in the shape of Odoo's JSON-2 API:

```
POST /app/{{app_uuid}}/json/2/{{model}}/{{method}}
```

The middleware checks your key, the app and the key's rights, then relays the
call to the app's Odoo instance and returns Odoo's result unchanged. Nothing
reaches Odoo until every check has passed.

The body is the same whichever API the instance uses. On instances reached
through JSON-2 (Odoo 19 and later), it is relayed as is. On instances reached
through XML-RPC (typically Odoo 18 and earlier), the middleware adapts the
call: the main parameters of the methods in the **Rights** table (for example
`vals` for `write`, `domain` for `search_read`) are passed where Odoo expects
them, so the same JSON body works on both, apart from the XML-RPC value limits
noted under Errors. Any other parameter is passed by name, unchanged: on older Odoo
versions its name may differ, and Odoo's error is then relayed. Use the Odoo 19
parameter names shown in the examples.

## Authentication

Every call carries two things:

- **The app's API key**, in the `X-API-Key` header. Keys are created on the
  app page; the full key is shown only once, when it is created. A revoked or
  expired key is refused.
- **The app's UUID**, in the URL (`app_uuid`). The app page shows it, with the
  full base URL. The key must belong to that app.

```http
POST /app/3f2a9c1e-8b7d-4e6f-9a01-2c3d4e5f6a7b/json/2/res.partner/search_read
X-API-Key: <your API key>
Content-Type: application/json

{{"domain": [["is_company", "=", true]], "fields": ["name", "email"], "limit": 10}}
```

A missing or invalid key, a malformed or unknown UUID, and a key of another app
all get the same `401 apik_middleware.InvalidApiKey`: the answer never reveals
which apps exist.

## Request body

The body is a JSON object. An empty body counts as `{{}}`.

| Key | Type | Meaning |
|---|---|---|
| `ids` | array of integers | Optional. The records the method acts on, e.g. for `read`, `write` and `unlink`. Booleans are not accepted as integers. |
| `context` | object | Optional. The Odoo context, e.g. `{{"lang": "fr_FR", "tz": "Europe/Brussels"}}`. |
| any other key | any JSON value | A named parameter of the method (`domain`, `fields`, `limit`, `vals`, …), passed to Odoo unchanged. |

A body that is not a JSON object, an `ids` that is not a list of integers, or a
`context` that is not an object is refused with
`422 apik_middleware.ValidationError`, before Odoo is contacted.

The answer to a successful call is Odoo's result, with status 200: a list of
records, a list of ids, a number, `true`, … depending on the method.

## Rights

Each API key holds rights per model. A call is allowed only if its method
belongs to a right the key holds on that model:

{_rights_table()}

Any other method is refused with `403 apik_middleware.AccessDenied`. Rights are
set per key on the app page (**Rights** action of each key).

## Models

A call can only reach a model that is in the instance's catalogue, available,
**and allowed for apps** by the instance. A fresh instance allows no model:
an instance admin chooses which ones apps may use, and the key's rights apply
only within that set. If a model you need is refused with
`Model <model> is not enabled for apps on this instance`, ask an instance
admin.

## Errors

Every error has the JSON-2 shape:

```json
{{
  "name": "apik_middleware.AccessDenied",
  "message": "API key lacks the 'write' right on model res.partner",
  "arguments": ["API key lacks the 'write' right on model res.partner"],
  "context": {{}}
}}
```

Errors answered by the middleware use the `apik_middleware.` prefix:

{_errors_table(max_request_bytes)}

Checks run in this order, and the first failure answers: key and app UUID
(401), app enabled (403), body size (413), body shape (422), then model
available, model allowed, method in the mapping, right held (403). On
XML-RPC instances only, a body that passes all of these but cannot be encoded
for XML-RPC (an integer above 2147483647, such as a millisecond timestamp or
an amount in cents) answers 422 `apik_middleware.ValidationError` last. Refusals
caused by your call name what is missing (model, method or right), for
example:

- `Model <model> is not available through the middleware`
- `Model <model> is not enabled for apps on this instance`
- `Method <method> is not allowed through the middleware`
- `API key lacks the '<right>' right on model <model>`

**Errors raised by Odoo** are relayed as Odoo raised them: the status and name
come from Odoo, with Odoo's `message`, `arguments` and `context`. Odoo's server
traceback is never passed on.

- On JSON-2 instances, the status and name are Odoo's own, e.g.
  `404 odoo.exceptions.MissingError` when writing a deleted record, or
  `422 odoo.exceptions.ValidationError` when a constraint fails.
- On XML-RPC instances, the middleware derives them from the XML-RPC fault:
  access errors give `403 odoo.exceptions.AccessError`, user errors give
  `422 odoo.exceptions.UserError` (`MissingError` and `ValidationError`
  included, which XML-RPC does not tell apart), and other errors give 500 with
  the exception name found in the fault.

Do not confuse `apik_middleware.ValidationError` (your body is malformed) with
`odoo.exceptions.ValidationError` (Odoo refused the values), nor
`apik_middleware.InstanceAuthFailed` (the instance's own Odoo credentials) with
`apik_middleware.InvalidApiKey` (your key).

## Debug mode

Every call that passes the key and app UUID check is recorded in the instance's call log:
time, model, method, status, duration, number of `ids`, the **names** of the
named parameters (never their values), body sizes, and the error name and
message. App members can browse the entries of their apps on the instance's
**Logs** tab.

Request and response bodies are **not** kept, except in debug mode:

- An instance admin turns debug mode on for one app, with the **Debug** switch
  of the app page. It switches itself off after {debug_hours} hours, and an admin
  can switch it off earlier.
- While it is on, each call also keeps the request body as received and the
  response body as returned to the app, errors included. Bodies are stored
  encrypted.
- Bodies are kept for {payload_retention_days} days, then deleted. They are
  visible to instance admins only.

## Limits

- **Request cap:** a request body larger than {_size(max_request_bytes)}
  ({max_request_bytes} bytes) is refused with
  `413 apik_middleware.RequestTooLarge`, before Odoo is contacted.
- **Debug bodies:** in debug mode, at most {_size(PAYLOAD_MAX_BYTES)} is stored
  per body (request or response); beyond that, the stored body is truncated
  and marked as such. The call itself is not affected.
"""


def _operation_description() -> str:
    return """\
Runs `method` on `model` in the app's Odoo instance and returns Odoo's result.

- `model` must be allowed for apps by the instance.
- `method` must be one of the methods of the rights mapping, and the key must
  hold the right that covers it on `model`. Any other method is refused with
  `403 apik_middleware.AccessDenied`.
- The body holds `ids`, `context` and the method's named parameters. See the
  examples, one per method, all on `res.partner`.
"""


def _error_response(status: int, max_request_bytes: int) -> dict:
    examples = {
        error.name.removeprefix("apik_middleware."): {
            "summary": error.name,
            "value": {
                "name": error.name,
                "message": error.example_message(max_request_bytes),
                "arguments": [error.example_message(max_request_bytes)],
                "context": {},
            },
        }
        for error in JSON2_ERRORS
        if error.status == status
    }
    description = _STATUS_TEXT[status]
    if status in (403, 422, 500):
        description += ". Odoo's own errors can also use this status (see the default response)"
    return {
        "description": description + ".",
        "content": {
            "application/json": {
                "schema": {"$ref": ERROR_SCHEMA_REF},
                "examples": examples,
            }
        },
    }


def build_json2_reference(
    max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
    payload_retention_days: int = DEFAULT_PAYLOAD_RETENTION_DAYS,
) -> dict:
    """The OpenAPI 3.1 document of `POST /app/{app_uuid}/json/2/{model}/{method}`.

    Pure and deterministic: the arguments are the deployment's settings
    (`json2_max_request_bytes`, `log_payload_retention_days`). No `servers`:
    the client sets them.
    """
    methods = _methods()
    missing = set(methods) - set(_REQUEST_EXAMPLES)
    if missing:  # a new mapped method needs a hand-written example
        raise RuntimeError(f"No request example for: {', '.join(sorted(missing))}")
    statuses = sorted({error.status for error in JSON2_ERRORS})
    responses: dict = {
        "200": {
            "description": "Odoo's result, unchanged: any JSON value.",
            "content": {
                "application/json": {
                    "schema": {},
                    "examples": _RESPONSE_EXAMPLES,
                }
            },
        },
        **{str(s): _error_response(s, max_request_bytes) for s in statuses},
        "default": {
            "description": "Error raised by Odoo while running the method: status "
            "and name relayed from Odoo, with Odoo's message, arguments and "
            "context. Odoo's traceback is never passed on.",
            "content": {
                "application/json": {
                    "schema": {"$ref": ERROR_SCHEMA_REF},
                    "examples": _ODOO_ERROR_EXAMPLES,
                }
            },
        },
    }
    document = {
        "openapi": "3.1.0",
        "info": {
            "title": "Apik middleware — JSON-2 API for apps",
            "version": "1",
            "description": _description(max_request_bytes, payload_retention_days),
        },
        "security": [{"ApiKey": []}],
        "tags": [
            {
                "name": "JSON-2",
                "description": "Call Odoo model methods through the middleware.",
            }
        ],
        "paths": {
            PATH: {
                "post": {
                    "tags": ["JSON-2"],
                    "operationId": "callOdooMethod",
                    "summary": "Call an Odoo model method",
                    "description": _operation_description(),
                    "parameters": [
                        {
                            "name": "app_uuid",
                            "in": "path",
                            "required": True,
                            "description": "The app's public UUID, shown on the "
                            "app page. The API key must belong to this app.",
                            "schema": {"type": "string", "format": "uuid"},
                        },
                        {
                            "name": "model",
                            "in": "path",
                            "required": True,
                            "description": "Technical name of an Odoo model the "
                            "instance allows for apps.",
                            "schema": {"type": "string"},
                            "example": "res.partner",
                        },
                        {
                            "name": "method",
                            "in": "path",
                            "required": True,
                            "description": "A method of the rights mapping. Any "
                            "other method is refused with 403 "
                            "`apik_middleware.AccessDenied`.",
                            "schema": {"type": "string", "enum": methods},
                            "example": "search_read",
                        },
                    ],
                    "requestBody": {
                        "required": False,
                        "description": "A JSON object; an empty body counts as `{}`.",
                        "content": {
                            "application/json": {
                                "schema": _BODY_SCHEMA,
                                "examples": {m: _REQUEST_EXAMPLES[m] for m in methods},
                            }
                        },
                    },
                    "responses": responses,
                }
            }
        },
        "components": {
            "securitySchemes": {
                "ApiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key"}
            },
            "schemas": {
                "Json2Error": {
                    "type": "object",
                    "required": ["name", "message", "arguments", "context"],
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "`apik_middleware.<Error>` for errors "
                            "of the middleware; Odoo's exception name for errors "
                            "raised by Odoo.",
                        },
                        "message": {"type": "string"},
                        "arguments": {
                            "type": "array",
                            "items": {},
                            "description": "The exception's arguments; for errors "
                            "of the middleware, `[message]`.",
                        },
                        "context": {"type": "object", "additionalProperties": True},
                    },
                },
            },
        },
    }
    # The module-level examples are shared: callers get their own copy.
    return copy.deepcopy(document)
