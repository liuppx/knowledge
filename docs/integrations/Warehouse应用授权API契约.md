# Warehouse 应用授权 API 契约

状态：跨服务设计稿，尚未实现

日期：2026-12-24

本契约定义 Knowledge 如何从知识库工作流发起 Warehouse 资产授权。路径遵循夜莺社区《后端接口规范》的版本、分类、资源命名和动作命名要求。Knowledge 的成功响应沿用其现有 JSON 字段风格，Warehouse 新接口沿用 Warehouse 现有 camelCase 成功字段。两侧的新错误响应统一使用 `code`、`message` 和 `request_id`。

本文是实现依据，不代表接口已经上线。Knowledge OpenAPI 和 Warehouse OpenAPI 应在各自实现时更新，不能提前把设计稿接口导出为已实现接口。

## 1. 目标流程

```text
Knowledge 用户选择知识库并开始添加 Warehouse 来源
        ↓
Knowledge 创建授权请求，返回 Warehouse 授权页面地址
        ↓
用户在 Warehouse 登录并选择目录、权限和有效期
        ↓
Warehouse 批准请求，浏览器返回 Knowledge 控制台
        ↓
Knowledge 控制台把一次性 code 提交给 Knowledge API
        ↓
Knowledge 后端以 PKCE 和应用身份向 Warehouse 交换授权
        ↓
Knowledge 保存受限凭证，并把授权关联到知识库来源
```

Knowledge 可以发起授权请求，Warehouse 仍负责验证用户资产权限并执行用户确认。Knowledge 不得根据自己的登录 JWT 自动批准 Warehouse 授权。

Warehouse 授权页面和 Knowledge 回调页面是浏览器页面路由，不是 API。页面跳转使用 `GET`，任何状态变化都由下文定义的 `POST` API 执行。

## 2. 授权边界

- Knowledge 用户以 Knowledge JWT 管理自己拥有的知识库授权。
- Warehouse 将 Knowledge 注册为 OAuth confidential client。Knowledge 后端使用独立的 client ID 和 client secret 调用授权创建、code 交换和撤销接口。
- confidential client 认证只允许通过 HTTPS 发送。Knowledge 的回调 URL 必须是已登记的 HTTPS 地址，localhost 开发地址除外。
- Warehouse 用户在 Warehouse 登录后确认授权。Knowledge 登录 JWT 不传给 Warehouse，也不能代替 Warehouse 用户身份。
- Warehouse 页面由用户选择实际目录。Knowledge 可以请求动作范围和有效期，不能代用户扩大 Warehouse 资产路径权限。
- 首期支持 `asset:read` 和 `asset:write`。Knowledge 读取来源时默认只申请 `asset:read`。删除权限不在首期开放。
- code 只能交换一次，并绑定 client、redirect URI 和 PKCE verifier。
- Tool secret 只在后端交换响应中出现一次。Knowledge 加密保存，任何 Knowledge API 都不返回 secret。
- Knowledge 与 Warehouse 都记录请求 ID，并在跨服务请求中转发 `X-Request-ID`。

## 3. Knowledge API

### 3.1 创建授权请求

`POST /api/v2/public/knowledge/{kbid}/warehouse/authorizations`

鉴权使用 Knowledge 用户 Bearer JWT。仅知识库所有者可创建请求。

请求头：

```http
Authorization: Bearer <Knowledge JWT>
Idempotency-Key: <客户端生成的唯一值>
```

请求体：

```json
{
  "scopes": ["asset:read"],
  "expires_in": 2592000
}
```

`scopes` 必须是 `asset:read`、`asset:write` 的非空子集。`expires_in` 以秒计，首期允许 86400、604800 或 2592000，默认 2592000。调用方不能在此请求中指定最终 Warehouse 路径。

成功响应 `201 Created`：

```json
{
  "id": "wauth_01J...",
  "status": "pending",
  "requested_scopes": ["asset:read"],
  "authorization_url": "https://warehouse.example/authorize?request_id=...",
  "expires_at": "2026-12-24T10:10:00Z"
}
```

`expires_at` 是待确认请求的过期时间。授权 URL 只能指向已登记的 Warehouse origin。

### 3.2 完成授权

`POST /api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}:complete`

鉴权使用 Knowledge 用户 Bearer JWT。`authorizationid` 必须属于当前用户和知识库。

请求头：

```http
Authorization: Bearer <Knowledge JWT>
Idempotency-Key: <与本次完成操作绑定的唯一值>
```

