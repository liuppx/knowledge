# Knowledge API 接入文档

接口路径、请求体、响应体和 schema 以 `docs/openapi/knowledge.openapi.yaml` 为权威定义。本文档只说明推荐接入顺序、认证流程和稳定性建议。

新增接口按社区 `API.md` 使用 `/api/v1/<category>/...` 路径。版本化接口使用统一的 `{code, message, request_id}` 错误结构。旧路径为兼容调用方继续保留，相关路由在 OpenAPI 中标记为 deprecated，迁移期内旧路径可能继续返回原有错误结构。

`knowledge` 负责消费 `warehouse` 中的资产，为外部服务提供已发布知识视图、证据兜底、服务授权与检索审计能力。

## 资产边界

- `warehouse` 是唯一资产中心
- `knowledge` 只读消费 `warehouse` 资产
- 用户上传文件时，只写入 `knowledge` 自己的 app 目录
- `knowledge` 不回写 chunk、embedding 或知识处理结果到 `warehouse`

## 推荐调用顺序

1. 调用 `POST /api/v1/public/auth/identity/login/sessions` 创建钱包身份登录会话
2. 在钱包中确认授权后调用 `POST /api/v1/public/auth/identity/login/sessions:verify`
3. 创建 `ServicePrincipal`，拿到服务侧 `api_key`
4. 为目标 KB 创建 `ServiceGrant`
5. 服务侧携带 `X-Service-Api-Key` 调用 `POST /service/search*`
6. 如需调试，管理侧再调用 `search-lab / retrieval-logs / source-governance`

## 核心接口

### 1. 钱包登录

- `POST /api/v1/public/auth/identity/login/sessions`
- `POST /api/v1/public/auth/identity/login/sessions:verify`
- `POST /api/v1/public/auth/tokens:refresh`

说明：

- 浏览器 SDK 的 `baseUrl` 使用 `/api/v1/public/auth`
- SDK 调用时将 `sessionPath` 设为 `identity/login/sessions`，将 `verifyPath` 设为 `identity/login/sessions:verify`
- Passkey 使用 `POST /api/v1/public/passports/sessions` 创建会话，使用 `GET /api/v1/public/passports/sessions/{sessionid}` 只读查询状态，并在批准后调用 `POST /api/v1/public/passports/sessions/{sessionid}:complete` 获取令牌
- 旧钱包身份登录和 Passkey 路径在兼容期内保留，并在 OpenAPI 中标记为 deprecated
- 当前控制台前端会优先选择夜莺钱包 provider；当浏览器里同时存在夜莺钱包与 MetaMask 时，默认先尝试夜莺钱包
- 浏览器钱包接入兼容显式注入位和 EIP-6963 provider 广播

版本化公开 API 的失败响应包含稳定的 `code`、供人阅读的 `message` 和排障用 `request_id`。客户端应依据 `code` 分支处理。API 会记录请求 ID、钱包地址或匿名客户端 IP、方法、路径和状态码，不记录请求体或令牌。当前 API 进程按钱包地址或客户端 IP 执行固定窗口限流，普通公开接口默认每分钟 120 次，登录接口默认每分钟 20 次。限流计数保存在单个 API 进程内，多 API 副本部署时还需在网关限流或配置共享计数存储。

### 2. 服务身份与授权

- `POST /service-principals`
- `POST /service-principals/verify`
- `GET /service-principals`
- `POST /kbs/{kb_id}/grants`
- `GET /kbs/{kb_id}/grants`
- `PATCH /kbs/{kb_id}/grants/{grant_id}`

### 3. 服务检索主入口

- `POST /service/search`
- `POST /service/search/formal`
- `POST /service/search/evidence`

这些接口的共同特征：

- 读取对象是“已发布正式知识项 + 证据兜底”，而不是旧 retrieval/context 块
- 结果明确带 `content_health_status` / `source_health_summary`
- 读取哪一个 release 由 `ServiceGrant.release_selection_mode` 决定

说明：

