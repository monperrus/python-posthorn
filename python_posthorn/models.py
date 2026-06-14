from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SuccessResponse:
    status: str
    submission_id: str


@dataclass(frozen=True)
class PreparedMessage:
    from_: str
    to: list[str]
    reply_to: str | None
    subject: str
    body_text: str


@dataclass(frozen=True)
class DryRunResponse:
    status: str
    submission_id: str
    prepared_message: PreparedMessage


@dataclass(frozen=True)
class ValidationErrorBody:
    error: str
    code: str
    fields: dict[str, str]
