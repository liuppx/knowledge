# knowledge OpenAPI

`knowledge.openapi.yaml` 是 knowledge HTTP API 的权威接口契约，由 FastAPI 应用实际注册的路由和 Pydantic schema 自动生成。

## 文件

- `knowledge.openapi.yaml`：OpenAPI 3.1 接口定义。
- `../../API接入文档.md`：服务接入顺序、认证方式和使用建议。
- `../../控制面API文档.md`：控制台与治理场景说明。

## 更新规范

后端增加、删除或修改接口后，在仓库根目录执行：

```bash
.venv/bin/python scripts/export_openapi.py
```

提交接口代码时，应同时提交更新后的 `docs/openapi/knowledge.openapi.yaml`。

不要手工编辑生成文件。接口字段、请求体和响应结构应在 FastAPI 路由或 Pydantic schema 中修改，然后重新导出。

新增接口遵守社区 `specification/API.md`，路径使用 `/api/v2/<category>/...`，分类为 `public`、`admin` 或 `internal`。版本化接口统一声明 `ErrorResponse`，包含 `code`、`message` 和 `request_id`。接口分类和鉴权要求记录在 `x-api-category` 与 `x-authentication` 扩展中。公开接口的限流规则记录在 `x-rate-limit` 扩展中，管理员接口通过 `[security].admin_wallet_addresses` 授权。

Knowledge 当前对外业务接口统一使用 `/api/v2/<category>/...`。本次是首次生产发布前的破坏性收敛，旧的 `/kbs`、`/service`、`/ops`、`/memory` 和 `/api/v1` Knowledge 路径均已删除，OpenAPI 中不保留 deprecated 兼容路由。`tests/test_openapi_contract.py` 固定当前公开、管理和内部消费面，防止后续接口漂移。

## 契约冻结与防漂移

`tests/test_openapi_contract.py` 提供两道门禁：

1. **防漂移**：断言 committed 的 yaml 与 app 当前生成的完全一致。改了接口却忘记重新导出，测试会失败并提示运行 `scripts/export_openapi.py`。
2. **消费者面冻结**：`/api/v2/internal/*` 是 Chat / Agent / Project 依赖的运行时契约，其路径与方法被固定校验。删除或重命名属于破坏性变更，必须先在 `knowledge/api/openapi.py` 中提升 `OPENAPI_VERSION` 并与消费方协调。

生成逻辑集中在 `knowledge/api/openapi.py`（`build_openapi_schema` / `dump_openapi_yaml`），导出脚本与测试共用，确保生成与校验方式一致。

## 本地查看

启动 knowledge API 后，可以使用 FastAPI 自带页面查看当前运行版本：

- Swagger UI：`http://127.0.0.1:8002/docs`
- ReDoc：`http://127.0.0.1:8002/redoc`
- OpenAPI JSON：`http://127.0.0.1:8002/openapi.json`

仓库中的 YAML 用于代码审查、SDK 生成、接口测试和外部系统集成；运行时 `/openapi.json` 用于确认当前服务实际加载的接口版本。
