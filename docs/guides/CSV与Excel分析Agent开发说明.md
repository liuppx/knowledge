# CSV 与 Excel 分析 Agent 开发说明

> 状态：Knowledge V2 M1 进行中
>
> 日期：2026-08-05
>
> 架构来源：[知识库架构 V2](../roadmap/知识库架构V2.md)

## 1. 当前实现

服务调用方创建：

```http
POST /api/v2/internal/agents/runs
X-Service-Api-Key: svc_...
Content-Type: application/json

{
  "session_id": "chat-session-1",
  "external_id": "chat-session-1:message-1",
  "run_type": "spreadsheet_analysis",
  "inputs": [
    {
      "kind": "warehouse_asset",
      "warehousePath": "/apps/knowledge.yeying.pub/uploads/sales.csv",
      "sha256": "...",
      "size": 1024,
      "contentType": "text/csv"
    }
  ],
  "intent": "检查字段结构和空值",
  "constraints": {
    "analysis_plan": {
      "group_by": ["region"],
      "aggregations": [
        {"column": "amount", "op": "sum", "alias": "total_amount"}
      ],
      "sort": [{"column": "total_amount", "direction": "desc"}],
      "limit": 1000
    },
    "output_formats": ["markdown", "csv", "xlsx", "png"]
  }
}
```

Run 初始状态为 `queued`。常驻 Worker 领取后依次执行：

```text
resolve -> profile -> publish -> completed
```

当前生成：

- `profile.json`：格式、行列数、字段类型、空值和少量样本。
- `analysis-plan.json`：经过白名单校验的版本化分析计划。
- `result.csv`：计划产生数据结果时生成，包含公式注入防护。
- `result.xlsx`：带冻结表头、筛选和基本列宽的 Excel 结果，聚合字段保持数值类型。
- `chart.png`：分组数值聚合的基础柱状图，固定为 1000×600，最多展示 20 项。
- `summary.md`：面向 Chat 展示的字段概览。
- `manifest.json`：Run、输入和 Artifact 的 Warehouse 投影。

查询接口：

```text
GET /api/v2/internal/agents/runs/{run_id}
GET /api/v2/internal/agents/runs/{run_id}/inputs
GET /api/v2/internal/agents/runs/{run_id}/steps
GET /api/v2/internal/agents/runs/{run_id}/events?after=<sequence>
GET /api/v2/internal/agents/runs/{run_id}/artifacts
POST /api/v2/internal/agents/runs/{run_id}/cancel
```

`events` 同时支持 JSON 增量查询和 SSE。Chat 发送 `Accept: text/event-stream`，并使用 `Last-Event-ID` 传递上一个 sequence，即可在断线后续传；未启用流式连接时继续传 `?after=<sequence>` 轮询。Run 到达终态且已发送全部事件后，SSE 自动关闭。

`POST /api/v2/internal/agents/runs/{run_id}/cancel` 和控制台用户的 `POST /api/v2/public/analyses/{runid}:cancel` 将未终结的 Run 置为 `cancelled`。排队中的 Run 不会再被 Worker 领取。运行中的 Run 会在主要阶段边界检查取消状态并停止后续处理；正在进行的单次文件、模型或 Warehouse 操作不会被强行中断。取消事件会进入 Run 事件流，进行中的步骤会标记为 `cancelled`。

控制台用户创建分析时必须提供 `kb_id`、`warehouse_authorization_id`、`warehouse_path` 和 `intent`。选择已授权读写的目录后，后台将结果保存到该目录下的 `runs/{runid}/`。请求示例见 [Warehouse 应用授权 API 契约](../integrations/Warehouse应用授权API契约.md)。上面的内部服务请求参数保持不变。

控制台用户（钱包 JWT）使用符合社区 API 规范的 `/api/v2/public/analyses` 接口。列表与创建使用 `GET` 和 `POST /api/v2/public/analyses`，运行详情、事件和产物使用 `/api/v2/public/analyses/{runid}` 下的子资源。取消和重试分别使用 `POST /api/v2/public/analyses/{runid}:cancel` 与 `POST /api/v2/public/analyses/{runid}:retry`，事件流为 `GET /api/v2/public/analyses/{runid}/events:stream`，产物通过 `GET /api/v2/public/analyses/{runid}/artifacts/{artifactid}:download` 下载。

## 2. 自然语言计划生成

当调用方没有提供 `constraints.analysis_plan` 且配置了 Router 时，Knowledge 通过所选供应商的 `POST /v1/chat/completions` 端点把 `intent` 转换为相同的白名单计划。以下示例使用 OpenAI 的模型。

```toml
[model]
model_provider_mode = "openai"
model_gateway_base_url = "https://router.example/v1"
model_gateway_api_key = "..."
analysis_planner_model = "gpt-4o-mini"
analysis_planner_timeout_seconds = 30
```