- `POST /service/search*` 当前稳定返回面以 `release / grant / hits` 为主，不额外返回 `trace/debug` 顶层对象
- 如果请求未显式传 `result_view`，会回退到 `ServiceGrant.default_result_mode`
- `memory_namespace` 是由上游应用生成的 opaque key，用于隔离不同机器人/工作流的短期记忆
- `knowledge` 不维护 bot 对象，只消费该 namespace 做短期记忆隔离

### 3. Service Search APIs

- `POST /service/search`
- `POST /service/search/formal`
- `POST /service/search/evidence`
- `GET /service/grants`
- `GET /service/kbs`
- `GET /service/releases/current`

说明：

- `POST /service/search`：默认 `formal_first`，先读已发布正式知识项，不足时补证据项
- `POST /service/search/formal`：只返回已发布正式知识项
- `POST /service/search/evidence`：只返回证据项，适合调试或未形成正式知识项的场景
- 所有服务搜索都要求服务先通过 `ServicePrincipal` 证明身份，再由 `ServiceGrant` 决定可读 KB 与 release 选择策略
- 所有服务搜索结果都显式带 `content_health_status` / `source_health_summary`
- `formal_first` 会排除已经支撑 formal 命中的证据，避免 formal / evidence 重复返回同一条证据

### 3.1 绑定源驱动的任务接口

- `POST /kbs/{kb_id}/tasks/import-from-bindings`
- `POST /kbs/{kb_id}/tasks/reindex-from-bindings`
- `POST /kbs/{kb_id}/tasks/delete-from-bindings`
- `PATCH /kbs/{kb_id}/bindings/{binding_id}`
- `GET /kbs/{kb_id}/workbench`

说明：

- 默认使用当前知识库下全部 `enabled=true` 的绑定源
- 也可通过 `binding_ids` 精确指定要处理的绑定
- 返回的 `stats_json.created_from = "bindings"`，可用于区分这类任务来源
- `PATCH /kbs/{kb_id}/bindings/{binding_id}` 可启用/停用某个绑定源
- `GET /kbs/{kb_id}/workbench` 返回绑定源同步状态、最近任务与知识库工作台摘要

### 4. Search Lab / Governance APIs

- `POST /kbs/{kb_id}/search-lab/compare`
- `GET /kbs/{kb_id}/retrieval-logs`
- `GET /kbs/{kb_id}/retrieval-logs/{log_id}`
- `GET /kbs/{kb_id}/source-governance`

说明：

- `search-lab/compare` 用于对比 `formal_only / evidence_only / formal_first`
- `retrieval-logs` 用于审计服务消费行为
- `source-governance` 用于查看 `source_missing / stale` 对结果的影响范围

### 5. 记忆接口

Knowledge 在自身 PostgreSQL 中保存记忆。项目记忆由知识库所有者授权的服务主体访问，无需连接独立的 MemoraX 服务。创建 Service Principal 并为目标知识库授予 Grant 后，使用其 API Key 调用以下接口：

- `POST /api/v1/internal/kbs/{kbid}/memories:search` 用于混合召回项目记忆。Embedding Provider 不可用时会回退到词项召回。
- `POST /api/v1/internal/kbs/{kbid}/memories:writeback` 用于沉淀一轮对话中的已验证经验。`session_id` 与 `event_id` 组成幂等标识，复用同一事件 ID 且内容不同时会返回 `400`。
- `DELETE /api/v1/internal/kbs/{kbid}/memories/{memoryid}` 按服务主体授权删除项目记忆。
- `GET /api/v1/public/kbs/{kbid}/memories` 供知识库所有者查看项目记忆，可用 `limit` 和 `offset` 分页。
- `DELETE /api/v1/public/kbs/{kbid}/memories/{memoryid}` 供知识库所有者删除项目记忆。

`internal` 路径通过 `X-Service-Api-Key` 验证服务主体，并由 Service Grant 限定知识库权限。旧 `/service/kbs/{kb_id}/memory/...` 与 `/kbs/{kb_id}/project-memories...` 路径继续兼容现有调用方，并标记为 deprecated。

写入前会过滤常见凭证和个人邮箱。调用方仍应避免发送不必要的敏感内容。`memory_type` 支持 `core`、`episodic`、`semantic`、`procedural`、`unclassified`。`applicability` 可包含 `repository`、`language`、`framework`、`task_type`、`tools`、`workflow`，用于召回时匹配适用范围。

