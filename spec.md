# Posthorn HTTP API Specification

This document describes Posthorn's HTTP surface by reading the implementation
in `craigmccaskill/posthorn`, not by paraphrasing the marketing docs.

It also includes one set of deployment-specific findings observed against a
live Posthorn instance on `2026-06-14`:

- base URL: `http://rootmab.monperrus.net:8088`
- discovered endpoint path: `/api/send`
- observed required fields on that deployment: `message`, `subject_line`

Scope:

- configured endpoint handlers under the HTTP ingress
- API-key JSON mode, which is the relevant mode for a Python SDK
- common operational endpoints: `/healthz` and `/metrics`

Non-scope:

- SMTP ingress
- provider-specific outbound transport APIs
- config file schema except where it changes HTTP behavior

## 1. API surface

Posthorn serves:

- one `POST` handler per configured endpoint path
- `GET /healthz`
- `GET /metrics`

Configured endpoint paths are not fixed by the binary. The operator chooses
them in config, for example `/api/transactional`.

Live deployment note:

- the instance at `http://rootmab.monperrus.net:8088` exposes `/healthz`,
  `/metrics`, and an API endpoint at `/api/send`

## 2. Common behavior for configured endpoint paths

All configured HTTP endpoints share these rules:

- Method: `POST` only
- Non-`POST` requests return `405 Method Not Allowed`
- Body size is capped by `max_body_size`
- Default `max_body_size` is `1MB` when unset
- On oversized bodies, Posthorn returns `413 Request Entity Too Large`

Successful JSON responses use:

```http
Content-Type: application/json; charset=utf-8
```

## 3. Operational endpoints

### `GET /healthz`

Purpose:

- liveness probe

Response:

- Status: `200 OK`
- Content-Type: `text/plain; charset=utf-8`
- Body:

```text
ok
```

Auth:

- none

### `GET /metrics`

Purpose:

- Prometheus scrape endpoint

Response:

- Status: `200 OK`
- Content-Type: `text/plain; version=0.0.4; charset=utf-8`
- Body: Prometheus text exposition

Auth:

- none

## 4. Endpoint modes

Each configured endpoint runs in one of two modes:

- form mode: browser-style form submission
- API-key mode: JSON over HTTP with Bearer auth

For a Python SDK, the relevant mode is API-key mode:

- endpoint config has `auth = "api-key"`
- endpoint config has one or more `api_keys`

The remainder of this document focuses on API-key mode.

## 5. API-key mode request contract

### 5.1 Method and headers

Request requirements:

- Method: `POST`
- `Authorization: Bearer <token>`
- `Content-Type: application/json`

Accepted `Authorization` scheme:

- `Bearer` is case-insensitive
- examples accepted: `Bearer`, `bearer`, `BEARER`

Examples:

```http
POST /api/transactional HTTP/1.1
Authorization: Bearer valid-key
Content-Type: application/json
```

`Content-Type` parameters are allowed:

- `application/json; charset=utf-8` is accepted

Rejected:

- missing `Authorization` -> `401 Unauthorized`
- wrong auth scheme -> `401 Unauthorized`
- empty Bearer token -> `401 Unauthorized`
- wrong token -> `401 Unauthorized`
- missing `Content-Type` -> `415 Unsupported Media Type`
- non-JSON content types -> `415 Unsupported Media Type`

### 5.2 Request body shape

Top-level JSON must be an object.

Accepted example:

```json
{
  "message": "hello",
  "subject_line": "Reset your password"
}
```

Rejected examples:

- top-level array
- nested objects
- arrays containing objects
- malformed JSON
- trailing JSON content after the first object

Examples of invalid bodies:

```json
["a", "b"]
```

```json
{"user":{"name":"alice"}}
```

```json
{"items":[{"id":1}]}
```

### 5.3 JSON coercion rules

Posthorn parses JSON into a form-like multimap internally. These coercion
rules are part of the effective API contract:

- strings become single values
- booleans become `"true"` or `"false"`
- numbers become strings
- integer-valued numbers render without `.0`
- `null` is treated as absent
- arrays of primitives become multi-value fields
- arrays may contain strings, booleans, numbers, and `null`

Examples:

```json
{
  "count": 42,
  "confirmed": true,
  "price": 19.99,
  "tags": ["urgent", "support"],
  "optional": null
}
```

becomes, effectively:

- `count = "42"`
- `confirmed = "true"`
- `price = "19.99"`
- `tags = ["urgent", "support"]`
- `optional` omitted

For arrays:

- `null` inside an array becomes an empty string element
- nested arrays are rejected

## 6. Authentication

API-key mode uses exact Bearer-token matching against the endpoint's
configured `api_keys`.

Properties:

