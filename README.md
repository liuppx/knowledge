# knowledge

Knowledge 是知识运营与发布服务。后端在 `knowledge/`，前端工程在 `web/`。

## 本地启动

需要本机已安装：

- Python 3.11+，命令使用 `python3`
- [uv](https://docs.astral.sh/uv/)
- Node.js 与 npm
- PostgreSQL（本机服务或远程实例）

### 1. 准备 PostgreSQL

项目只支持 PostgreSQL。Knowledge 不负责启动数据库，请使用本机 PostgreSQL、系统服务或已有的远程实例。不要依赖 Docker/Compose 才能运行 Knowledge。

数据库准备好后，用配置文件中的连接串验证数据库：

```bash
export DATABASE_URL='postgresql://knowledge:knowledge@127.0.0.1:5432/knowledge?gssencmode=disable'
psql "$DATABASE_URL" -c 'select 1'
```

本地开发默认连接串为：

```toml
[application]
database_url = "postgresql://knowledge:knowledge@127.0.0.1:5432/knowledge?gssencmode=disable"
```

如本机已有 PostgreSQL，请在根目录的 `knowledge.toml` 中将 `application.database_url` 改为其可用连接串。测试使用独立数据库 `knowledge_test`；可通过 `TEST_DATABASE_URL` 覆盖其连接串，该库需要能被测试清空。

### 2. 安装依赖并准备配置

在项目根目录执行：

```bash
uv sync --locked
(cd web && npm install)
cp knowledge.toml.template knowledge.toml
# 编辑 knowledge.toml，填写数据库连接、密钥和其他主机配置。
```

根目录的 `knowledge.toml.template` 是完整配置模板，复制后形成根目录的 `knowledge.toml`。默认值仍由 `knowledge/core/settings.py` 提供。有效配置优先级从高到低为：进程环境变量 > `.env`（旧版兼容）> secrets 目录 > `knowledge.toml` > `config/local.toml`（旧版兼容）> 代码默认值。生产配置方式见 [部署指南](docs/operations/部署指南.md)。

如果工作目录中还留有旧版 `.env`，其中的值会覆盖 `knowledge.toml`。把需要的值迁入 TOML 后删除旧文件，后续只维护 `knowledge.toml`。

### 3. 本地直接启动

Knowledge 的本地完整联调由一个后端进程和一个后台任务进程组成。它们是同一个产品的内部运行角色，不需要安装或启动两个产品。

先在第一个终端启动后端：

```bash
uv run knowledge
```

默认监听 `127.0.0.1:8002` 并启用热重载。需要调整时可用 `uv run knowledge --host 0.0.0.0 --port 8002`；关闭热重载用 `uv run knowledge --no-reload`。

再在第二个终端启动后台任务处理：

```bash
cd /path/to/knowledge
uv run python -m knowledge.workers.runner
```

后端只调试页面、接口或检索时，可以暂时不启动第二个进程；导入、重建索引、删除等异步任务需要它运行。

数据库迁移使用：

```bash
uv run alembic upgrade head
```

运行测试：

```bash
uv run pytest -q
```

后端启动后可以访问：

- API base URL: `http://127.0.0.1:8002`（生产控制台由独立静态制品和 Nginx 提供）
- Health: `http://127.0.0.1:8002/health`
- Swagger UI: `http://127.0.0.1:8002/docs`

如果已有 `.venv` 是旧 Python 创建的，请重建：

```bash
deactivate
rm -rf .venv
python3 -m venv .venv
uv sync --locked
```

### 4. 启动前端开发服务器

另开一个终端：

```bash
cd web
npm run dev
```

前端默认访问：`http://127.0.0.1:5113/`

前端开发服务器会把所有服务请求代理到后端（默认 `http://127.0.0.1:8002`，可用 `KNOWLEDGE_API_URL` 改写），所以先启动后端。生产环境不运行开发服务器：构建的 `web/dist` 作为 `knowledge-web` 静态制品单独部署，由 Nginx 提供页面并把 API 请求代理到后端。

如果 5113 端口被占用：

```bash
npm run dev -- --port 5184
```

### 5. 生产部署

生产部署使用 `scripts/starter.sh` 和 `scripts/package.sh`，不要把它们当成本地开发入口。发布包不携带构建机的 `.venv`，服务启动时由 `pyenv` 选择主机兼容的 Python，再在当前发布目录生成独立 `.venv`：

```bash
scripts/starter.sh start
scripts/starter.sh status
scripts/starter.sh stop
```

生产主机需要预先安装 `pyenv` 和 Knowledge 要求的 Python 版本。默认使用 `PYENV_ROOT=/opt/deploy/.pyenv` 与 Python `3.12.13`，可以通过 `KNOWLEDGE_PYENV_ROOT`、`KNOWLEDGE_PYTHON_VERSION` 和 `KNOWLEDGE_VENV_DIR` 覆盖。首次启动会使用 `uv.lock` 安装依赖，过程不会调用或改写 `/usr/bin/python3`。

长期运行和扩展后台处理能力建议使用 systemd，参见 `docs/operations/Worker部署与扩缩容建议.md`。

### 6. 创建离线部署包

生成不依赖 Docker 的发布制品：`knowledge` service 和 `knowledge-web` static 分别记录在同一 manifest，可独立升级和回滚。

```bash
scripts/package.sh
```

## 常见问题

- `Address already in use`：端口被占用。后端可改 `--port 8003`；前端可用 `npm run dev -- --port 5184`。
- `tomllib` 或 `datetime | None` 导入错误：当前 `.venv` 使用了过低的 Python 版本，请用 Python 3.11+ 重建 `.venv`。
- `password authentication failed for user "knowledge"`：确认本机 PostgreSQL 已启动，或在 `knowledge.toml` 的 `[application]` 表填写实际可用的 `database_url`。

## 更多文档

- [核心概念](docs/architecture/核心概念.md)：项目中的领域对象、角色和术语，第一次接触本项目建议先读。
- [系统架构](docs/architecture/系统架构.md)：组件、与社区产品的分工和主要数据流。
- [数据模型](docs/architecture/数据模型.md)：数据库表、关系、约束和状态取值。
- [文档目录](docs/README.md)：全部设计、接口、运维文档的入口。
