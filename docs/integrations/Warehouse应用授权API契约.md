# Knowledge 接入 Warehouse 应用授权

Knowledge 是 Warehouse 社区应用授权的首个接入方。通用协议由 Warehouse 维护，详见[社区应用授权 API 契约](https://github.com/yeying-community/warehouse/blob/main/docs/integrations/%E5%BA%94%E7%94%A8%E6%8E%88%E6%9D%83API%E5%A5%91%E7%BA%A6.md)。本文记录 Knowledge 侧的知识库关联、接口和配置。

## 1. 连接和导入目录

1. 进入自己拥有的知识库，打开「资产与导入 → 绑定 → Warehouse 目录授权」，点击「连接 Warehouse 目录」。网页默认只申请读取。
2. 在 Warehouse 登录，核对应用、回调域名和当前钱包。进入个人、应用或服务空间的具体目录，点击「允许当前目录」。一次可选 1 至 20 个互不包含的目录。目录由对象前缀识别，完全空的目录暂不展示。
3. 选择有效期后点击「确认授权」。如果点击「拒绝」，Knowledge 记录 `denied` 并返回绑定入口，不会创建凭证或导入数据。
4. 回到 Knowledge 后，在授权记录中选择要绑定的目录，也可以在路径框中填入该目录下的子目录或文件。点击「绑定并导入」或「仅绑定」。有多个目录时可逐个绑定。
5. 对绑定发起导入，在「任务」中查看进度，在「文档」中核对结果。「导入全部可用资料」会处理该知识库中所有启用的绑定。
6. 在 Knowledge 授权行点击「撤销」，或前往 Warehouse「密钥管理 → 应用授权」撤销。撤销停止后续访问，已经导入的内容需在 Knowledge 单独管理。

## 2. 授权边界

```mermaid
sequenceDiagram
    actor U as 用户
    participant K as Knowledge
    participant W as Warehouse
    participant N as Node 应用中心
    U->>K: 为指定知识库申请连接
    K->>W: appId、精确回调、state、PKCE challenge 和请求的操作范围
    W->>N: 核对已上架应用与回调
    W-->>K: 创建 pending 记录，返回授权页
    K-->>U: 跳转至 Warehouse
    U->>W: 登录后选择目录、操作和期限
    W->>N: 再次核对应用及回调
    W-->>U: 回到已登记地址，fragment 携带 code 或拒绝结果
    U->>K: 提交 state 和结果
    opt 已批准
        K->>W: 原 appId、回调、code 和 PKCE verifier
        W->>N: 核对发布状态
        W-->>K: 受限 Tool 凭证及授权范围
        K->>K: 加密保存并关联用户和知识库
    end
```

- Node 统一登记应用和精确回调。Warehouse 在申请时创建授权记录，用户确认后才授予所选目录的访问权。应用 ID 是公开标识。Knowledge 无需在 Warehouse 预置 client secret。
- 两个产品分别验证自己的登录用户。Knowledge 登录 JWT 不交给 Warehouse，Warehouse 登录 JWT 也不交给 Knowledge。钱包登录本身无须使用本次授权回调。
- Knowledge 后端生成随机 state 和 PKCE verifier。回调页读取 fragment 后清除地址栏中的参数，向本服务提交结果。后端核对 state、当前用户、授权 ID、请求范围和到期时间。Tool secret 加密保存，任何 Knowledge API 都不返回它。
- 一个授权只关联一个钱包用户和知识库。绑定、来源和读取操作只允许精确的目录或下级路径。`/apps/demo/docs` 不包含 `/apps/demo/docs2`。使用显式授权的访问不会因失效、越界或文件过大而改用 AK/SK。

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
  "authorization_url": "https://warehouse.example/authorize?requestid=...",
  "expires_at": "2026-12-24T10:10:00Z",
  "max_expires_at": "2027-01-23T10:00:00Z"
}
```

`expires_at` 是待确认请求的过期时间。授权 URL 只能指向已登记的 Warehouse origin。

### 3.2 完成授权

`POST /api/v2/public/warehouse/authorizations:complete`

鉴权使用 Knowledge 用户 Bearer JWT。Knowledge 按 `state` 查找待完成记录，并验证该记录属于当前钱包用户。回调页不需要知道内部授权记录 ID 或知识库 ID。

请求头：

```http
Authorization: Bearer <Knowledge JWT>
Idempotency-Key: <与本次完成操作绑定的唯一值>
```

浏览器使用本次授权请求的随机 `state` 作为稳定幂等键，确保回调重试得到同一结果。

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
  "knowledge_base_id": 42,
  "status": "active",
  "scopes": ["asset:read"],
  "path_prefixes": ["/personal/research/project-a"],
  "expires_at": "2027-01-23T10:00:00Z"
}
```

