"""Core data structures passed across the Kanadroute plugin boundary."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import UpstreamError
from .ui_schema import ActionFollowUp


class HttpClientProfile(BaseModel):
    """Per-plugin HTTPX client tuning profile."""

    http2: bool = True
    connect_timeout: float = 10.0
    read_timeout: float = 300.0
    write_timeout: float = 60.0
    pool_timeout: float = 60.0
    default_headers: dict[str, str] = Field(default_factory=dict)
    follow_redirects: bool = False
    idle_line_timeout: float | None = None


class RefreshPolicy(BaseModel):
    """Governs how the kernel's RefreshCoordinator calls plugin refresh hooks."""

    single_attempt: bool = False
    skew_seconds: int = 300
    auto_keepalive: bool = False
    keepalive_interval_seconds: int = 1800


class ConcurrencyBucket(BaseModel):
    """Single named concurrency quota bucket enforced atomically by the kernel."""

    key: str
    limit: int = 0  # <= 0 means unlimited (still tracked for observability)
    label: str = ""


class ConcurrencyPolicy(BaseModel):
    """Declarative multi-bucket concurrency policy returned by a plugin."""

    buckets: list[ConcurrencyBucket] = Field(default_factory=list)
    on_saturated: Literal["wait", "failover", "fail_fast"] = "wait"
    reject_status: int = 429
    reject_message: str = "并发数超限"
    wait_timeout: float | None = None


@dataclass(slots=True)
class AccountContext:
    """Runtime view of a single upstream account passed to plugin hooks."""

    id: str
    plugin_id: str
    external_uid: str | None = None
    region: str = "default"
    alias: str = ""
    kind: str = "oauth"
    device_id: str | None = None
    email: str | None = None
    enabled: bool = True
    checkin_enabled: bool = True
    reauth_required: bool = False
    cred_generation: int = 1
    concurrency_limit: int = 0
    secrets: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)


class ModelDescriptor(BaseModel):
    """Normalized model metadata exported by a provider plugin."""

    id: str
    display_name: str = ""
    region: str = "default"
    context_window: int | None = None
    min_context_window: int | None = None
    max_output_tokens: int | None = None
    supports_tools: bool = True
    supports_reasoning: bool = False
    supports_vision: bool = False
    reasoning_efforts: list[str] = Field(default_factory=list)
    default_reasoning_effort: str | None = None
    price_factor: float = 1.0
    is_free_model: bool = False
    credit_multiplier: float | None = None
    description: str = ""
    aliases: list[str] = Field(default_factory=list)
    is_default: bool = False
    raw: dict[str, Any] = Field(default_factory=dict)


class CanonicalChatRequest(BaseModel):
    """Provider-neutral chat request normalized from OpenAI Chat / Responses / Anthropic."""

    model_config = ConfigDict(extra="allow")

    model: str
    messages: list[dict[str, Any]]
    stream: bool = False
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    max_completion_tokens: int | None = None
    presence_penalty: float | None = None
    frequency_penalty: float | None = None
    stop: str | list[str] | None = None
    n: int | None = None
    reasoning_effort: str | None = None
    reasoning: dict[str, Any] | None = None
    stream_options: dict[str, Any] | None = None
    extra_body: dict[str, Any] | None = None
    extra_fields: dict[str, Any] = Field(default_factory=dict)
    client_headers: dict[str, str] = Field(default_factory=dict)
    session_key: str | None = None


@dataclass(slots=True)
class PreparedRequest:
    """Serialized upstream HTTP request ready to dispatch."""

    url: str
    method: str = "POST"
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes | dict[str, Any] | None = None
    model_id: str = ""
    stream_state: Any = None


class UsageData(BaseModel):
    """Normalized token and credit usage emitted per request."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0
    cache_creation_tokens: int = 0
    reasoning_tokens: int = 0
    credits: float | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class StreamEventKind(StrEnum):
    DELTA = "delta"
    USAGE = "usage"
    FINISH = "finish"
    ERROR = "error"
    DONE = "done"


@dataclass(slots=True)
class StreamEvent:
    """Single normalized streaming event yielded by a plugin's `stream_chat`."""

    kind: StreamEventKind
    content: str | None = None
    reasoning_content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    custom_tool_calls: list[dict[str, Any]] | None = None
    finish_reason: str | None = None
    usage: UsageData | None = None
    error: UpstreamError | None = None
    raw_chunk: dict[str, Any] | None = None
    role: str | None = None


class QuotaBucket(BaseModel):
    """Single credit/token bucket within an account's quota snapshot."""

    key: str
    label: str
    total: float | None = None
    used: float | None = None
    remaining: float | None = None
    expiring: float | None = None
    unit: str = "credits"
    expires_at: str | None = None
    active: bool = True
    recognized: bool = True


