# Knowledge 控制面 API 文档

接口契约统一维护在 `docs/openapi/knowledge.openapi.yaml`。本文档保留控制台和治理场景说明，不再手工承担完整接口定义。

本文档覆盖控制台和测试常用的控制面接口。

不包含：

- `service search` 面向外部服务的读面接口

那部分继续参考 `docs/integrations/API接入文档.md`。

## 1. 登录

### `POST /api/v2/public/auth/identity/login/sessions`

创建钱包身份登录会话，由夜莺钱包或兼容钱包扩展完成身份授权。

### `POST /api/v2/public/auth/identity/login/sessions:verify`

验证钱包返回的身份呈现并签发 Knowledge JWT。

Passkey 登录的版本化接口包括 `POST /api/v2/public/passports/sessions`、只读状态查询 `GET /api/v2/public/passports/sessions/{sessionid}`，以及获取登录令牌的 `POST /api/v2/public/passports/sessions/{sessionid}:complete`。

钱包签名 challenge 流程也保留为版本化公开 API，供需要独立签名证明的场景使用。

### `POST /api/v2/public/auth:challenge`

输入：

```json
{
  "wallet_address": "0x..."
}
```

用途：

- 获取钱包签名 challenge

### `POST /api/v2/public/auth:verify`

输入：

```json
{
  "wallet_address": "0x...",
  "signature": "0x..."
}
```

输出：

- `knowledge JWT`

## 2. Warehouse 目录访问与既有应用存储接口

控制台的文件浏览、预览、上传、导入和表格分析统一使用 [Warehouse 目录授权](Warehouse应用授权API契约.md)。导入只申请读取，上传和分析需要用户主动授予读写权限。控制台不再接收 Warehouse 登录令牌，已移除账户级 Tool 凭证接口。

下列存储凭证接口用于已有应用存储调用方和绑定维护。新接入请使用知识库授权下的 `entries`、`preview` 和 `files`。

### 2.1 读凭证

#### `GET /api/v2/public/warehouse/credentials/read`

返回当前钱包的读凭证列表。

#### `POST /api/v2/public/warehouse/credentials/read`

输入：

```json
{
  "key_id": "ak_xxx",
  "key_secret": "sk_xxx",
  "root_path": "/apps/knowledge.yeying.pub/library/contracts"
}
```

行为：

- 校验 key 格式
- 校验 `root_path` 在当前 app 目录内
- 用 Basic Auth 访问目标路径
- 可访问才保存

#### `GET /api/v2/public/warehouse/credentials/read/{credentialid}/secret`

返回明文 `sk`。

#### `DELETE /api/v2/public/warehouse/credentials/read/{credentialid}`

删除读凭证。

约束：

- 如果仍被 `SourceBinding` 引用，会返回冲突

### 2.2 写凭证

#### `GET /api/v2/public/warehouse/credentials/write`

返回当前钱包的写凭证摘要：

```json
{
  "configured": true,
  "credential": {
    "id": 1,
    "credential_kind": "read_write",
    "key_id": "ak_xxx",
    "key_secret_masked": "sk_t****rite",
    "root_path": "/apps/knowledge.yeying.pub",
    "status": "active"
  }
}
```

#### `POST /api/v2/public/warehouse/credentials/write`

输入与读凭证相同，但语义为写凭证配置。

行为：

- 当前钱包只保留一条写凭证
- 再次保存会覆盖旧写凭证

#### `GET /api/v2/public/warehouse/credentials/write/secret`

返回当前写凭证的明文 `sk`。

#### `DELETE /api/v2/public/warehouse/credentials/write`

删除当前写凭证。

## 3. Warehouse 浏览与上传

### `GET /api/v2/public/warehouse/status`

这里只统计账户的直接存储凭证。请通过 `GET /api/v2/public/knowledge/{kbid}/warehouse/authorizations` 查看当前知识库的目录授权状态。

字段示例：

- `credentials_ready`
- `read_credentials_count`
- `write_credential_id`
- `write_credential_status`
- `current_app_root`

### `GET /api/v2/public/warehouse/browse`

参数：

- `path`
- `credential_id`
- `use_write_credential`

示例：

```http
GET /api/v2/public/warehouse/browse?path=/apps/knowledge.yeying.pub/uploads&credential_id=2
```

或：

```http
GET /api/v2/public/warehouse/browse?path=/apps/knowledge.yeying.pub/uploads&use_write_credential=true
```

### `GET /api/v2/public/warehouse/preview`

参数与浏览一致，但只支持文件。

### `POST /api/v2/public/warehouse:upload`