- comparison is constant-time against configured keys
- matching is exact
- token values are intentionally not returned in responses

Failure response:

```http
401 Unauthorized
Content-Type: text/plain; charset=utf-8

unauthorized
```

Brute-force protection:

- failed auth attempts are rate-limited per client IP
- default budget: `10` failed auth attempts per minute per IP
- once exhausted, further failed auth attempts from that IP return:

```http
429 Too Many Requests

too many failed authentication attempts
```

Successful authenticated requests do not consume this failed-auth budget.

## 7. Rate limiting

Configured endpoint rate limiting applies in both modes, but the key differs:

- form mode: rate limit key is client IP
- API-key mode: rate limit key is the matched API key

For API-key mode this means:

- two different API keys have independent buckets
- rate limiting is not keyed by caller IP after authentication succeeds

Rate-limit failure:

- Status: `429 Too Many Requests`
- Body: plain text

```text
rate limit exceeded
```

## 8. Validation

Validation runs after auth and body parsing.

Supported validation:

- required fields from endpoint config
- email syntax validation for the configured email field

Default email field name:

- `email`

If `email_field` is configured, that field is validated instead.

Validation failure response:

- Status: `422 Unprocessable Entity`
- Content-Type: `application/json; charset=utf-8`

Shape:

```json
{
  "error": "validation failed",
  "code": "validation_failed",
  "fields": {
    "email": "required",
    "contact_address": "invalid email format"
  }
}
```

Field semantics:

- missing required field -> `"required"`
- invalid email syntax -> `"invalid email format"`

If a field is both required and empty, `"required"` wins.

## 9. `to_override`

API-key mode supports a reserved structural JSON field:

- `to_override`

Purpose:

- override the endpoint's configured recipient list for a single request

Accepted shapes:

- string email address
- array of email addresses

Examples:

```json
{
  "message": "hi",
  "to_override": "alice@example.com"
}
```

```json
{
  "message": "hi",
  "to_override": ["alice@example.com", "bob@example.com"]
}
```

Behavior:

- if omitted, the endpoint's configured `to` list is used
- if present, every address must validate
- partial acceptance does not occur

Validation failures:

- empty array -> `422`
- invalid email -> `422`
- any invalid email inside an array -> `422`

Typical error shape:

```json
{
  "error": "validation failed",
  "code": "validation_failed",
  "fields": {
    "to_override": "invalid email address(es): [\"not-an-email\"]"
  }
}
```

Important:

- `to_override` is reserved and is not treated as a template/custom field
- only recipients can be overridden
- sender identity is not overridable

## 10. Success response

Normal successful delivery response:

- Status: `200 OK`
- Content-Type: `application/json; charset=utf-8`

Shape:

```json
{
  "status": "ok",
  "submission_id": "uuid"
}
```

Notes:

- `submission_id` is generated per request
- the response body does not include provider message ID

## 11. Dry-run mode

If an endpoint is configured with `dry_run = true`, Posthorn still performs:

- auth
- parsing
- validation
- template rendering
- `to_override` resolution

But it does not call the outbound transport.

Response:

- Status: `200 OK`
- Content-Type: `application/json; charset=utf-8`

Shape:

```json
{
  "status": "dry_run",
  "submission_id": "uuid",
  "prepared_message": {
    "from": "from@example.com",
    "to": ["alice@example.com"],
    "reply_to": "user@example.com",
    "subject": "Rendered subject",
    "body_text": "Rendered body"
  }
}
```

`reply_to` is omitted when empty.

## 12. Transport failure behavior

If outbound delivery fails terminally, the client receives:

- Status: `502 Bad Gateway`
- Body: plain text

```text
submission could not be delivered
```

Implementation details that affect clients:

- Posthorn retries once on transient transport failures
- Posthorn retries once on upstream `429` transport failures
- terminal failures are not retried
- total request processing is capped by a hard timeout of `10s`

The client-facing body intentionally does not expose provider details.

## 13. Idempotency

API-key mode supports optional:

- `Idempotency-Key` header

Form mode ignores this header.

### 13.1 Key format

If present, the key must pass validation. From tests and implementation:

- empty header is treated the same as absent
- excessively long keys are rejected
- non-printable characters are rejected

Validation failure:

- Status: `400 Bad Request`
- Body: plain text error from key validation

### 13.2 Behavior

If the key is present and valid:

- first request executes normally
- if a matching completed response is cached, Posthorn replays it
- if a matching request is currently in flight, Posthorn returns `409 Conflict`

In-flight collision response:

```http
409 Conflict

duplicate request in flight for this Idempotency-Key
```

### 13.3 Replay semantics

Replay is byte-identical to the cached original response:

- same status
- same body
- same `Content-Type`

Cache scope:

- per endpoint path