class QuotaSnapshot(BaseModel):
    """Aggregated quota picture for a single upstream account."""

    total_remaining: float | None = None
    total_used: float | None = None
    hard_limit: float | None = None
    unit: str = "credits"
    exceeded: bool = False
    plan: str = ""
    expires_at: str | None = None
    buckets: list[QuotaBucket] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class RefreshOutcome(BaseModel):
    """Result returned by `ProviderPlugin.refresh_account`."""

    updated: bool = False
    secrets: dict[str, Any] | None = None
    state_patch: dict[str, Any] = Field(default_factory=dict)
    external_uid: str | None = None
    email: str | None = None
    mark_reauth: bool = False
    error: str | None = None


class ImportedAccountBundle(BaseModel):
    """Account payload decoded from a plugin import flow or OAuth completion."""

    external_uid: str | None = None
    region: str = "default"
    alias: str = ""
    kind: str = "oauth"
    device_id: str | None = None
    email: str | None = None
    enabled: bool = True
    checkin_enabled: bool = True
    concurrency_limit: int = 0
    secrets: dict[str, Any] = Field(default_factory=dict)
    state: dict[str, Any] = Field(default_factory=dict)


class ImportedCredentialFile(BaseModel):
    """Single uploaded credential file forwarded to `ProviderPlugin.import_account`."""

    filename: str = ""
    content: str = ""
    data: Any = None


class CredentialImportPayload(BaseModel):
    """Standardized credential import payload supporting files, pasted text, and form params."""

    files: list[ImportedCredentialFile] = Field(default_factory=list)
    data: Any = None
    raw_text: str = ""
    region: str | None = None
    reauth_account_id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


_IMPORT_WRAPPER_KEYS = frozenset({"files", "data", "raw_text", "region", "reauth_account_id", "params"})


def extract_import_json_documents(payload: dict[str, Any]) -> list[Any]:
    """Extract parsed JSON documents from any standard or legacy `import_account` payload.

    Supports:
    1. Multi-file `files` list (`{"data": ...}` or `{"content": "<json>", "filename": ...}` or raw dicts)
    2. Pre-parsed `data` field (object or array)
    3. Pasted JSON string in `raw_text`
    4. Legacy raw JSON object passed directly as `payload`
    """
    if not isinstance(payload, dict):
        raise ValueError("导入载荷必须是 JSON 对象")

    docs: list[Any] = []
    files = payload.get("files")
    if isinstance(files, list) and files:
        for entry in files:
            if isinstance(entry, dict) and "data" in entry and entry["data"] is not None:
                docs.append(entry["data"])
            elif isinstance(entry, dict) and isinstance(entry.get("content"), str):
                filename = str(entry.get("filename") or "上传文件").strip() or "上传文件"
                raw = entry["content"].strip()
                if not raw:
                    raise ValueError(f"文件「{filename}」内容为空")
                try:
                    docs.append(json.loads(raw))
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"文件「{filename}」不是有效的 JSON（第 {exc.lineno} 行第 {exc.colno} 列）"
                    ) from None
            else:
                docs.append(entry)
    elif "data" in payload and payload["data"] is not None:
        docs.append(payload["data"])
    elif isinstance(payload.get("raw_text"), str) and payload["raw_text"].strip():
        try:
            docs.append(json.loads(payload["raw_text"].strip()))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"导入内容不是有效的 JSON（第 {exc.lineno} 行第 {exc.colno} 列）"
            ) from None
    elif any(key not in _IMPORT_WRAPPER_KEYS for key in payload):
        docs.append(payload)

    if not docs:
        raise ValueError("未提供可解析的凭据内容")
    return docs


class ExportedCredentialFile(BaseModel):
    """Portable unredacted credential download produced by a plugin."""

    filename: str
    content_type: str = "application/json"
    content: bytes


class AuthFlowSession(BaseModel):
    """Active interactive onboarding session tracked by OAuthHub."""

    session_id: str
    plugin_id: str
    flow_id: str
    region: str = "default"
    target_account_id: str | None = None
    status: Literal["pending", "completed", "error", "cancelled", "expired"] = "pending"
    auth_url: str | None = None
    callback_url: str | None = None
    user_code: str | None = None
    message: str = ""
    created_at: float = 0.0
    expires_at: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class AuthFlowPollResult(BaseModel):
    """Response from polling or submitting a callback for an interactive auth flow."""

    status: Literal["pending", "completed", "error", "cancelled", "expired"]
    message: str = ""
    account_bundle: ImportedAccountBundle | None = None
    reauth_account_id: str | None = None
    error_code: str | None = None


class ActionResult(BaseModel):
    """Result returned by single-account or batch custom plugin actions."""

    ok: bool
    message: str = ""
    status: str = "ok"
    data: dict[str, Any] = Field(default_factory=dict)
    state_patch: dict[str, Any] | None = None
    quota: QuotaSnapshot | None = None
    refresh_models: bool = False
    refresh_pool: bool = False
    follow_up: ActionFollowUp | None = None


class ScheduledJobSpec(BaseModel):
    """Declarative background job registered by a plugin."""

    id: str
    label: str
    trigger: Literal["cron", "interval"] = "cron"
    cron: str | None = None
    interval_seconds: int | None = None
    timezone: str = "Asia/Shanghai"
    enabled: bool = True
    run_on_startup: bool = False
    handler_name: str