表单字段：

- `file`
- `target_dir`

说明：

- 只使用写凭证
- 没有写凭证时直接失败

### `GET /api/v2/public/warehouse/uploads`

返回最近上传记录。

## 4. 绑定源

### `GET /api/v2/public/knowledge/{kbid}/bindings`

返回当前知识库绑定源列表，以及每个绑定的凭证摘要和同步状态。

### `POST /api/v2/public/knowledge/{kbid}/bindings`

使用当前用户在此知识库的有效目录授权创建绑定。

```json
{
  "source_path": "/personal/项目文档",
  "scope_type": "auto",
  "warehouse_authorization_id": "<Knowledge 返回的授权 ID>"
}
```

路径须位于获准读取的目录内。请勿同时传入 `credential_id`。直接存储访问仍支持单独传入 `credential_id`，路径须在当前应用目录和读凭证范围内。

### `PATCH /api/v2/public/knowledge/{kbid}/bindings/{bindingid}`

输入：

```json
{
  "enabled": false
}
```

### `DELETE /api/v2/public/knowledge/{kbid}/bindings/{bindingid}`

只删除绑定，不删除原文件，也不删除读凭证。

## 5. 导入任务

### 手工任务

- `POST /api/v2/public/knowledge/{kbid}/tasks:import`
- `POST /api/v2/public/knowledge/{kbid}/tasks:reindex`
- `POST /api/v2/public/knowledge/{kbid}/tasks:delete`

输入：

```json
{
  "source_paths": [
    "/apps/knowledge.yeying.pub/uploads/demo.txt"
  ],
  "credential_id": 2
}
```

说明：

- `credential_id` 可选
- 传入时会记录到 `stats_json.explicit_credential_id`

### 按绑定源创建任务

- `POST /api/v2/public/knowledge/{kbid}/tasks:importfrombindings`
- `POST /api/v2/public/knowledge/{kbid}/tasks:reindexfrombindings`
- `POST /api/v2/public/knowledge/{kbid}/tasks:deletefrombindings`

输入：

```json
{
  "binding_ids": [1, 2]
}
```

说明：

- 不传 `binding_ids` 时默认取全部启用中的绑定源
- 绑定缺少凭证会直接报错
- `stats_json.created_from = "bindings"`

### 任务查询与 worker 处理

常用接口：

- `GET /api/v2/public/tasks`
- `GET /api/v2/public/tasks/{taskid}`
- `GET /api/v2/public/tasks/{taskid}/items`
- `POST /api/v2/public/tasks/{taskid}:retry`
- `POST /api/v2/public/tasks/{taskid}:cancel`

队列任务由常驻 worker 消费。公开 API 不提供手动触发全局队列处理的接口。

## 6. Source / Asset 治理

如果使用 `Source` 主线而不是 `Binding` 主线，常用接口还有：

- `POST /api/v2/public/knowledge/{kbid}/sources`
- `GET /api/v2/public/knowledge/{kbid}/sources`
- `GET /api/v2/public/knowledge/{kbid}/sources/{sourceid}`
- `PATCH /api/v2/public/knowledge/{kbid}/sources/{sourceid}`
- `POST /api/v2/public/knowledge/{kbid}/sources/{sourceid}:scan`
- `GET /api/v2/public/knowledge/{kbid}/sources/{sourceid}/assets`
- `GET /api/v2/public/knowledge/{kbid}/assets`

这些接口同样遵守当前 app 路径边界。

## 7. 运维接口

常用接口：

- `GET /api/v2/admin/ops/overview`
- `GET /api/v2/admin/ops/stores/health`
- `GET /api/v2/admin/ops/workers`
- `GET /api/v2/admin/ops/tasks/failures`

说明：

- 都要求先登录并携带 `knowledge JWT`，且钱包地址必须列在 `knowledge.toml` 的 `[security].admin_wallet_addresses` 中
- 每次成功访问和已登录但未获准的访问都会记录钱包地址、请求 ID、方法与路径

## 8. 当前状态字段说明

### 凭证状态

- `active`
- `invalid`
- `revoked_local`

### 绑定状态

- `pending_sync`
- `syncing`
- `indexed`
- `failed`
- `disabled`

### 任务状态

- `pending`
- `running`
- `succeeded`
- `failed`
- `partial_success`
- `cancel_requested`
- `canceled`

## 9. 相关文档

- `docs/integrations/API接入文档.md`
- `docs/integrations/Warehouse鉴权与绑定重构说明.md`
- `docs/integrations/Warehouse凭证使用说明.md`
- `docs/guides/控制台操作手册.md`
