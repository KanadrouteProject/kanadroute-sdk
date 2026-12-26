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
    AuthFlowSpec,
    CanonicalChatRequest,
    ConcurrencyBucket,
    ConcurrencyPolicy,
    CredentialImportFormat,
    CredentialImportPayload,
    FieldHint,
    ImportedAccountBundle,
    ImportedCredentialFile,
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
    extract_import_json_documents,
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
    assert __version__ == "1.2.0"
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


def test_credential_import_format_and_legacy_coercion() -> None:
    schema = PluginUISchema(
        import_formats=[
            CredentialImportFormat(
                id="modern_json",
                label="现代 JSON 导入",
                description="支持上传或粘贴",
                input_mode="file_or_paste",
                supports_reauth=True,
                regions=["cn", "global"],
            ),
            AuthFlowSpec(
                id="legacy_upload",
                label="旧版上传格式",
                description="兼容旧版 AuthFlowSpec",
                kind="file_upload",
                accept=".json",
                supports_reauth=True,
                regions=["cn"],
            ),
            AuthFlowSpec(
                id="legacy_form",
                label="旧版表单格式",
                kind="form",
                fields=[FieldHint(name="token", label="令牌", required=True)],
            ),
        ]
    )
    modern, legacy_upload, legacy_form = schema.import_formats
    assert isinstance(modern, CredentialImportFormat)
    assert modern.supports_reauth is True
    assert modern.multiple is True

    assert isinstance(legacy_upload, CredentialImportFormat)
    assert legacy_upload.id == "legacy_upload"
    assert legacy_upload.input_mode == "file_or_paste"
    assert legacy_upload.multiple is True
    assert legacy_upload.supports_reauth is True

    assert isinstance(legacy_form, CredentialImportFormat)
    assert legacy_form.input_mode == "form"
    assert legacy_form.multiple is False
    assert legacy_form.fields[0].name == "token"

    dict_schema = PluginUISchema.model_validate(
        {
            "import_formats": [
                {"id": "raw_legacy", "label": "旧版字典", "kind": "file_upload", "accept": ".json"}
            ]
        }
    )
    assert isinstance(dict_schema.import_formats[0], CredentialImportFormat)
    assert dict_schema.import_formats[0].multiple is True

    payload_model = CredentialImportPayload(
        files=[ImportedCredentialFile(filename="a.json", content='{"k": 1}', data={"k": 1})],
        region="cn",
    )
    assert payload_model.files[0].filename == "a.json"


def test_extract_import_json_documents_all_shapes() -> None:
    # 1. files with pre-parsed data and raw JSON content
    docs = extract_import_json_documents(
        {
            "files": [
                {"filename": "one.json", "data": {"id": 1}},
                {"filename": "two.json", "content": '{"id": 2}'},
                {"id": 3},
            ]
        }
    )
    assert docs == [{"id": 1}, {"id": 2}, {"id": 3}]

    # 2. data field (dict and list)
    assert extract_import_json_documents({"data": {"a": 1}}) == [{"a": 1}]
    assert extract_import_json_documents({"data": [{"a": 1}, {"a": 2}]}) == [[{"a": 1}, {"a": 2}]]

    # 3. raw_text paste
    assert extract_import_json_documents({"raw_text": '  {"token": "abc"}  '}) == [{"token": "abc"}]

    # 4. legacy raw dict
    assert extract_import_json_documents({"access_token": "tok"}) == [{"access_token": "tok"}]

    # 5. invalid JSON errors do not leak secret contents
    with pytest.raises(ValueError, match="secret.json") as exc_info:
        extract_import_json_documents(
            {"files": [{"filename": "secret.json", "content": "{super-secret-value"}]}
        )
    assert "super-secret-value" not in str(exc_info.value)

    with pytest.raises(ValueError, match="不是有效的 JSON") as exc_info2:
        extract_import_json_documents({"raw_text": "{another-secret"})
    assert "another-secret" not in str(exc_info2.value)

    # 6. empty payloads rejected
    with pytest.raises(ValueError, match="未提供可解析的凭据内容"):
        extract_import_json_documents({})
    with pytest.raises(ValueError, match="未提供可解析的凭据内容"):
        extract_import_json_documents({"files": [], "raw_text": "   ", "region": "cn"})
