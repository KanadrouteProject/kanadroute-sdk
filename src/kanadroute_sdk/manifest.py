"""Plugin manifest schema corresponding to `plugin.toml`."""

from __future__ import annotations

import re
import tomllib
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator

_PLUGIN_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
_ENTRY_POINT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\.]*:[A-Za-z_][A-Za-z0-9_]*$")


class PluginCapability(StrEnum):
    """Capabilities declared by a Kanadroute provider plugin."""

    CHAT = "chat"
    STREAMING = "streaming"
    TOOLS = "tools"
    REASONING = "reasoning"
    VISION = "vision"
    CUSTOM_TOOLS = "custom_tools"
    OAUTH = "oauth"
    PAT = "pat"
    IMPORT_EXPORT = "import_export"
    QUOTA = "quota"
    CHECKIN = "checkin"
    SCHEDULED_JOBS = "scheduled_jobs"
    CUSTOM_ROUTER = "custom_router"
    SINGLE_ACCOUNT_AFFINITY = "single_account_affinity"
    UNIQUE_DEVICE_ID = "unique_device_id"


class PluginManifest(BaseModel):
    """Validated metadata loaded from a plugin's `plugin.toml`."""

    id: str = Field(..., description="Unique lowercase identifier, e.g. 'my-provider'")
    name: str = Field(..., min_length=1, max_length=64)
    version: str = Field(..., min_length=1, max_length=32)
    sdk_version: str = Field(default=">=1.0,<2.0")
    author: str = Field(default="")
    description: str = Field(default="")
    homepage: str = Field(default="")
    entry_point: str = Field(..., description="Python import path in 'module:ClassName' format")
    python_package_dir: str = Field(default="src")
    capabilities: list[PluginCapability] = Field(default_factory=lambda: [PluginCapability.CHAT])
    dependencies: list[str] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=lambda: ["default"])
    failover_default: bool = Field(default=True)
    single_account_affinity_default: bool = Field(default=False)
    pool_strategy_default: str = Field(default="weighted")
    min_kernel_version: str = Field(default="1.0.0")
    replaces_ids: list[str] = Field(
        default_factory=list,
        description="Optional legacy plugin IDs migrated to this plugin ID on discovery/load.",
    )
    icon: str = Field(
        default="plug",
        description="Lucide icon name, or a relative image path such as icon.png / icon.svg",
    )

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        if not _PLUGIN_ID_RE.match(value):
            raise ValueError(
                f"Invalid plugin id '{value}': must match {_PLUGIN_ID_RE.pattern}"
            )
        return value

    @field_validator("entry_point")
    @classmethod
    def _validate_entry_point(cls, value: str) -> str:
        if not _ENTRY_POINT_RE.match(value):
            raise ValueError(
                f"Invalid entry_point '{value}': expected 'module.path:ClassName'"
            )
        return value

    @field_validator("regions")
    @classmethod
    def _validate_regions(cls, value: list[str]) -> list[str]:
        cleaned = [r.strip() for r in value if r and r.strip()]
        return cleaned or ["default"]

    @field_validator("replaces_ids")
    @classmethod
    def _validate_replaces_ids(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in value:
            item = raw.strip()
            if not item:
                continue
            if not _PLUGIN_ID_RE.match(item):
                raise ValueError(
                    f"Invalid replaces_ids entry '{item}': must match {_PLUGIN_ID_RE.pattern}"
                )
            if item not in seen:
                seen.add(item)
                cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def _validate_no_self_replace(self) -> PluginManifest:
        if self.id in self.replaces_ids:
            raise ValueError(f"Plugin '{self.id}' cannot list itself in replaces_ids")
        return self

    @classmethod
    def from_toml_file(cls, path: Path) -> PluginManifest:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        # Support either flat TOML or [plugin] section
        section = raw.get("plugin") if isinstance(raw.get("plugin"), dict) else raw
        return cls.model_validate(section)