Same idempotency key on two different configured endpoints does not collide.

### 13.4 What gets cached

Cached:

- `200 OK`
- `422 Unprocessable Entity`

Not cached:

- `401`
- `409`
- `413`
- `415`
- `429`
- `502`
- other non-`200`/non-`422` responses

This means:

- validation failures are replayable
- transport failures are not frozen in cache

## 14. Plain-text error responses

Unlike `422`, most non-success errors are plain text, not JSON.

Observed plain-text responses:

- `401 unauthorized`
- `409 duplicate request in flight for this Idempotency-Key`
- `413 request body too large (limit: <bytes> bytes)`
- `415 JSON body required (application/json)`
- `429 rate limit exceeded`
- `429 too many failed authentication attempts`
- `502 submission could not be delivered`

Also possible:

- `400 parse JSON: <decoder error>`
- `400 unexpected trailing content after top-level JSON object`
- `400 nested objects are not supported in v1.1 ...`

Implication for a Python SDK:

- do not assume all error responses are JSON
- special-case `422` as structured validation output

## 15. Minimal Python-client contract

A Python SDK only needs to implement this wire behavior:

1. `POST` JSON to an operator-configured path.
2. Send `Authorization: Bearer <api_key>`.
3. Send `Content-Type: application/json`.
4. Optionally send `Idempotency-Key`.
5. Parse:
   - `200` JSON success or dry-run response
   - `422` JSON validation response
   - all other errors as plain text

## 16. Example request/response pairs

### Successful send

Request:

```http
POST /api/transactional HTTP/1.1
Authorization: Bearer valid-key
Content-Type: application/json

{"message":"hello","to_override":"alice@example.com"}
```

Response:

```http
HTTP/1.1 200 OK
Content-Type: application/json; charset=utf-8

{"status":"ok","submission_id":"..."}
```

Live deployment confirmation:

- Date: `2026-06-14`
- URL: `http://rootmab.monperrus.net:8088/api/send`
- Auth: Bearer API key
- Payload:

```json
{
  "subject_line": "python-posthorn live test",
  "message": "hello from python-posthorn"
}
```

- Result:

```json
{
  "status": "ok",
  "submission_id": "ac8c1d88-0960-4d23-b114-77182d434939"
}
```

### Validation failure

Request:

```http
POST /api/transactional HTTP/1.1
Authorization: Bearer valid-key
Content-Type: application/json

{}
```

Response:

```http
HTTP/1.1 422 Unprocessable Entity
Content-Type: application/json; charset=utf-8

{"error":"validation failed","code":"validation_failed","fields":{"name":"required"}}
```

Live deployment confirmation:

- Sending `{}` to `http://rootmab.monperrus.net:8088/api/send` returned `422`
- Observed fields map included:

```json
{
  "message": "required",
  "subject_line": "required"
}
```

### Wrong content type

Request:

```http
POST /api/transactional HTTP/1.1
Authorization: Bearer valid-key
Content-Type: text/plain

hello
```

Response:

```http
HTTP/1.1 415 Unsupported Media Type

JSON body required (application/json)
```

### In-flight idempotency collision

Request:

```http
POST /api/transactional HTTP/1.1
Authorization: Bearer valid-key
Content-Type: application/json
Idempotency-Key: abc-123

{"message":"hello"}
```

Response:

```http
HTTP/1.1 409 Conflict

duplicate request in flight for this Idempotency-Key
```

## 17. Notes for SDK design

The implementation strongly suggests these Python abstractions:

- `PosthornClient(base_url, api_key)`
- `send(path, payload, idempotency_key=None)`
- typed success model for `200`
- typed validation-error model for `422`
- generic HTTP error for everything else

It is not safe to hardcode:

- endpoint path
- required fields
- template field names
- dry-run behavior

Those are endpoint-config dependent.

## 18. Deployment-specific findings from `rootmab.monperrus.net:8088`

These findings are not guaranteed by Posthorn itself; they describe one real
deployment observed on `2026-06-14`.

- `GET /healthz` returned `200 OK` with body `ok`
- `GET /metrics` returned `200 OK` and exposed metrics for endpoint
  `/api/send`
- Probing candidate paths showed:
  - `/api/send` -> `422`
  - `/api/transactional` -> `404`
  - `/api/contact` -> `404`
  - `/transactional` -> `404`
  - `/send` -> `404`
- The `422` response from `/api/send` established that this deployment
  requires at least:
  - `message`
  - `subject_line`
- A real send with those fields succeeded

Practical implication for the Python client:

- for this deployment, configure:
  - `base_url = "http://rootmab.monperrus.net:8088"`
  - `path = "/api/send"`
- and send at minimum:

```json
{
  "subject_line": "...",
  "message": "..."
}
```
