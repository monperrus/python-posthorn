from __future__ import annotations

from dataclasses import dataclass

from .models import ValidationErrorBody


@dataclass
class PosthornAPIError(Exception):
    message: str

    def __str__(self) -> str:
        return self.message


@dataclass
class PosthornHTTPError(PosthornAPIError):
    status_code: int
    body_text: str
    content_type: str
    response_headers: dict[str, str]


@dataclass
class PosthornValidationError(PosthornHTTPError):
    validation: ValidationErrorBody


class PosthornAuthError(PosthornHTTPError):
    pass


class PosthornRateLimitError(PosthornHTTPError):
    pass


class PosthornConflictError(PosthornHTTPError):
    pass


class PosthornTransportError(PosthornHTTPError):
    pass


class PosthornResponseError(PosthornAPIError):
    pass