授权成功时请求体：

```json
{
  "state": "<Warehouse 回调携带的 state>",
  "authorization_code": "<一次性 code>"
}
```

用户拒绝时请求体：

```json
{
  "state": "<Warehouse 回调携带的 state>",
  "error": "access_denied"
}
```

`authorization_code` 和 `error` 必须且只能提供一个。浏览器回调页面收到参数后调用此 POST，不得由 GET 回调直接交换 code 或改变授权状态。

成功响应 `200 OK`：

```json
{
  "id": "wauth_01J...",
  "status": "active",
  "scopes": ["asset:read"],
  "path_prefixes": ["/personal/research/project-a"],
  "expires_at": "2027-01-23T10:00:00Z"
}
```

用户拒绝是完整的授权流程结果，返回 `200 OK` 和 `status: "denied"`，不创建本地凭证。其他状态为 `pending`、`active`、`expired` 和 `revoked`。

### 3.3 查询授权

`GET /api/v2/public/knowledge/{kbid}/warehouse/authorizations`

鉴权使用 Knowledge 用户 Bearer JWT。支持 `page_size` 和 `page_token`。成功响应：

```json
{
  "items": [
    {
      "id": "wauth_01J...",
      "status": "active",
      "scopes": ["asset:read"],
      "path_prefixes": ["/personal/research/project-a"],
      "expires_at": "2027-01-23T10:00:00Z"
    }
  ],
  "next_page_token": null
}
```

`GET /api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}`

返回单个授权的同一对象结构。响应不含 Tool secret、Warehouse 用户 JWT 或 PKCE 数据。

### 3.4 撤销授权

`POST /api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}:revoke`

鉴权使用 Knowledge 用户 Bearer JWT。Knowledge 以自身 Warehouse client 身份撤销该 client 创建的授权。撤销应幂等。成功响应：

```json
{
  "id": "wauth_01J...",
  "status": "revoked"
}
```

### 3.5 来源与授权关联

现有 `POST /api/v2/public/knowledge/{kbid}/sources` 与 `POST /api/v2/public/knowledge/{kbid}/bindings` 请求增加可选字段 `warehouse_authorization_id`。Warehouse 类型的来源在新授权流程中必须填写该字段。来源路径必须位于授权返回的某个 `path_prefixes` 内，路径检查由 Knowledge 预检，并由 Warehouse 在每次资产操作时再次执行。

该字段为新增可选字段，现有客户端保持可解析。旧 AK/SK 绑定仅在迁移期继续工作，退出时间和拒绝旧凭证的版本安排需另行发布。

## 4. Warehouse API

Warehouse 新接口均属于 `public`。路径使用小写资源段和冒号动作，不使用下划线或连字符。

### 4.1 创建授权请求

`POST /api/v1/public/integrations/authorizations`

鉴权使用 Warehouse 登记的 Knowledge OAuth confidential client。Knowledge 后端以 HTTP Basic 提交 client ID 和 client secret。请求需要 `Idempotency-Key`。

请求体：

```json
{
  "redirectUri": "https://knowledge.example/warehouse/authorize/callback",
  "state": "<Knowledge 生成的随机 state>",
  "codeChallenge": "<base64url(SHA-256(code_verifier))>",
  "codeChallengeMethod": "S256",
  "scopes": ["asset:read"],
  "expiresIn": 2592000
}
```

Warehouse 必须从 client 注册记录中校验 `redirectUri`，不得接受任意回调地址。授权请求本身不设置路径，Warehouse 授权页面要求用户选择一个或多个当前用户可访问的目录。
Knowledge 生成至少 128 位随机 `state`，并按 PKCE S256 生成 verifier/challenge。待授权请求有效期为 10 分钟。Warehouse 每个 client 必须设置固定的有效 redirect URI allowlist。

成功响应 `201 Created`：

```json
{
  "id": "war_01J...",
  "authorizationUrl": "https://warehouse.example/authorize?request_id=...",
  "expiresAt": "2026-12-24T10:10:00Z"
}
```

### 4.2 查询授权请求和授权记录

`GET /api/v1/public/integrations/authorizations`

鉴权使用 Warehouse 用户 JWT，仅返回当前用户授权给集成应用的记录。可选 `clientId`、`status`、`pageSize` 和 `pageToken` 查询参数。

`GET /api/v1/public/integrations/authorizations/{authorizationid}`

鉴权使用 Warehouse 用户 JWT。只能读取当前登录用户自己的授权记录。

