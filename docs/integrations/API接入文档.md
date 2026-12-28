# Knowledge API 接入文档

接口路径、请求体、响应体和 schema 以 `docs/openapi/knowledge.openapi.yaml` 为权威定义。本文档只说明推荐接入顺序、认证流程和稳定性建议。

当前对外 API 使用 `/api/v2/<category>/...` 路径。此次是首次生产发布前的合同收敛，旧路径已移除，所有版本化错误响应统一使用 `{code, message, request_id}`。

`knowledge` 负责消费 `warehouse` 中的资产，为外部服务提供已发布知识视图、证据兜底、服务授权与检索审计能力。

## 资产边界

- `warehouse` 是唯一资产中心
- `knowledge` 只读消费 `warehouse` 资产
- 用户上传文件时，只写入 `knowledge` 自己的 app 目录
- `knowledge` 不回写 chunk、embedding 或知识处理结果到 `warehouse`

## 推荐调用顺序

1. 调用 `POST /api/v2/public/auth/identity/login/sessions` 创建钱包身份登录会话
2. 在钱包中确认授权后调用 `POST /api/v2/public/auth/identity/login/sessions:verify`
3. 创建 `ServicePrincipal`，拿到服务侧 `api_key`
4. 为目标 KB 创建 `ServiceGrant`
5. 服务侧携带 `X-Service-Api-Key` 调用 `POST /api/v2/internal/search*`
6. 如需调试，管理侧再调用 `search-lab / retrieval-logs / governance/sources`

## 核心接口

### 1. 钱包登录

- `POST /api/v2/public/auth/identity/login/sessions`
- `POST /api/v2/public/auth/identity/login/sessions:verify`
- `POST /api/v2/public/auth/tokens:refresh`

说明：

- 浏览器 SDK 的 `baseUrl` 使用 `/api/v2/public/auth`
- SDK 调用时将 `sessionPath` 设为 `identity/login/sessions`，将 `verifyPath` 设为 `identity/login/sessions:verify`
- Passkey 使用 `POST /api/v2/public/passports/sessions` 创建会话，使用 `GET /api/v2/public/passports/sessions/{sessionid}` 只读查询状态，并在批准后调用 `POST /api/v2/public/passports/sessions/{sessionid}:complete` 获取令牌
- 钱包 challenge/verify 供需要单独证明钱包控制权的场景使用。Warehouse 目录访问使用独立的应用授权流程。
- 当前控制台前端会优先选择夜莺钱包 provider；当浏览器里同时存在夜莺钱包与 MetaMask 时，默认先尝试夜莺钱包
- 浏览器钱包接入兼容显式注入位和 EIP-6963 provider 广播

版本化公开 API 的失败响应包含稳定的 `code`、供人阅读的 `message` 和排障用 `request_id`。客户端应依据 `code` 分支处理。API 会记录请求 ID、钱包地址或匿名客户端 IP、方法、路径和状态码，不记录请求体或令牌。当前 API 进程按钱包地址或客户端 IP 执行固定窗口限流，普通公开接口默认每分钟 120 次，登录接口默认每分钟 20 次。限流计数保存在单个 API 进程内，多 API 副本部署时还需在网关限流或配置共享计数存储。

### 2. 服务身份与授权

- `POST /api/v2/public/service/principals`
- `POST /api/v2/public/service/principals:verify`
- `GET /api/v2/public/service/principals`
- `POST /api/v2/public/knowledge/{kbid}/grants`
- `GET /api/v2/public/knowledge/{kbid}/grants`
- `PATCH /api/v2/public/knowledge/{kbid}/grants/{grantid}`

### 3. 服务检索主入口

- `POST /api/v2/internal/search`
- `POST /api/v2/internal/search/formal`
- `POST /api/v2/internal/search/evidence`

这些接口的共同特征：

- 读取对象是“已发布正式知识项 + 证据兜底”，而不是旧 retrieval/context 块
- 结果明确带 `content_health_status` / `source_health_summary`
- 读取哪一个 release 由 `ServiceGrant.release_selection_mode` 决定

说明：

- `POST /api/v2/internal/search*` 当前稳定返回面以 `release / grant / hits` 为主，不额外返回 `trace/debug` 顶层对象
- 如果请求未显式传 `result_view`，会回退到 `ServiceGrant.default_result_mode`
- `memory_namespace` 是由上游应用生成的 opaque key，用于隔离不同机器人/工作流的短期记忆
- `knowledge` 不维护 bot 对象，只消费该 namespace 做短期记忆隔离

### 3. Service Search APIs

- `POST /api/v2/internal/search`
- `POST /api/v2/internal/search/formal`
- `POST /api/v2/internal/search/evidence`
- `GET /api/v2/internal/grants`
- `GET /api/v2/internal/knowledge`
- `GET /api/v2/internal/releases/current`

说明：

- `POST /api/v2/internal/search`：默认 `formal_first`，先读已发布正式知识项，不足时补证据项
- `POST /api/v2/internal/search/formal`：只返回已发布正式知识项
- `POST /api/v2/internal/search/evidence`：只返回证据项，适合调试或未形成正式知识项的场景
- 所有服务搜索都要求服务先通过 `ServicePrincipal` 证明身份，再由 `ServiceGrant` 决定可读 KB 与 release 选择策略
- 所有服务搜索结果都显式带 `content_health_status` / `source_health_summary`
- `formal_first` 会排除已经支撑 formal 命中的证据，避免 formal / evidence 重复返回同一条证据

### 3.1 绑定源驱动的任务接口

- `POST /api/v2/public/knowledge/{kbid}/tasks:importfrombindings`
- `POST /api/v2/public/knowledge/{kbid}/tasks:reindexfrombindings`
- `POST /api/v2/public/knowledge/{kbid}/tasks:deletefrombindings`
- `PATCH /api/v2/public/knowledge/{kbid}/bindings/{bindingid}`
- `GET /api/v2/public/knowledge/{kbid}/workbench`