用户拒绝是完整的授权流程结果，返回 `200 OK` 和 `status: "denied"`，不创建本地凭证。其他状态包括 `pending`、`active`、`expired`、`revoked`、`revocation_pending` 和 `failed`。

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

鉴权使用 Knowledge 用户 Bearer JWT。Knowledge 先停用本地读取，再用这条授权自身的 Tool 凭证请求远端撤销。响应不确定时保留密文并标记 `revocation_pending`，可以重试。收到确认后清除密文。成功响应：

```json
{
  "id": "wauth_01J...",
  "status": "revoked"
}
```

### 3.5 来源与授权关联

`POST /api/v2/public/knowledge/{kbid}/sources` 与 `POST /api/v2/public/knowledge/{kbid}/bindings` 请求增加可选字段 `warehouse_authorization_id`。Warehouse 类型的来源在新授权流程中必须填写该字段。来源路径必须位于授权返回的某个 `path_prefixes` 内，路径检查由 Knowledge 预检，并由 Warehouse 在每次资产操作时再次执行。

该字段为新增可选字段，现有客户端保持可解析。旧 AK/SK 绑定仅在迁移期继续工作，退出时间和拒绝旧凭证的版本安排需另行发布。

### 3.6 浏览、预览和上传

以下接口共用前缀 `/api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}`。`authorizationid` 是 Knowledge 返回的本地授权 `id`，与 Warehouse 远端授权 ID 不同。

| 操作 | 传参 | 权限 |
| --- | --- | --- |
| `GET /entries` | 查询参数 `path` 为完整目录路径 | `asset:read` |
| `GET /preview` | 查询参数 `path` 为文件路径，返回最多 4000 字符 | `asset:read` |
| `POST /files` | multipart 表单包含 `target_dir` 和单个 `file`，成功返回 201 | `asset:read` 和 `asset:write` |

每次请求校验钱包、知识库、授权状态、有效期和路径。只允许操作授权目录及其下级路径。上传不覆盖同名文件，冲突返回 409。单个文件最多 5 MiB，超限返回 413。授权不足返回 403。上传不会自动建立索引。

### 3.7 用户表格分析

`POST /api/v2/public/analyses` 必须携带 `kb_id` 和 `warehouse_authorization_id`，后者也是本地授权 ID。

```json
{
  "kb_id": 7,
  "warehouse_authorization_id": "wauth_example",
  "warehouse_path": "/personal/项目/销售额.csv",
  "intent": "按地区汇总销售额"
}
```

分析需要读写权限。任务记录保存知识库和授权引用，后台读取表格、写入清单和产物、重试、下载均按原授权检查。结果写入输入文件所属授权目录下的 `runs/{runid}/`。授权失效时不会改用账户密钥。独立服务任务仍使用原有应用存储契约。

升级时统一发布 Knowledge Web、API 和 Worker，执行 Alembic 至 `20261227_analysis_scope`。新建用户分析的两个必填字段需要调用方同步更新。删除的 `/api/v2/public/warehouse/tool/credentials` 和 `/api/v2/public/warehouse/tool/credentials:connect` 不再接收 Warehouse 用户 JWT。保留以往任务和凭证记录。已有新授权分析记录时，降级迁移会拒绝丢弃授权字段。

## 4. Knowledge 调用的 Warehouse 接口