成功响应对象：

```json
{
  "id": "war_01J...",
  "clientId": "knowledge",
  "clientName": "Knowledge",
  "status": "active",
  "scopes": ["asset:read"],
  "pathPrefixes": ["/personal/research/project-a"],
  "expiresAt": "2027-01-23T10:00:00Z",
  "createdAt": "2026-12-24T10:00:00Z"
}
```

不得在查询响应中返回 Tool secret。

### 4.3 用户批准

`POST /api/v1/public/integrations/authorizations/{authorizationid}:approve`

鉴权使用 Warehouse 用户 JWT。用户必须明确点击授权确认。`scopes` 只能等于或小于请求的 scopes，`pathPrefixes` 必须是用户选择且有权访问的路径，`expiresAt` 不得晚于请求有效期。

请求体：

```json
{
  "scopes": ["asset:read"],
  "pathPrefixes": ["/personal/research/project-a"],
  "expiresAt": "2027-01-23T10:00:00Z"
}
```

成功响应：

```json
{
  "id": "war_01J...",
  "status": "approved",
  "redirectUrl": "https://knowledge.example/warehouse/authorize/callback?code=...&state=..."
}
```

Warehouse 仅能构造指向已登记 `redirectUri` 的 `redirectUrl`。授权 code 由安全随机数生成，有效期为 60 秒，只能使用一次，并绑定 client、redirect URI、PKCE challenge 和用户最终批准的范围。

### 4.4 用户拒绝

`POST /api/v1/public/integrations/authorizations/{authorizationid}:deny`

鉴权使用 Warehouse 用户 JWT。成功响应为 `200 OK`，状态为 `denied`，并返回指向已登记 Knowledge redirect URI 的 `redirectUrl`。拒绝不签发 code 或凭证。

### 4.5 交换授权码

`POST /api/v1/public/integrations/codes:exchange`

鉴权使用同一 Warehouse OAuth confidential client 的 HTTP Basic。必须提交 `Idempotency-Key`。相同 client 与 key 的重试在 10 分钟内返回同一次交换结果，不创建新凭证。Warehouse 应在此窗口内加密保存可重放的交换响应。不同 key 重用同一 code 返回 `409 CONFLICT`。窗口到期后丢失响应的客户端必须重新发起用户授权。

请求体：

```json
{
  "code": "<一次性 code>",
  "redirectUri": "https://knowledge.example/warehouse/authorize/callback",
  "codeVerifier": "<Knowledge 后端保存的原始 verifier>"
}
```

成功响应 `200 OK`：

```json
{
  "authorizationId": "war_01J...",
  "credentialId": "wt_01J...",
  "secret": "wts_...",
  "scopes": ["asset:read"],
  "pathPrefixes": ["/personal/research/project-a"],
  "expiresAt": "2027-01-23T10:00:00Z"
}
```

Knowledge 必须校验返回范围不超过请求，并将 secret 加密写入数据库。若数据库提交失败，Knowledge 应以应用身份调用撤销接口清理 Warehouse 凭证，并记录可恢复的失败状态。

### 4.6 撤销授权

`POST /api/v1/public/integrations/authorizations/{authorizationid}:revoke`

鉴权使用 Warehouse OAuth confidential client。Warehouse 只允许 client 撤销自己拥有的授权。操作幂等，不返回或重新签发 secret。

成功响应：

```json
{
  "id": "war_01J...",
  "status": "revoked"
}
```

用户也可在 Warehouse 管理页面撤销授权。Warehouse 撤销后，后续 Tool 调用必须立即失败。Knowledge 的列表接口可显示其最后已知状态；后台状态刷新失败不得继续把授权报告为已验证可用。

## 5. 错误、鉴权和审计

新接口错误响应统一为：

```json
{
  "code": "FORBIDDEN",
  "message": "The requested path is outside the user's accessible assets",
  "request_id": "req_..."
}
```

至少支持以下错误码：

| HTTP | code | 用途 |
| --- | --- | --- |
| 400 | `INVALID_ARGUMENT` | 参数格式、scope 或路径格式错误 |
| 401 | `UNAUTHORIZED` | 用户或 OAuth client 身份无效 |
| 403 | `FORBIDDEN` | 用户无资产权限，或请求超出用户授权范围 |
| 404 | `NOT_FOUND` | 知识库、授权或资源不存在 |
| 409 | `CONFLICT` | code 已交换、状态冲突或幂等键冲突 |
| 410 | `GONE` | 授权请求或 code 已过期 |
| 429 | `TOO_MANY_REQUESTS` | 限流 |
| 500 | `INTERNAL_ERROR` | 未预期服务错误 |
| 503 | `SERVICE_UNAVAILABLE` | Warehouse 暂时不可用 |
| 504 | `TIMEOUT` | 上游请求超时 |