Knowledge 只向 Router 发送：

- 用户分析意图；
- 文件格式和行数；
- 字段名、推断类型、空值数和非空数。

不会发送 profile 中的样本值、完整行或 Warehouse 凭证。请求使用 `response_format=json_object`、`temperature=0`，返回计划仍需通过本地白名单和真实列名校验。

`analysis-plan.json.generatedBy` 记录供应商、端点、模型、response ID、token usage 和 prompt version。Router 未配置、请求失败、JSON 非法或计划引用未知字段时，自动降级为 `profile_only`，并记录 `fallbackReason`；不会尝试执行模型文本。

## 3. M1 限制

- 输入路径必须位于 Knowledge 当前 Warehouse app scope；Chat app 跨空间访问等待 Warehouse delegated token。
- 单文件压缩前最大 50 MiB，最多 profile 100,000 行、256 列。
- CSV 支持 UTF-8/UTF-8 BOM 和 GB18030，探测 `,`、Tab、`;`、`|` 分隔符。
- XLSX 使用只读 ZIP/XML profile，不重新计算公式，不执行宏；展开后内容上限 200 MiB。
- 已支持选列、过滤、排序、分组以及 `count/sum/avg/min/max` 聚合；暂不支持 Join、窗口函数和多序列/自定义图表。
- `output_formats` 支持 `markdown/csv/xlsx/png`；未指定时默认生成 CSV、XLSX，并在适用时生成 PNG。
- Worker 当前读取完整对象；Range、DuckDB/PyArrow 流式处理属于 M2。

## 4. 运行 Worker

```bash
scripts/run_worker.sh 1
```

Worker 同时处理原有知识导入任务和排队的 spreadsheet analysis Run，并按照 `worker_task_concurrency` 配置并发执行。

分析 Run 在领取时记录 `claimed_by` 和 `heartbeat_at`，后台线程持续更新心跳。续期间隔使用 `worker_task_heartbeat_interval_seconds`，范围为 5 秒至有效租约时长的三分之一。租约时长使用 `worker_run_lease_ttl_seconds`，默认 120 秒，最短 15 秒。

每次 Worker 轮询开始时，系统检查失联的分析 Run，将其置为 `failed`，同时关闭运行中的步骤、写入 `retryable=true` 的 `run.failed` 事件并同步 Warehouse manifest。历史 Run 缺少心跳时以 `started_at` 判断过期。调用方可通过现有重试接口创建新一次尝试，继续使用已冻结的输入。

终态变更和产物登记共用 Run 行锁。Warehouse 写入返回后再次检查运行状态，只有仍处于 `running` 的 Run 可以登记产物。租约过期或取消期间已经发出的单次 Warehouse 写入可能产生未登记对象，这类对象需要按运行目录保留策略清理。

## 5. 错误语义

- 输入不是 CSV/XLSX：创建 Run 返回 `400`。
- 输入 SHA-256 与读取内容不同：Run 进入 `failed`，防止路径覆盖导致输入替换。
- 文件超过 M1 限制、编码无法识别、XLSX 损坏或包含宏：Run 进入 `failed`。
- Warehouse 临时读取错误会标记为可重试事件。调用方可对 `failed` 或 `cancelled` 的 Run 调用 `POST /api/v2/internal/agents/runs/{run_id}/retry`：系统新建一个 `queued` 子 Run，复用原 Run 冻结后的输入（含 sha256）、intent 与 constraints，`attempt` 加 1，`retry_of_run_id` 指向原 Run；原 Run 的状态、事件和产物不变。同一 Run 只能派生一个重试，重复调用返回同一子 Run；要再试，请对最新一次尝试调用 retry。对仍在排队/运行或已完成的 Run 调用返回 `409`。由于复用冻结 sha256，源文件被覆盖后重试会明确失败，不会静默读取新内容。

失败原因只写入脱敏摘要，不能包含 Warehouse 密钥或完整文件内容。

## 6. 下一开发批次

SSE 事件流（含 `Last-Event-ID` 续传）和取消接口已实现，见 §1。以下为尚未完成的事项：

1. 基于 DuckDB/PyArrow 替换 M1 内存执行器（当前依赖中尚无 `duckdb`/`pyarrow`）。
2. Warehouse Range 分段读取和大文件流式处理，替代当前的完整对象读取。
3. retry/attempt：已实现手动重试（见 §5）；自动重试策略仍未实现。
4. 为分析 Worker 提供隔离执行和 CPU、内存、执行时间限制。
5. Chat 侧服务端代理、Run 状态 UI 和产物下载：属于独立的 Chat 仓库，不在本仓库实现。
