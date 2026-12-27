# Warehouse 集成收敛方案

当前已实现资产端口、Tool adapter 和按知识库授权的目录接入。

跨应用用户授权的通用 API 见[Warehouse 应用授权 API 契约](Warehouse应用授权API契约.md)以及 Warehouse 的[社区应用授权 API 契约](https://github.com/yeying-community/warehouse/blob/main/docs/integrations/%E5%BA%94%E7%94%A8%E6%8E%88%E6%9D%83API%E5%A5%91%E7%BA%A6.md)。Knowledge 是首个消费方，Chat、Agent 和后续社区产品在 Node 应用中心分别登记应用和回调后可复用该流程。现有 Tool credential 接线提供运行时访问能力，不能替代用户确认、一次性 code 交换和可撤销授权记录。

## 决策

Knowledge 通过稳定的资产端口访问文件；Warehouse adapter 封装上游协议和授权凭证。Knowledge 拥有 Source、SourceAsset、Evidence、AgentRun、Artifact 元数据及 provenance；Warehouse 拥有对象内容、对象版本、资产权限、配额、checksum 和存储审计。

Knowledge 的用户 JWT / Service Principal 决定调用方可使用哪些 Knowledge 业务资源。Warehouse 最终裁决对象权限。Chat 不接触 Warehouse 凭证，Worker 只应获得执行当前 Run 所需的最小、短期资产授权。

## 目标端口

```text
SourceConnectorPort
  list_assets(root) -> SourceAssetRef[]
  read_asset(asset_ref) -> bytes/stream

AssetStorePort
  read(access_context, asset_ref) -> bytes/stream
  write(access_context, target, content, options) -> AssetReference
  stat(access_context, asset_ref) -> AssetReference
```

来源发现与资产持久化是两个端口。Warehouse 可以同时适配二者；local file、GitHub 等 connector 不需要实现 Warehouse 的对象写入。业务服务不导入 S3/WebDAV 客户端，也不处理供应商原始错误体。

`AssetReference` 的核心字段为 `provider`、`object_id`、`version_id`、`etag`、`sha256`、`size`、`content_type` 和 `modified_at`。路径仅用于定位；Run 输入必须尽可能冻结到不可变版本。未支持版本读取时，ETag/checksum 只能作为过渡校验，不能宣称具有不可变快照语义。

资产端口返回稳定错误码：`not_found`、`permission_denied`、`conflict`、`version_conflict`、`quota_or_rate_limited`、`too_large`、`integrity_error`、`unavailable`、`invalid_request` 和 `upstream_error`。重试策略由 Knowledge 按错误码决定。

## 当前实现

Knowledge 的 Warehouse 文件读写统一使用 `WarehouseToolAssetStore`。个人、应用、服务空间均需选择具体目录。所有者登录后为知识库申请权限，Warehouse 通过 Node 应用中心验证应用和回调。每次授权独立保存，多个知识库之间不共享目录授权。

- 预览、绑定、导入、扫描和证据构建需要 `asset:read`。
- 上传、会话迁移、带存储的 Agent Run 和分析需要同时允许 `asset:read` 与 `asset:write`。单文件最大 5 MiB。
- 每个绑定或来源保存明确的本地授权 ID。导入任务在入队前记录路径及授权，Worker 与重试会再次检查权限。分析输入、产物、清单和下载使用原授权。
- 授权失效、路径越界、对象过大或 Warehouse 拒绝访问时停止对应操作。移除索引无需访问远端。
- 未接入存储的研究运行可以仅保存在 Knowledge，清单同步状态为 `skipped`。

## 旧部署升级

升级前备份 PostgreSQL 和 `knowledge.toml`，停止旧 Worker，统一更新 API、Worker 与 Web。升级脚本移除直连存储设置，保留 `warehouse_base_url`、应用身份和现有加密密钥。请勿轮换 `token_encryption_secret`。

迁移 `20261227_retire_storage` 删除运行库内旧凭证表及绑定的 `credential_id`。存在旧记录时，迁移将表和旧绑定关系隔离到 `knowledge_retired_20261227`，运行时代码不会查询该架构。已有文档、索引、绑定路径和新目录授权保留。需要回滚时恢复升级前的数据库备份，禁止混跑旧版 Worker。

请从 [目录授权使用说明](Warehouse凭证使用说明.md) 重新绑定缺少授权的路径，在新授权下新建导入任务。旧授权密钥不会在 Warehouse 自动撤销。核实其他使用者、回滚窗口和保留要求后，由管理员在 Warehouse 撤销旧密钥并处理隔离数据。

## 验收

在独立 PostgreSQL 测试库执行 `scripts/test.sh --suite integration` 和 `uv run python scripts/product_acceptance.py --max-accept 0`。后者在本地模拟 Warehouse 和模型。真实环境联验按 [验收清单](../validation/Warehouse目录授权验收.md) 进行。