Warehouse 必须记录授权申请、批准、拒绝、交换和撤销事件，记录 client、用户、scope、路径、结果与 `request_id`。不得记录 client secret、Tool secret、authorization code、PKCE verifier 或完整敏感请求体。Knowledge 记录关联的知识库、来源、Warehouse request ID 和授权状态。

Knowledge 回调页面不得加载第三方脚本或将完整 URL 发送到分析服务。页面应在读取 code/state 后立即清除地址栏参数，并设置 `Referrer-Policy: no-referrer`。回调页面只把 code/state 通过 Knowledge API POST 发送给后端。

所有 Knowledge 操作要求钱包用户鉴权和按知识库 owner 检查。Warehouse 用户动作要求 Warehouse 用户 JWT。OAuth client 接口只允许已登记 client，并限制 redirect URI、scope、速率和请求有效期。

## 6. Knowledge 配置和本地数据

Knowledge 需要通过 `knowledge.toml.template` 提供下列配置模板：

```toml
[warehouse]
oauth_client_id = "knowledge"
oauth_client_secret = ""
authorization_redirect_uri = "https://knowledge.example/warehouse/authorize/callback"
```

client secret 只保存在 Knowledge 服务端配置，不进入 Web bundle、API 响应或日志。当前 `warehouse_app_id` 用于资产路径命名，不能兼作 OAuth client ID。

Knowledge 的本地授权记录至少保存：用户钱包、知识库 ID、Warehouse authorization ID、Tool credential ID、加密 secret、已批准的 scopes、路径前缀、到期时间和本地状态。授权记录按知识库和用户隔离，不能继续使用当前按钱包唯一的一条 Tool credential 模型。

待授权请求需保存随机 `state`、PKCE verifier、请求 scopes、幂等键和过期时间。PKCE verifier 仅保存在后端，并在授权完成、拒绝或过期后清除。

## 7. 实施顺序和兼容策略

1. 在 Warehouse 登记 Knowledge OAuth client、唯一 redirect URI 和允许 scopes，并实现上述授权请求、用户确认、code 交换和撤销 API。
2. 在 Knowledge 增加知识库范围的授权记录和 API，更新 `knowledge.toml.template`、迁移和 OpenAPI。
3. 在 Knowledge 的来源创建动线上添加 Warehouse 授权入口，授权成功后使用批准路径创建来源，并关联授权 ID。
4. 让来源扫描、导入、Evidence、分析运行和 artifact 读写都解析对应授权，并统一经过 `AssetStorePort`。
5. 迁移当前长期 AK/SK 用户。迁移成功且新授权验证通过后，再公布旧凭证下线版本和时间。
6. Warehouse 能力覆盖所有所需文件大小后，移除 AK/SK fallback、旧初始化流程和绕过资产端口的 Gateway 调用。

这一设计新增的 Knowledge 路由在 `/api/v2` 下保持兼容；Warehouse 路由新增在 `/api/v1` 下，不更改现有接口语义。删除旧路径或改变现有请求必填约束必须按 API 规范另行升级版本或提供迁移期。

## 8. 当前阻塞与验收

当前 Warehouse 具备用户自助创建 Tool credential 的接口，但尚无本文定义的跨应用授权请求、Warehouse 用户批准页和一次性授权码交换 API。因此 Knowledge 不能仅靠自身改动完成此流程。

上线前必须验证：

- 未登录或无权用户不能批准目录授权。
- 批准的路径和 scopes 不能大于用户选择与原请求范围。
- code 对 client、redirect URI 和 PKCE verifier 绑定，短时有效且不可重复兑换。
- 重放相同 `Idempotency-Key` 不会创建重复授权，并能在限定时间内恢复同一交换结果。
- Warehouse 用户撤销后，Tool 调用立即失败。
- Knowledge 不会返回、记录或向浏览器发送 Tool secret。
- Warehouse 目录授权不能跨越用户、知识库或来源边界。
- 错误符合社区 API 规范，HTTP 状态、稳定 `code` 和 `request_id` 一致。
- 真实 Warehouse 端到端测试覆盖批准、拒绝、过期、撤销、超范围请求、数据库提交失败和网络重试。