说明：

- 默认使用当前知识库下全部 `enabled=true` 的绑定源
- 也可通过 `binding_ids` 精确指定要处理的绑定
- 返回的 `stats_json.created_from = "bindings"`，可用于区分这类任务来源
- `PATCH /api/v2/public/knowledge/{kbid}/bindings/{bindingid}` 可启用/停用某个绑定源
- `GET /api/v2/public/knowledge/{kbid}/workbench` 返回绑定源同步状态、最近任务与知识库工作台摘要

### 4. Search Lab / Governance APIs

- `POST /api/v2/public/knowledge/{kbid}/search:compare`
- `GET /api/v2/public/knowledge/{kbid}/retrieval/logs`
- `GET /api/v2/public/knowledge/{kbid}/retrieval/logs/{logid}`
- `GET /api/v2/public/knowledge/{kbid}/governance/sources`

说明：

- `search:compare` 一次返回 `formal_only`、`evidence_only` 和 `formal_first`，每组最多 `top_k` 条。默认列表使用 `formal_first.hits`，各组有重叠，应独立计数。
- `formal_first` 优先返回已发布知识，再补充未被这些知识引用的相关资料片段。未发布时可以直接检索片段。仅使用关键词检索时，无匹配的片段不会用于补足条数。启用向量检索后还可召回语义匹配的片段。
- `retrieval/logs` 用于审计服务消费行为
- `governance/sources` 用于查看 `source_missing / stale` 对结果的影响范围

### 5. 记忆接口

Knowledge 在自身 PostgreSQL 中保存记忆。项目记忆由知识库所有者授权的服务主体访问，无需连接独立的 MemoraX 服务。创建 Service Principal 并为目标知识库授予 Grant 后，使用其 API Key 调用以下接口：

- `POST /api/v2/internal/knowledge/{kbid}/memories:search` 用于混合召回项目记忆。Embedding Provider 不可用时会回退到词项召回。
- `POST /api/v2/internal/knowledge/{kbid}/memories:writeback` 用于沉淀一轮对话中的已验证经验。`session_id` 与 `event_id` 组成幂等标识，复用同一事件 ID 且内容不同时会返回 `400`。
- `DELETE /api/v2/internal/knowledge/{kbid}/memories/{memoryid}` 按服务主体授权删除项目记忆。
- `GET /api/v2/public/knowledge/{kbid}/memories` 供知识库所有者查看项目记忆，可用 `limit` 和 `offset` 分页。
- `DELETE /api/v2/public/knowledge/{kbid}/memories/{memoryid}` 供知识库所有者删除项目记忆。

`internal` 路径通过 `X-Service-Api-Key` 验证服务主体，并由 Service Grant 限定知识库权限。旧 `/service/*`、`/kbs/*` 和单数 `/memories/*` API 路径已移除。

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

- `GET /api/v2/public/memories/durable` 查询长期记忆
- `POST /api/v2/public/memories/durable` 创建长期记忆
- `PATCH /api/v2/public/memories/durable/{memoryid}` 更新长期记忆
- `DELETE /api/v2/public/memories/durable/{memoryid}` 删除长期记忆
- `GET /api/v2/public/memories/working` 查询短期记忆
- `POST /api/v2/public/memories/working` 创建短期记忆
- `DELETE /api/v2/public/memories/working/{memoryid}`
- `GET /api/v2/public/memories/ingestions`
- `POST /api/v2/public/memories:ingest`

`POST /api/v2/public/memories:ingest` 与 `GET /api/v2/public/memories/ingestions` 用于既有对话沉淀流程。

#### 对话沉淀接口

- `POST /api/v2/public/memories:ingest`
- `GET /api/v2/public/memories/ingestions`

说明：

- `POST /api/v2/public/memories:ingest` 支持由调用方自行透传 `trace_id`
- `GET /api/v2/public/memories/ingestions` 可按 `trace_id` 过滤，用于排查调用方自己的 retrieval → memory ingest 链路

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

- 通过 [Warehouse 应用授权 API](Warehouse应用授权API契约.md) 为当前用户和知识库申请目录读取权限。绑定与添加来源时传入 `warehouse_authorization_id`。
- 使用授权目录导入时无需创建 WebDAV 密钥。旧版代签初始化接口已移除，调用方应迁移到目录授权。
- 目录浏览和预览需要读取权限，直接上传与表格分析需要读写权限。使用步骤见 [Warehouse 目录授权、上传与分析](Warehouse凭证使用说明.md)。

## 稳定性建议

- 外部服务只依赖公开 API，不直接依赖控制台行为
- 生产接入优先使用 `POST /api/v2/internal/search`
- 需要正式知识项和证据结果拆分时，再按需调用 `POST /api/v2/internal/search/formal` / `POST /api/v2/internal/search/evidence`
- 对 `retrieval_logs`、`source_governance` 和 release 选择策略做留存，便于问题排查
- 遇到索引异常时，优先检查 `/api/v2/admin/ops/*` 与最近失败任务
- `GET /api/v2/admin/ops/tasks/failures` 可按 `trace_id` 过滤最近失败任务，用于最小 trace 关联排障
- worker 运行协调已从本地文件锁迁移为数据库租约；若是多实例部署，请确保各实例共享同一数据库

## 调试入口

- 交互式 OpenAPI：`/docs`
- 运维状态：`/api/v2/admin/ops/overview`、`/api/v2/admin/ops/stores/health`、`/api/v2/admin/ops/workers`
- `ops` 接口现在要求携带 `Authorization: Bearer <knowledge_jwt>`，不再对匿名请求开放
