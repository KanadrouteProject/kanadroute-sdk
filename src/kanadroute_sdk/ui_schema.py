"""Declarative UI schema allowing plugins to extend the shadcn/ui console with zero JS build."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class FieldHint(BaseModel):
    """UI rendering hint for a single form field."""

    name: str
    label: str
    description: str = ""
    input_type: Literal[
        "text",
        "password",
        "number",
        "boolean",
        "select",
        "textarea",
        "tags",
        "time",
        "cron",
        "json",
    ] = "text"
    required: bool = False
    default: Any = None
    placeholder: str = ""
    options: list[dict[str, str]] = Field(default_factory=list)
    min_value: float | None = None
    max_value: float | None = None
    group: str = "general"


class SettingsSectionSpec(BaseModel):
    """Logical tab/section in a plugin's configuration sheet."""

    id: str
    title: str
    description: str = ""
    fields: list[FieldHint] = Field(default_factory=list)


class AuthFlowSpec(BaseModel):
    """Interactive account onboarding or import flow declared by a plugin."""

    id: str
    label: str
    description: str = ""
    kind: Literal["device_poll", "loopback_callback", "form", "file_upload"]
    fields: list[FieldHint] = Field(default_factory=list)
    supports_manual_callback: bool = False
    supports_reauth: bool = False
    regions: list[str] = Field(default_factory=lambda: ["default"])
    accept: str = ".json"


class AccountActionSpec(BaseModel):
    """Custom button rendered on account rows or batch action toolbar."""

    id: str
    label: str
    description: str = ""
    variant: Literal["default", "secondary", "outline", "destructive"] = "outline"
    confirm_message: str | None = None
    supports_single: bool = True
    supports_batch: bool = False
    region_filter: str | None = None
    icon: str = "play"
    hidden: bool = False
    input_fields: list[FieldHint] = Field(default_factory=list)
    submit_label: str = "执行"


class ActionFollowUpOption(BaseModel):
    """Selectable option in a declarative multi-select action follow-up."""

    value: str
    label: str
    description: str = ""
    disabled: bool = False
    badge: str | None = None


class ActionFollowUp(BaseModel):
    """Declarative follow-up UI step rendered natively in a console Sheet."""

    kind: Literal["multi_select", "form", "copy_text"]
    title: str
    description: str = ""
    submit_action_id: str | None = None
    submit_label: str = "确认"
    submit_field: str = "selected"
    select_all_label: str = "全选可选项"
    empty_title: str = "没有可选项"
    empty_description: str = ""
    options: list[ActionFollowUpOption] = Field(default_factory=list)
    fields: list[FieldHint] = Field(default_factory=list)
    copy_text: str = ""


class DetailSection(BaseModel):
    """Dynamic panel rendered inside the Account Detail Sheet or Builtin Page."""

    id: str
    title: str
    kind: Literal["kv_grid", "progress_bars", "badge_list", "table", "alert"]
    data: Any = None


class BuiltinColumnSpec(BaseModel):
    """Column specification for a plugin's sidebar builtin account table."""

    key: str
    label: str
    format: Literal["text", "mono", "badge", "number", "datetime", "boolean"] = "text"
    align: Literal["left", "right"] = "left"
    empty_text: str = "—"


class BuiltinStatSpec(BaseModel):
    """Single KPI card rendered on a plugin's builtin page."""

    id: str
    label: str
    value: str
    description: str = ""
    badge: str | None = None


class BuiltinPageSpec(BaseModel):
    """Declarative sidebar workspace page rendered natively by the Kanadroute shell."""

    id: str = "accounts"
    label: str
    title: str = ""
    description: str = ""
    icon: str = "layers"
    kind: Literal["accounts", "dashboard"] = "accounts"
    show_in_sidebar: bool = True
    sidebar_order: int = 100
    show_health_card: bool = True
    show_region_filter: bool = False
    show_jobs_card: bool = True
    columns: list[BuiltinColumnSpec] = Field(default_factory=list)
    inline_actions: list[str] = Field(default_factory=list)
    toolbar_actions: list[str] = Field(default_factory=list)
    banner: str = ""


class BuiltinPagePayload(BaseModel):
    """Dynamic runtime data returned by `ProviderPlugin.get_builtin_page_data()`."""

    stats: list[BuiltinStatSpec] = Field(default_factory=list)
    alerts: list[dict[str, str]] = Field(default_factory=list)
    sections: list[DetailSection] = Field(default_factory=list)
    row_extras: dict[str, dict[str, Any]] = Field(default_factory=dict)


class PluginUISchema(BaseModel):
    """Complete UI extension bundle returned by `ProviderPlugin.get_ui_schema()`."""

    auth_flows: list[AuthFlowSpec] = Field(default_factory=list)
    account_actions: list[AccountActionSpec] = Field(default_factory=list)
    settings_sections: list[SettingsSectionSpec] = Field(default_factory=list)
    import_formats: list[AuthFlowSpec] = Field(default_factory=list)
    supports_export: bool = False
    account_table_hint: list[str] = Field(default_factory=list)
    builtin_pages: list[BuiltinPageSpec] = Field(default_factory=list)
