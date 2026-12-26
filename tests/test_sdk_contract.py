"""Standalone contract tests for kanadroute-sdk (zero dependency on kernel)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from kanadroute_sdk import (
    AccountActionSpec,
    AccountContext,
    ActionFollowUp,
    ActionFollowUpOption,
    ActionResult,
    CanonicalChatRequest,
    ConcurrencyBucket,
    ConcurrencyPolicy,
    FieldHint,
    ImportedAccountBundle,
    ModelDescriptor,
    PluginManifest,
    PluginUISchema,
    PreparedRequest,
    ProviderPlugin,
    StreamEvent,
    StreamEventKind,
    UpstreamError,
    UpstreamErrorKind,
    UsageData,
    __version__,
)
from kanadroute_sdk.testing import DummyKernelContext, verify_plugin_contract
from pydantic import BaseModel


class _InlineConfig(BaseModel):
    limit: int = 2


class _InlinePlugin(ProviderPlugin):
    def get_config_model(self) -> type[BaseModel]:
        return _InlineConfig

    def get_account_concurrency_default(self) -> int:
        return 2

    def get_global_concurrency_default(self) -> int:
        return 5

    def get_concurrency_scope(self, account: AccountContext) -> tuple[str | None, int]:
        return (f"{self.manifest.id}:{account.region}", 4)

    def reject_on_account_concurrency_limit(self) -> bool:
        return True

    def requires_unique_device_id(self) -> bool:
        return True

    def get_ui_schema(self) -> PluginUISchema:
        return PluginUISchema(
            account_actions=[
                AccountActionSpec(
                    id="pick",
                    label="Pick",
                    input_fields=[FieldHint(name="query", label="Query")],
                    submit_label="Fetch",
                ),
                AccountActionSpec(id="commit", label="Commit", hidden=True),
            ]
        )

    async def fetch_models(
        self,
        account: AccountContext | None,
        *,
        region: str = "default",
        force: bool = False,  # noqa: ARG002
    ) -> list[ModelDescriptor]:
        if account is None:
            return []
        return [ModelDescriptor(id="m1", region=region)]

    async def prepare_request(
        self,
        account: AccountContext,  # noqa: ARG002
        req: CanonicalChatRequest,
    ) -> PreparedRequest:
        return PreparedRequest(url="mock://inline", method="POST", body={}, model_id=req.model)

    async def stream_chat(
        self,
        account: AccountContext,  # noqa: ARG002
        prepared: PreparedRequest,  # noqa: ARG002
    ) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(
            kind=StreamEventKind.FINISH,
            finish_reason="stop",
            usage=UsageData(prompt_tokens=1, completion_tokens=1, total_tokens=2, extra={"custom": 1}),
        )
        yield StreamEvent(kind=StreamEventKind.DONE)


def test_sdk_version_and_manifest_replaces_ids() -> None:
    assert __version__ == "1.1.0"
    manifest = PluginManifest(
        id="new-id",
        name="New Plugin",
        version="1.0.0",
        entry_point="pkg.mod:Cls",
        replaces_ids=["old-id", " old-id ", "legacy_id"],
    )
    assert manifest.replaces_ids == ["old-id", "legacy_id"]

    with pytest.raises(ValueError, match="cannot list itself"):
        PluginManifest(
            id="same-id",
            name="Same",
            version="1.0.0",
            entry_point="pkg.mod:Cls",
            replaces_ids=["same-id"],
        )


def test_legacy_concurrency_hooks_aggregate_into_policy() -> None:
    manifest = PluginManifest(
        id="demo",
        name="Demo",
        version="1.0.0",
        entry_point="pkg.mod:Cls",
    )
    plugin = _InlinePlugin(manifest)
    acc = AccountContext(id="a1", plugin_id="demo", region="cn")
    policy = plugin.get_concurrency_policy(acc)
    assert isinstance(policy, ConcurrencyPolicy)
    assert policy.on_saturated == "fail_fast"
    assert [(b.key, b.limit) for b in policy.buckets] == [
        ("plugin:demo", 5),
        ("demo:cn", 4),
        ("account:a1", 2),
    ]
    assert all(isinstance(b, ConcurrencyBucket) for b in policy.buckets)


def test_action_followup_and_error_directives() -> None:
    res = ActionResult(
        ok=True,
        message="select items",
        refresh_models=True,
        refresh_pool=True,
        follow_up=ActionFollowUp(
            kind="multi_select",
            title="Select",
            submit_action_id="commit",
            submit_field="items",
            options=[ActionFollowUpOption(value="v1", label="V1", badge="new")],
        ),
    )
    dumped = res.model_dump()
    assert dumped["refresh_models"] is True
    assert dumped["refresh_pool"] is True
    assert dumped["follow_up"]["kind"] == "multi_select"

    err = UpstreamError(
        UpstreamErrorKind.SOFT_RATE,
        "retry",
        http_status=429,
        retry_action="backoff_same_account",
        backoff_seconds=1.5,
        skip_cooldown=True,
    )
    assert err.retry_action == "backoff_same_account"
    assert err.backoff_seconds == 1.5
    assert err.skip_cooldown is True


def test_validate_account_bundle_and_rank_accounts_defaults() -> None:
    manifest = PluginManifest(
        id="demo",
        name="Demo",
        version="1.0.0",
        entry_point="pkg.mod:Cls",
    )
    plugin = _InlinePlugin(manifest)
    existing = [AccountContext(id="a1", plugin_id="demo", device_id="dev-1")]
    dup = ImportedAccountBundle(device_id="dev-1")
    with pytest.raises(ValueError, match="dev-1"):
        plugin.validate_account_bundle(dup, existing)
    plugin.validate_account_bundle(dup, existing, target_account_id="a1")
    assert plugin.rank_accounts(existing) == existing


async def test_dummy_context_and_verify_plugin_contract(tmp_path: Path) -> None:
    manifest = PluginManifest(
        id="demo",
        name="Demo",
        version="1.0.0",
        entry_point="pkg.mod:Cls",
    )
    plugin = _InlinePlugin(manifest)
    await verify_plugin_contract(plugin, tmp_path)

    async with httpx.AsyncClient() as client:
        ctx = DummyKernelContext("demo", tmp_path, _InlineConfig(), client)
        await ctx.sync_models(force=True)
        assert ctx.model_sync_requests == 1
        assert ctx.get_active_concurrency("demo:cn") == 0
        ctx.active_concurrency["demo:cn"] = 3
        assert ctx.get_active_concurrency("demo:cn") == 3
