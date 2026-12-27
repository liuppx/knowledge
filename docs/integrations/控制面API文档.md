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

## 2. Warehouse 目录授权

创建知识库使用 `POST /api/v2/public/knowledge`。通过 `POST /api/v2/public/knowledge/{kbid}/warehouse/authorizations` 申请目录授权，用户在 Warehouse 确认后由 Knowledge 完成回调。详见 [应用授权 API 契约](Warehouse应用授权API契约.md)。

查询 `GET /api/v2/public/knowledge/{kbid}/warehouse/authorizations`。选用当前知识库中状态为 `active`、在有效期内且覆盖目标路径的授权。下文的 `authorizationid` 和请求体中的 `warehouse_authorization_id` 都取列表项的本地 `id`。

## 3. 浏览、预览与上传文件

以下接口的共同前缀为 `/api/v2/public/knowledge/{kbid}/warehouse/authorizations/{authorizationid}`。

| 操作 | 请求 | 所需权限 |
| --- | --- | --- |
| 浏览直接子项 | `GET /entries?path=/personal/docs` | 读取 |
| 预览文件 | `GET /preview?path=/personal/docs/demo.md` | 读取 |
| 上传文件 | `POST /files`，表单字段 `target_dir` 和 `file` | 读取和写入 |

上传单文件最大 5 MiB，成功返回 201，同名冲突返回 409。上传后创建绑定并调用 `POST /api/v2/public/knowledge/{kbid}/tasks:importfrombindings` 创建导入任务。

## 4. 绑定源

### `GET /api/v2/public/knowledge/{kbid}/bindings`

返回当前知识库绑定源列表，以及每个绑定的目录授权 ID 和同步状态。

### `POST /api/v2/public/knowledge/{kbid}/bindings`

使用当前用户在此知识库的有效目录授权创建绑定。

```json
{
  "source_path": "/personal/项目文档",
  "scope_type": "auto",
  "warehouse_authorization_id": "<Knowledge 返回的授权 ID>"
}
```

路径须位于获准读取的目录内。重新绑定同一路径会更新目录授权。

### `PATCH /api/v2/public/knowledge/{kbid}/bindings/{bindingid}`

输入：

```json
{
  "enabled": false
}
```

### `DELETE /api/v2/public/knowledge/{kbid}/bindings/{bindingid}`

只删除绑定，不删除原文件，也不撤销目录授权。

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
  "warehouse_authorization_id": "wauth_example"
}
```

说明：

导入与重建可显式指定目录授权，省略时必须已有覆盖路径的有效绑定或来源。删除本地索引无需访问 Warehouse。入队时记录任务使用的授权，重试不能更换授权。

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
- 导入和重建时，未授权、过期、撤销或越界的绑定会被拒绝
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