| 操作 | Warehouse 路径 | 要点 |
| --- | --- | --- |
| 创建 | `POST /api/v2/public/integrations/authorizations` | 提交 `appId`、`redirectUri`、`state`、`codeChallenge`、`codeChallengeMethod`、`scopes` 和 `expiresIn` |
| 交换 | `POST /api/v2/public/integrations/codes:exchange` | 提交相同 `appId`、`redirectUri`、一次性 `code` 和 `codeVerifier` |
| 访问 | `POST /api/v1/public/tools/warehouse/call` | 使用本次授权的 Bearer 凭证。目录枚举传末尾带斜线的 `prefix` |
| 撤销 | `POST /api/v2/public/integrations/clients/authorizations/{authorizationid}:revoke` | 传远端授权 ID 和对应的 Bearer 凭证，校验响应中的 ID 和状态 |

申请有效期 10 分钟，code 有效期 60 秒。创建和交换分别使用独立幂等键，网络重试时使用原键与原请求。交换成功后的 10 分钟内可按原请求恢复结果。授权列表呈现本地最近记录，Warehouse 侧撤销没有推送通知，实际 Tool 访问会立即被拒绝。错误响应使用 `code`、`message` 和 `request_id`，排障时不要记录原始回调、verifier 或凭证。

## 5. 部署与配置

1. 先升级 Node，确保 `POST /api/v1/public/identity/authorize/validate` 对目标应用及回调返回匹配的 `appId`、`redirectUri` 和 `data.isOnline=true`。在 Node 应用中心将 `https://knowledge.tidukongjian.com/warehouse/authorize/callback` 登记为 Knowledge 的回调并上架。若启用 Passport 登录，再登记 `https://knowledge.tidukongjian.com/api/v2/public/auth/passport/callback`。钱包身份展示登录不使用 Passport 回调。
2. 部署 Warehouse 后端和 Web，确保代理同时转发 `/api/v2/public/integrations/` 和原有的 `/api/v1/`。设置 `identity.node_url` 和独立的 `integrations.exchange_master_key`。代理必须以 `$server_name` 覆盖 `Host` 与 `X-Forwarded-Host`，并以 `$scheme` 覆盖 `X-Forwarded-Proto`。授权页和分享链接会使用这些受信任的头生成公开地址。移除旧 `integrations.clients`。首装时用 `openssl rand -base64 32` 生成交换加密密钥，升级保留原值。
3. 部署 Knowledge 后端、Worker 和 Web。按 [knowledge.toml.template](../../knowledge.toml.template) 更新 `/opt/deploy/knowledge/knowledge.toml`。Knowledge 用 `[application].identity_app_id` 作为 Node 应用 ID，并从经过可信代理的 HTTPS 请求来源生成 Warehouse 和 Passport 固定回调。Node 必须登记所启用功能的完整回调。升级脚本会校验并移除旧 Warehouse URL、客户端 ID 和回调 URL 配置。

```toml
[application]
identity_node_url = "https://node.example"
identity_app_id = "<Knowledge 在 Node 的 applications.uid>"

[warehouse]
warehouse_base_url = "https://warehouse.example"
object_storage_endpoint = "https://s3.example"  # 仅用于 S3 访问
token_encryption_secret = "<Knowledge 自己的 Fernet 密钥>"
```

首次生成 Fernet 密钥可执行 `python3 -c 'import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())'`。已有部署保留原密钥。`warehouse_app_id` 还决定已有资产目录，不能为接入新授权直接更换目录标识。业务配置保存在各自服务中，建议权限 `0600`，升级脚本不需要应用密钥。尚未完成的旧请求需重新发起。

## 6. 验收

- 在两个知识库、两个用户间检查授权隔离。只读授权不能用于写操作，另一个知识库不能引用该记录。
- 分别在 `/personal`、`/apps`、`/services` 下准备带文件的目录和同名前缀的相邻目录。一次授权后逐个绑定并导入，确认清单、读取和文档结果仅包含授权内容。
- 核对拒绝、过期、回调不匹配、Node 下架和网络重试。重复提交相同回调只能得到同一个授权结果。
- 分别在两端撤销并再次读取，确认访问失败。Knowledge 遇到远端撤销失败时应提示重试。已经导入的文档不受影响。
- 在目标环境通过真实钱包登录、Nginx、浏览器回调、Worker 导入和撤销完成验收。本地测试无法代替部署验收。
