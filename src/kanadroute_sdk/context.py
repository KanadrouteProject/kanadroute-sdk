"""KernelContext protocol injected into plugins during `on_load`."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

import httpx
from pydantic import BaseModel

from .types import AccountContext


@runtime_checkable
class WalJournalClient(Protocol):
    """Fail-closed write-ahead journal scoped to the owning plugin."""

    async def get(self, account_id: str, biz_date: str) -> dict[str, Any] | None: ...

    async def list_recent(self, account_id: str, limit: int = 60) -> list[dict[str, Any]]: ...

    async def put(
        self,
        account_id: str,
        biz_date: str,
        state: str,
        payload: dict[str, Any],
        *,
        attempt_id: str | None = None,
    ) -> dict[str, Any]: ...

    async def delete(self, account_id: str, biz_date: str) -> bool: ...


@runtime_checkable
class KernelContext(Protocol):
    """Safe, scoped interface exposed by the Kanadroute microkernel to a plugin.

    No database entry points are exposed to plugins; plugin accounts are persisted
    as individual JSON files inside `accounts_dir` (`<plugin_id>/accounts/<id>.json`).
    """

    plugin_id: str
    data_dir: Path
    accounts_dir: Path
    http_client: httpx.AsyncClient
    wal_journal: WalJournalClient
    logger: logging.Logger

    def get_config(self) -> BaseModel: ...

    async def get_accounts(
        self, *, region: str | None = None, enabled_only: bool = False
    ) -> list[AccountContext]: ...

    async def get_account(self, account_id: str) -> AccountContext | None: ...

    async def update_account_state(self, account_id: str, patch: dict[str, Any]) -> None: ...

    async def save_account_secrets(
        self,
        account_id: str,
        secrets: dict[str, Any],
        *,
        increment_generation: bool = False,
        clear_reauth: bool = False,
    ) -> None: ...

    async def mark_account_reauth(
        self,
        account_id: str,
        code: str | None,
        reason: str,
        *,
        expected_generation: int | None = None,
    ) -> bool: ...

    def register_secrets_for_redaction(self, values: list[str]) -> None: ...

    async def emit_alert(
        self,
        event_type: str,
        title: str,
        message: str,
        *,
        severity: str = "warning",
        meta: dict[str, Any] | None = None,
    ) -> None: ...

    async def notify_pool_changed(self) -> None: ...

    async def set_account_credit_cooldown_clear(self, account_id: str) -> None: ...

    async def sync_models(self, *, force: bool = True) -> None: ...

    def get_active_concurrency(self, bucket_key: str) -> int: ...
