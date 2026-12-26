# kanadroute-sdk

[Kanadroute](https://github.com/KanadrouteProject/Kanadroute) 微内核 2OAPI 网关的官方插件契约 SDK。

## 核心模块

| 模块 | 职责 |
| --- | --- |
| `kanadroute_sdk.manifest` | `plugin.toml` 清单解析与校验（含 `replaces_ids` 旧插件 ID 迁移声明、`sdk_version` / `min_kernel_version` 兼容性声明） |
| `kanadroute_sdk.protocol` | `ProviderPlugin` 抽象契约（`fetch_models`、`prepare_request`、`stream_chat`、`get_concurrency_policy`、`validate_account_bundle`、`rank_accounts` 等） |
| `kanadroute_sdk.types` | 请求/流式事件/额度/刷新策略/多桶并发策略（`ConcurrencyBucket`、`ConcurrencyPolicy`）与动作结果（`ActionResult`）数据结构 |
| `kanadroute_sdk.ui_schema` | 零前端编译的声明式控制台 UI Schema（`PluginUISchema`、`AuthFlowSpec`、`AccountActionSpec`、`ActionFollowUp`、`BuiltinPageSpec`） |
| `kanadroute_sdk.context` | 注入插件的隔离上下文协议 `KernelContext` 与 `WalJournalClient`（不暴露任何数据库入口） |
| `kanadroute_sdk.errors` | 细粒度错误分类 `UpstreamErrorKind` 与通用调度指令（`retry_action`、`backoff_seconds`、`skip_cooldown`） |
| `kanadroute_sdk.testing` | 脱离内核的契约测试工具箱（`DummyKernelContext`、`InMemoryWalJournal`、`verify_plugin_contract`） |

## 在 Kanadroute 主仓库中的挂载方式

本仓库以 Git Submodule 形式挂载在主仓库 `packages/kanadroute-sdk/`：

```powershell
git clone --recurse-submodules https://github.com/KanadrouteProject/Kanadroute.git
```

> 修改 SDK 契约时，请在本仓库提交并推送至 `main`，再在主仓库更新 submodule 指针；主仓库 `docker-publish.yml` 不会对 SDK 自动执行 `--remote` 更新，以确保 `uv.lock` 可复现。

## 独立运行测试与构建

```powershell
uv sync --all-groups
uv run pytest -v
uv build
```

## 开源协议

与 Kanadroute 主仓库一致，使用 **GNU Affero General Public License v3.0 (AGPL-3.0)**，详见 [LICENSE](LICENSE)。