项目记忆请求示例：

```json
{
  "session_id": "agent-session-1",
  "event_id": "turn-42",
  "user_text": "如何处理导入 worker 的租约？",
  "assistant_text": "续租心跳和 owner token 校验必须一起执行，租约过期后不能继续处理任务。",
  "memory_type": "procedural",
  "applicability": {"repository": "knowledge", "language": "python"}
}
```

钱包级长期和短期记忆使用版本化公开接口，列表支持 `limit` 和 `offset`。

- `GET /api/v1/public/memories/durable` 查询长期记忆
- `POST /api/v1/public/memories/durable` 创建长期记忆
- `PATCH /api/v1/public/memories/durable/{memoryid}` 更新长期记忆
- `DELETE /api/v1/public/memories/durable/{memoryid}` 删除长期记忆
- `GET /api/v1/public/memories/working` 查询短期记忆
- `POST /api/v1/public/memories/working` 创建短期记忆
- `DELETE /api/v1/public/memories/working/{memoryid}`
- `GET /api/v1/public/memories/ingestions`
- `POST /api/v1/public/memories:ingest`

`POST /api/v1/public/memories:ingest` 与 `GET /api/v1/public/memories/ingestions` 用于既有对话沉淀流程。旧 `/memory/...` 路径在兼容期内保留。

#### 兼容对话沉淀接口

- `POST /api/v1/public/memories:ingest`
- `GET /api/v1/public/memories/ingestions`

说明：

- `POST /api/v1/public/memories:ingest` 支持由调用方自行透传 `trace_id`
- `GET /api/v1/public/memories/ingestions` 可按 `trace_id` 过滤，用于排查调用方自己的 retrieval → memory ingest 链路

示例：

```json
{
  "session_id": "chat-session-1",
  "kb_id": 1,
  "query": "用户希望以后回答更简洁",
  "answer": "好的，后续我会保持简洁回答。",
  "source": "bot",
  "trace_id": "trace-demo",
  "source_refs": ["/apps/knowledge.yeying.pub/uploads/profile.txt"]
}
```

当前默认行为：

- 自动写入一条 `recent_turn` 短期记忆
- 如果有知识源引用，会写入一条 `summary` 短期记忆
- 命中偏好语义时，会写入长期记忆
- 对完全相同的记忆内容做去重

## Warehouse 相关说明

- 当前控制台主流程使用手工导入的读凭证 / 写凭证访问 `warehouse`
- 默认 app 标识为 `knowledge.yeying.pub`，主路径为 `/apps/knowledge.yeying.pub/`
- 上传、浏览、绑定、导入都只允许发生在该 app 目录内
- 保存写凭证时，后端会尝试在凭证作用域内完成当前 app 目录或目标根路径的最小 bootstrap
- 旧 `/warehouse/auth/*` JWT / UCAN 绑定接口已经从当前仓库删除
- 控制面接口参考 `docs/integrations/控制面API文档.md`
- 读写凭证使用方式参考 `docs/integrations/Warehouse凭证使用说明.md`

## 稳定性建议

- 外部服务只依赖公开 API，不直接依赖控制台行为
- 生产接入优先使用 `POST /service/search`
- 需要正式知识项和证据结果拆分时，再按需调用 `POST /service/search/formal` / `POST /service/search/evidence`
- 对 `retrieval_logs`、`source_governance` 和 release 选择策略做留存，便于问题排查
- 遇到索引异常时，优先检查 `/api/v1/admin/ops/*` 与最近失败任务
- `GET /api/v1/admin/ops/tasks/failures` 可按 `trace_id` 过滤最近失败任务，用于最小 trace 关联排障
- worker 运行协调已从本地文件锁迁移为数据库租约；若是多实例部署，请确保各实例共享同一数据库

## 调试入口

- 交互式 OpenAPI：`/docs`
- 管理台首页：`/`
- 运维状态：`/ops/overview`、`/ops/stores/health`、`/ops/workers`
- `ops` 接口现在要求携带 `Authorization: Bearer <knowledge_jwt>`，不再对匿名请求开放
