from __future__ import annotations

import json
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

from .exceptions import (
    PosthornAuthError,
    PosthornConflictError,
    PosthornHTTPError,
    PosthornRateLimitError,
    PosthornResponseError,
    PosthornTransportError,
    PosthornValidationError,
)
from .models import DryRunResponse, PreparedMessage, SuccessResponse, ValidationErrorBody


JSON_CONTENT_TYPE = "application/json"


class PosthornClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        *,
        default_path: str | None = None,
        timeout: float = 10.0,
        user_agent: str = "python-posthorn/0.1",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.default_path = default_path
        self.timeout = timeout
        self.user_agent = user_agent

    def healthz(self) -> str:
        response = self._request("GET", "/healthz", authenticated=False)
        return response["text"]

    def metrics(self) -> str:
        response = self._request("GET", "/metrics", authenticated=False)
        return response["text"]

    def send(
        self,
        payload: dict[str, Any],
        *,
        path: str | None = None,
        idempotency_key: str | None = None,
    ) -> SuccessResponse | DryRunResponse:
        if not isinstance(payload, dict):
            raise TypeError("payload must be a dict")
        resolved_path = self._resolve_path(path)
        headers: dict[str, str] = {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        response = self._request(
            "POST",
            resolved_path,
            json_body=payload,
            headers=headers,
            authenticated=True,
        )
        return self._parse_success_body(response["json"])

    def send_to_override(
        self,
        payload: dict[str, Any],
        to_override: str | list[str],
        *,
        path: str | None = None,
        idempotency_key: str | None = None,
    ) -> SuccessResponse | DryRunResponse:
        body = dict(payload)
        body["to_override"] = to_override
        return self.send(body, path=path, idempotency_key=idempotency_key)

    def _resolve_path(self, path: str | None) -> str:
        candidate = path or self.default_path
        if not candidate:
            raise ValueError("path must be provided or default_path must be set")
        if not candidate.startswith("/"):
            raise ValueError("path must start with '/'")
        return candidate

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        authenticated: bool,
    ) -> dict[str, Any]:
        req_headers = {
            "Accept": "application/json",
            "User-Agent": self.user_agent,
        }
        if headers:
            req_headers.update(headers)
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            req_headers["Content-Type"] = JSON_CONTENT_TYPE
        if authenticated:
            if not self.api_key:
                raise ValueError("api_key is required for authenticated requests")
            req_headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib_request.Request(
            self.base_url + path,
            data=data,
            headers=req_headers,
            method=method,
        )
        try:
            with urllib_request.urlopen(req, timeout=self.timeout) as resp:
                return self._handle_response(resp.status, resp.headers, resp.read())
        except urllib_error.HTTPError as exc:
            body = exc.read()
            return self._handle_error_response(exc.code, exc.headers, body)
        except urllib_error.URLError as exc:
            raise PosthornResponseError(f"request failed: {exc.reason}") from exc

    def _handle_response(self, status_code: int, headers: Any, body: bytes) -> dict[str, Any]:
        content_type = headers.get("Content-Type", "")
        text = body.decode("utf-8")
        if 200 <= status_code < 300:
            if JSON_CONTENT_TYPE in content_type:
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise PosthornResponseError(f"invalid JSON response: {exc}") from exc
                if not isinstance(parsed, dict):
                    raise PosthornResponseError("expected JSON object response")
                return {"status_code": status_code, "content_type": content_type, "text": text, "json": parsed}
            return {"status_code": status_code, "content_type": content_type, "text": text}
        return self._raise_for_error(status_code, headers, text, content_type)

    def _handle_error_response(self, status_code: int, headers: Any, body: bytes) -> dict[str, Any]:
        content_type = headers.get("Content-Type", "")
        text = body.decode("utf-8")
        return self._raise_for_error(status_code, headers, text, content_type)

    def _raise_for_error(self, status_code: int, headers: Any, text: str, content_type: str) -> dict[str, Any]:
        normalized_headers = dict(headers.items())
        if status_code == 422 and JSON_CONTENT_TYPE in content_type:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise PosthornResponseError(f"invalid JSON validation response: {exc}") from exc
            validation = self._parse_validation_body(parsed)
            raise PosthornValidationError(
                message=validation.error,
                status_code=status_code,
                body_text=text,
                content_type=content_type,
                response_headers=normalized_headers,
                validation=validation,
            )
        error_cls: type[PosthornHTTPError]
        if status_code == 401:
            error_cls = PosthornAuthError
        elif status_code == 409:
            error_cls = PosthornConflictError
        elif status_code == 429:
            error_cls = PosthornRateLimitError
        elif status_code == 502:
            error_cls = PosthornTransportError
        else:
            error_cls = PosthornHTTPError
        raise error_cls(
            message=text.strip() or f"http {status_code}",
            status_code=status_code,
            body_text=text,
            content_type=content_type,
            response_headers=normalized_headers,
        )

    def _parse_success_body(self, payload: dict[str, Any]) -> SuccessResponse | DryRunResponse:
        status = payload.get("status")
        submission_id = payload.get("submission_id")
        if not isinstance(status, str) or not isinstance(submission_id, str):
            raise PosthornResponseError("missing or invalid success response fields")
        if status == "dry_run":
            prepared = payload.get("prepared_message")
            if not isinstance(prepared, dict):
                raise PosthornResponseError("missing prepared_message in dry-run response")
            prepared_message = PreparedMessage(
                from_=self._require_str(prepared, "from"),
                to=self._require_str_list(prepared, "to"),
                reply_to=self._optional_str(prepared, "reply_to"),
                subject=self._require_str(prepared, "subject"),
                body_text=self._require_str(prepared, "body_text"),
            )
            return DryRunResponse(
                status=status,
                submission_id=submission_id,
                prepared_message=prepared_message,
            )
        return SuccessResponse(status=status, submission_id=submission_id)

    def _parse_validation_body(self, payload: Any) -> ValidationErrorBody:
        if not isinstance(payload, dict):
            raise PosthornResponseError("expected JSON object validation response")
        fields = payload.get("fields") or {}
        if not isinstance(fields, dict):
            raise PosthornResponseError("expected object in validation response fields")
        normalized_fields: dict[str, str] = {}
        for key, value in fields.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise PosthornResponseError("validation fields must be string-to-string")
            normalized_fields[key] = value
        error = payload.get("error")
        code = payload.get("code")
        if not isinstance(error, str) or not isinstance(code, str):
            raise PosthornResponseError("missing error/code in validation response")
        return ValidationErrorBody(error=error, code=code, fields=normalized_fields)

    @staticmethod
    def _require_str(payload: dict[str, Any], key: str) -> str:
        value = payload.get(key)
        if not isinstance(value, str):
            raise PosthornResponseError(f"missing or invalid field: {key}")
        return value

    @staticmethod
    def _optional_str(payload: dict[str, Any], key: str) -> str | None:
        value = payload.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise PosthornResponseError(f"invalid field: {key}")
        return value

    @staticmethod
    def _require_str_list(payload: dict[str, Any], key: str) -> list[str]:
        value = payload.get(key)
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise PosthornResponseError(f"missing or invalid field: {key}")
        return list(value)

    def as_dict(self) -> dict[str, Any]:
        return {
            "base_url": self.base_url,
            "default_path": self.default_path,
            "timeout": self.timeout,
            "user_agent": self.user_agent,
            "has_api_key": self.api_key is not None,
        }
