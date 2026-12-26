"""Structured upstream error types shared between plugins and the microkernel."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal


class UpstreamErrorKind(StrEnum):
    """Fine-grained error classes driving pool cooldown, failover, and HTTP mapping."""

    AUTH = "auth"
    SESSION_DEAD = "session_dead"
    HARD_CREDIT = "hard_credit"
    SOFT_RATE = "soft_rate"
    MODEL_RATE = "model_rate"
    SESSION_LIMIT = "session_limit"
    FINGERPRINT = "fingerprint"
    BAD_PARAMS = "bad_params"
    NOT_FOUND = "not_found"
    SERVER = "server"
    CLIENT = "client"
    CANCELLED = "cancelled"


class UpstreamError(Exception):
    """Normalized error raised or yielded by a provider plugin."""

    def __init__(
        self,
        kind: UpstreamErrorKind,
        message: str,
        *,
        http_status: int = 502,
        upstream_code: str | None = None,
        retry_after: float | None = None,
        cooldown_until: float | None = None,
        model_id: str | None = None,
        raw_passthrough: bool = False,
        raw_body: bytes | None = None,
        raw_content_type: str | None = None,
        should_mark_reauth: bool = False,
        error_type: str | None = None,
        retry_action: Literal["default", "backoff_same_account", "failover", "abort"] = "default",
        backoff_seconds: float | None = None,
        skip_cooldown: bool = False,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.http_status = http_status
        self.upstream_code = upstream_code
        self.retry_after = retry_after
        self.cooldown_until = cooldown_until
        self.model_id = model_id
        self.raw_passthrough = raw_passthrough
        self.raw_body = raw_body
        self.raw_content_type = raw_content_type
        self.should_mark_reauth = should_mark_reauth
        self.error_type = error_type or _default_error_type(kind)
        self.retry_action = retry_action
        self.backoff_seconds = backoff_seconds
        self.skip_cooldown = skip_cooldown


def _default_error_type(kind: UpstreamErrorKind) -> str:
    return {
        UpstreamErrorKind.AUTH: "authentication_error",
        UpstreamErrorKind.SESSION_DEAD: "authentication_error",
        UpstreamErrorKind.HARD_CREDIT: "insufficient_quota",
        UpstreamErrorKind.SOFT_RATE: "rate_limit_error",
        UpstreamErrorKind.MODEL_RATE: "rate_limit_error",
        UpstreamErrorKind.SESSION_LIMIT: "rate_limit_error",
        UpstreamErrorKind.FINGERPRINT: "upstream_fingerprint_error",
        UpstreamErrorKind.BAD_PARAMS: "invalid_request_error",
        UpstreamErrorKind.NOT_FOUND: "not_found_error",
        UpstreamErrorKind.SERVER: "upstream_error",
        UpstreamErrorKind.CLIENT: "invalid_request_error",
        UpstreamErrorKind.CANCELLED: "request_cancelled",
    }.get(kind, "upstream_error")


class JournalCorruptError(RuntimeError):
    """Raised when a fail-closed WAL journal entry is corrupt or unreadable."""
