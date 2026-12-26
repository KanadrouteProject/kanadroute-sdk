"""Base abstract contract for all Kanadroute provider plugins."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from .context import KernelContext
from .errors import UpstreamError, UpstreamErrorKind
from .manifest import PluginManifest
from .types import (
    AccountContext,
    ActionResult,
    AuthFlowPollResult,
    AuthFlowSession,
    CanonicalChatRequest,
    ConcurrencyBucket,
    ConcurrencyPolicy,
    ExportedCredentialFile,
    HttpClientProfile,
    ImportedAccountBundle,
    ModelDescriptor,
    PreparedRequest,
    QuotaSnapshot,
    RefreshOutcome,
    RefreshPolicy,
    ScheduledJobSpec,
    StreamEvent,
)
from .ui_schema import BuiltinPagePayload, DetailSection, PluginUISchema


class EmptyPluginConfig(BaseModel):
    """Default empty config model for plugins requiring no settings."""


class ProviderPlugin(ABC):
    """Abstract base class implemented by both built-in and uploaded plugins."""

    manifest: PluginManifest

    def __init__(self, manifest: PluginManifest) -> None:
        self.manifest = manifest
        self.ctx: KernelContext | None = None

    async def on_load(self, ctx: KernelContext) -> None:
        self.ctx = ctx

    async def on_unload(self) -> None:
        self.ctx = None

    async def on_config_updated(self, old_cfg: BaseModel, new_cfg: BaseModel) -> None:  # noqa: ARG002
        return None

    def get_config_model(self) -> type[BaseModel]:
        return EmptyPluginConfig

    def get_ui_schema(self) -> PluginUISchema:
        return PluginUISchema()

    def get_http_profile(self) -> HttpClientProfile:
        return HttpClientProfile()

    def get_refresh_policy(self) -> RefreshPolicy:
        return RefreshPolicy()

    def get_pool_strategy(self) -> str:
        return self.manifest.pool_strategy_default

    def get_free_model_patterns(self) -> list[str]:
        return []

    def is_free_model(self, model_id: str) -> bool:  # noqa: ARG002
        return False

    def allow_cross_account_failover(self) -> bool:
        return self.manifest.failover_default

    def requires_unique_device_id(self) -> bool:
        return False

    def get_account_concurrency_default(self) -> int:
        return 0

    def get_global_concurrency_default(self) -> int:
        return 0

    def get_account_concurrency_limit(self, account: AccountContext) -> int:
        """Return effective per-account concurrency limit (0 = unlimited).

        Subclasses supporting region-specific defaults may override this while
        keeping `account.concurrency_limit > 0` as the per-account override.
        """
        if account.concurrency_limit > 0:
            return account.concurrency_limit
        return self.get_account_concurrency_default()

    def get_concurrency_scope(self, account: AccountContext) -> tuple[str | None, int]:  # noqa: ARG002
        """Return `(scope_key, total_limit)` for region/edition-scoped total concurrency.

        A `total_limit` of `0` means unlimited, while still returning a non-empty
        `scope_key` lets the concurrency manager track active counts for live updates.
        """
        return (None, 0)

    def reject_on_account_concurrency_limit(self) -> bool:
        """When True, fail fast with HTTP 429 instead of queuing for a concurrency slot."""
        return False

    def get_concurrency_policy(
        self,
        account: AccountContext,
        req: CanonicalChatRequest | None = None,  # noqa: ARG002
    ) -> ConcurrencyPolicy:
        """Return the declarative multi-bucket concurrency policy for a request/account.

        The default implementation aggregates the legacy concurrency hooks so 1.0.x
        plugins remain fully compatible without modification.
        """
        buckets: list[ConcurrencyBucket] = []
        plugin_limit = self.get_global_concurrency_default()
        if plugin_limit > 0:
            buckets.append(
                ConcurrencyBucket(
                    key=f"plugin:{self.manifest.id}",
                    limit=plugin_limit,
                    label="插件总并发数",
                )
            )
        scope_key, scope_limit = self.get_concurrency_scope(account)
        if scope_key:
            buckets.append(
                ConcurrencyBucket(
                    key=scope_key,
                    limit=scope_limit,
                    label="区域总并发数",
                )
            )
        acc_limit = self.get_account_concurrency_limit(account)
        buckets.append(
            ConcurrencyBucket(
                key=f"account:{account.id}",
                limit=acc_limit,
                label="单账号并发数",
            )
        )
        return ConcurrencyPolicy(
            buckets=buckets,
            on_saturated="fail_fast" if self.reject_on_account_concurrency_limit() else "wait",
        )

    def validate_account_bundle(
        self,
        bundle: ImportedAccountBundle,
        existing_accounts: list[AccountContext],
        *,
        target_account_id: str | None = None,
    ) -> None:
        """Validate an incoming account bundle before persistence.

        Raise `ValueError` with a user-facing message to reject with HTTP 409.
        """
        if self.requires_unique_device_id() and bundle.device_id:
            for existing in existing_accounts:
                if existing.id != target_account_id and existing.device_id == bundle.device_id:
                    raise ValueError(
                        f"Device ID '{bundle.device_id}' is already bound to another account"
                    )

    def rank_accounts(
        self,
        candidates: list[AccountContext],
        req: CanonicalChatRequest | None = None,  # noqa: ARG002
    ) -> list[AccountContext]:
        """Optionally filter or reorder eligible candidate accounts before dispatch."""
        return candidates

    # --- Catalog ---

    @abstractmethod
    async def fetch_models(
        self,
        account: AccountContext | None,
        *,
        region: str = "default",
        force: bool = False,
    ) -> list[ModelDescriptor]:
        """Return upstream models available for this plugin/region."""

    def resolve_model_alias(self, requested_id: str) -> tuple[str, str | None] | None:
        """Optionally resolve a requested alias to `(upstream_model_id, region)`."""
        return None

    def get_pricing_defaults(self) -> dict[str, dict[str, float]]:
        """Optional default pricing table keyed by model id (RMB per 1M tokens)."""
        return {}

    # --- Inference ---

    @abstractmethod
    async def prepare_request(
        self,
        account: AccountContext,
        req: CanonicalChatRequest,
    ) -> PreparedRequest:
        """Translate a canonical chat request into an upstream HTTP request."""

    @abstractmethod
    def stream_chat(
        self,
        account: AccountContext,
        prepared: PreparedRequest,
    ) -> AsyncIterator[StreamEvent]:
        """Execute `prepared` and yield normalized `StreamEvent` items."""

    def classify_error(
        self,
        *,
        http_status: int,
        body: bytes | str | dict[str, Any],
        headers: dict[str, str] | None = None,  # noqa: ARG002
        model_id: str | None = None,
    ) -> UpstreamError:
        """Map an upstream error status/body to a structured `UpstreamError`."""
        text = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else str(body)
        if http_status in (401,):
            return UpstreamError(UpstreamErrorKind.AUTH, text[:400], http_status=401, model_id=model_id)
        if http_status == 402:
            return UpstreamError(
                UpstreamErrorKind.HARD_CREDIT, text[:400], http_status=402, model_id=model_id
            )
        if http_status == 429:
            return UpstreamError(
                UpstreamErrorKind.SOFT_RATE, text[:400], http_status=429, model_id=model_id
            )
        if http_status == 404:
            return UpstreamError(
                UpstreamErrorKind.NOT_FOUND, text[:400], http_status=404, model_id=model_id
            )
        if http_status >= 500:
            return UpstreamError(
                UpstreamErrorKind.SERVER, text[:400], http_status=http_status, model_id=model_id
            )
        return UpstreamError(
            UpstreamErrorKind.CLIENT, text[:400], http_status=http_status or 400, model_id=model_id
        )

    # --- Token lifecycle ---

    async def refresh_account(
        self,
        account: AccountContext,  # noqa: ARG002
        *,
        force: bool = False,  # noqa: ARG002
    ) -> RefreshOutcome:
        return RefreshOutcome(updated=False)

    def account_needs_refresh(self, account: AccountContext, skew_seconds: int) -> bool:  # noqa: ARG002
        return False

    # --- Interactive auth & import/export ---

    async def start_auth_flow(
        self,
        flow_id: str,
        params: dict[str, Any],  # noqa: ARG002
        *,
        region: str = "default",  # noqa: ARG002
        target_account: AccountContext | None = None,  # noqa: ARG002
    ) -> AuthFlowSession:
        raise NotImplementedError(f"Auth flow '{flow_id}' is not implemented by {self.manifest.id}")

    async def poll_auth_flow(self, session: AuthFlowSession) -> AuthFlowPollResult:
        raise NotImplementedError(f"Auth flow polling is not implemented by {self.manifest.id}")

    async def submit_auth_callback(
        self,
        session: AuthFlowSession,  # noqa: ARG002
        callback_url: str,  # noqa: ARG002
    ) -> AuthFlowPollResult:
        raise NotImplementedError(f"Manual callback is not implemented by {self.manifest.id}")

    async def cancel_auth_flow(self, session: AuthFlowSession) -> None:  # noqa: ARG002
        return None

    async def import_account(
        self,
        format_id: str,
        payload: dict[str, Any],  # noqa: ARG002
    ) -> list[ImportedAccountBundle]:
        raise NotImplementedError(f"Import format '{format_id}' is not implemented by {self.manifest.id}")

    async def export_account(self, account: AccountContext) -> ExportedCredentialFile:  # noqa: ARG002
        raise NotImplementedError(f"Export is not implemented by {self.manifest.id}")

    # --- Quota, Actions, Details & Jobs ---

    async def fetch_quota(self, account: AccountContext) -> QuotaSnapshot | None:  # noqa: ARG002
        return None

    async def execute_action(
        self,
        action_id: str,
        account: AccountContext | None,  # noqa: ARG002
        params: dict[str, Any],  # noqa: ARG002
    ) -> ActionResult:
        raise NotImplementedError(f"Action '{action_id}' is not implemented by {self.manifest.id}")

    async def get_account_detail_sections(
        self,
        account: AccountContext,  # noqa: ARG002
    ) -> list[DetailSection]:
        return []

    async def get_builtin_page_data(
        self,
        page_id: str,  # noqa: ARG002
        accounts: list[AccountContext],  # noqa: ARG002
    ) -> BuiltinPagePayload:
        """Return dynamic KPIs, alerts, custom sections, and per-row extras for a builtin page."""
        return BuiltinPagePayload()

    def get_scheduled_jobs(self) -> list[ScheduledJobSpec]:
        return []

    async def run_scheduled_job(self, job_id: str) -> dict[str, Any]:  # noqa: ARG002
        return {"skipped": True}

    def get_custom_router(self) -> APIRouter | None:
        return None
