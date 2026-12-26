"""Reusable contract test kit for Kanadroute provider plugins."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from .errors import UpstreamError, UpstreamErrorKind
from .manifest import PluginManifest
from .protocol import ProviderPlugin
from .types import AccountContext
from .ui_schema import BuiltinPagePayload, CredentialImportFormat


class InMemoryWalJournal:
    """In-memory fail-closed WAL implementation for plugin contract tests."""

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], dict[str, Any]] = {}

    async def get(self, account_id: str, biz_date: str) -> dict[str, Any] | None:
        row = self._store.get((account_id, biz_date))
        return dict(row) if row else None

    async def list_recent(self, account_id: str, limit: int = 60) -> list[dict[str, Any]]:
        rows = [
            dict(v) for (aid, _), v in self._store.items() if aid == account_id
        ]
        rows.sort(key=lambda r: r.get("biz_date", ""), reverse=True)
        return rows[:limit]

    async def put(
        self,
        account_id: str,
        biz_date: str,
        state: str,
        payload: dict[str, Any],
        *,
        attempt_id: str | None = None,
    ) -> dict[str, Any]:
        doc = {
            "account_id": account_id,
            "biz_date": biz_date,
            "state": state,
            "attempt_id": attempt_id,
            "payload": dict(payload),
            "corrupt": False,
        }
        self._store[(account_id, biz_date)] = doc
        return dict(doc)

    async def delete(self, account_id: str, biz_date: str) -> bool:
        return self._store.pop((account_id, biz_date), None) is not None


class DummyKernelContext:
    """Minimal KernelContext double for unit-testing plugins without booting Kanadroute."""

    def __init__(
        self,
        plugin_id: str,
        data_dir: Path,
        config: BaseModel,
        http_client: httpx.AsyncClient,
        accounts: list[AccountContext] | None = None,
    ) -> None:
        self.plugin_id = plugin_id
        self.data_dir = data_dir
        self.accounts_dir = data_dir / "accounts"
        self.http_client = http_client
        self.wal_journal = InMemoryWalJournal()
        self.logger = logging.getLogger(f"plugin.{plugin_id}")
        self._config = config
        self._accounts: dict[str, AccountContext] = {
            a.id: a for a in (accounts or [])
        }
        self.alerts: list[dict[str, Any]] = []
        self.redacted: list[str] = []
        self.model_sync_requests: int = 0
        self.active_concurrency: dict[str, int] = {}

    def get_config(self) -> BaseModel:
        return self._config

    async def get_accounts(
        self, *, region: str | None = None, enabled_only: bool = False
    ) -> list[AccountContext]:
        items = list(self._accounts.values())
        if region:
            items = [a for a in items if a.region == region]
        if enabled_only:
            items = [a for a in items if a.enabled]
        return items

    async def get_account(self, account_id: str) -> AccountContext | None:
        return self._accounts.get(account_id)

    async def update_account_state(self, account_id: str, patch: dict[str, Any]) -> None:
        acc = self._accounts.get(account_id)
        if acc:
            acc.state.update(patch)

    async def save_account_secrets(
        self,
        account_id: str,
        secrets: dict[str, Any],
        *,
        increment_generation: bool = False,
        clear_reauth: bool = False,
    ) -> None:
        acc = self._accounts.get(account_id)
        if acc:
            acc.secrets = dict(secrets)
            if increment_generation:
                acc.cred_generation += 1
            if clear_reauth:
                acc.reauth_required = False

    async def mark_account_reauth(
        self,
        account_id: str,
        code: str | None,
        reason: str,
        *,
        expected_generation: int | None = None,
    ) -> bool:
        acc = self._accounts.get(account_id)
        if not acc:
            return False
        if expected_generation is not None and acc.cred_generation != expected_generation:
            return False
        acc.reauth_required = True
        acc.state["auth_error_code"] = code
        acc.state["auth_error_reason"] = reason
        return True

    def register_secrets_for_redaction(self, values: list[str]) -> None:
        self.redacted.extend(values)

    async def emit_alert(
        self,
        event_type: str,
        title: str,
        message: str,
        *,
        severity: str = "warning",
        meta: dict[str, Any] | None = None,
    ) -> None:
        self.alerts.append(
            {
                "event_type": event_type,
                "title": title,
                "message": message,
                "severity": severity,
                "meta": meta or {},
            }
        )

    async def notify_pool_changed(self) -> None:
        return None

    async def set_account_credit_cooldown_clear(self, account_id: str) -> None:  # noqa: ARG002
        return None

    async def sync_models(self, *, force: bool = True) -> None:  # noqa: ARG002
        self.model_sync_requests += 1

    def get_active_concurrency(self, bucket_key: str) -> int:
        return self.active_concurrency.get(bucket_key, 0)


async def verify_plugin_contract(plugin: ProviderPlugin, data_dir: Path) -> None:
    """Run core contract assertions against any ProviderPlugin instance."""
    assert isinstance(plugin.manifest, PluginManifest)
    assert isinstance(plugin, ProviderPlugin)

    cfg_model = plugin.get_config_model()
    assert issubclass(cfg_model, BaseModel)
    cfg = cfg_model()
    schema_json = json.dumps(cfg_model.model_json_schema())
    assert schema_json

    ui_schema = plugin.get_ui_schema()
    ui_json = ui_schema.model_dump_json()
    assert ui_json
    seen_import_ids: set[str] = set()
    for imp in ui_schema.import_formats:
        assert isinstance(imp, CredentialImportFormat)
        assert imp.id and imp.id.strip(), "CredentialImportFormat.id must be non-empty"
        assert imp.label and imp.label.strip(), "CredentialImportFormat.label must be non-empty"
        assert imp.id not in seen_import_ids, f"Duplicate import format id '{imp.id}'"
        seen_import_ids.add(imp.id)

    profile = plugin.get_http_profile()
    assert profile.connect_timeout > 0

    err_401 = plugin.classify_error(http_status=401, body="unauthorized")
    assert isinstance(err_401, UpstreamError)
    assert err_401.kind in (UpstreamErrorKind.AUTH, UpstreamErrorKind.SESSION_DEAD)

    err_429 = plugin.classify_error(http_status=429, body="rate limit")
    assert isinstance(err_429, UpstreamError)

    async with httpx.AsyncClient() as client:
        ctx = DummyKernelContext(plugin.manifest.id, data_dir, cfg, client)
        await plugin.on_load(ctx)
        action_ids = {a.id for a in ui_schema.account_actions}
        for page in ui_schema.builtin_pages:
            for aid in page.inline_actions:
                assert aid in action_ids, f"builtin page '{page.id}' inline_action '{aid}' not in account_actions"
            for aid in page.toolbar_actions:
                assert aid in action_ids, f"builtin page '{page.id}' toolbar_action '{aid}' not in account_actions"
            payload = await plugin.get_builtin_page_data(page.id, [])
            assert isinstance(payload, BuiltinPagePayload)
        jobs = plugin.get_scheduled_jobs()
        assert isinstance(jobs, list)
        await plugin.on_unload()
