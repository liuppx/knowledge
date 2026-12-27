# Warehouse 目录授权验收

以一个测试知识库和一个空的 Warehouse 测试目录完成联验。请先确认 Knowledge Web、API 和 Worker 已升级到同一版本。授权和撤销由用户在浏览器确认，协助验收的人只需知道知识库 ID、任务 ID 和失败时的 request_id。

## 一起操作

| 步骤 | 用户在网页上的操作 | 共同核对 |
| --- | --- | --- |
| 1 | 钱包登录，创建知识库「目录验收」。在 Warehouse 的个人空间新建测试目录，将 [交接说明.md](warehouse/交接说明.md) 放入子目录。 | Knowledge 的 Warehouse 页仅需选择知识库和连接目录。 |
| 2 | 点击 **连接 Warehouse 目录**，选择该测试目录，仅允许读取。回到 Knowledge 后选择 **绑定并导入**。 | 能看到子目录，导入任务成功，文档列表有交接说明。只读时无法上传或发起表格分析。 |
| 3 | 在知识库检索中搜索 `KY-ORBIT-271`。再切换到另一个空知识库搜索。 | 第一个库有周三下午三点的交接记录，另一个库无命中。已发布知识检索需先构建证据、审核并发布。 |
| 4 | 展开 **需要上传文件或分析表格？**，选择 **连接读写目录**，在 Warehouse 主动勾选写入，上传 [交接表.csv](warehouse/交接表.csv)。 | 上传内容不同的同名文件会提示冲突，原文件保留。分析「按 team 汇总 records」，资料组应为 17，审核组为 8。可下载分析结果。 |
| 5 | 撤销本次读写授权。再尝试下载该次分析结果。 | 旧结果不可下载。已有文档仍可检索。再撤销只读授权，旧绑定提示重新连接，导入和重建按钮禁用。 |
| 6 | 重新连接原目录，并重新绑定原路径。 | 新任务可以导入。历史任务不得自动换用新授权。确认后可清理本次测试数据。 |

若升级前已有手工密钥绑定，额外核对原文档、索引和绑定路径均在。未重新授权时无法导入，重新连接后可用同一路径更新绑定。请勿在验收时撤销其他产品正在使用的密钥。

## 自动化检查

使用独立 PostgreSQL 测试库。测试会重建默认 schema，请勿连接业务库。验收脚本会使用当前仓库的真实文档、Knowledge API、数据库和 Worker，模拟 Warehouse 授权和 Tool 以及模型服务。

```bash
export TEST_DATABASE_URL='postgresql:///knowledge_test'
scripts/test.sh --suite integration --quiet
scripts/test.sh --suite eval --quiet
uv run python scripts/product_acceptance.py --max-accept 0
```

- `tests/test_storage_cutover.py` 覆盖空库、旧记录隔离、混合目录、单文件、任务重绑、撤销及服务授权。
- `tests/test_migrations_api.py` 和 `tests/test_session_migration.py` 覆盖迁移 Key、专用会话目录、续传、同名冲突、导入和多目录选择，使用虚构会话。
- `.eval/acceptance_report.md` 给出各项结果和检索命中来源。检索通过条件为 11 道带预期来源的问题中至少 9 道命中。Q12 需要人工判断回答是否有依据。

如需验证跨机器会话归档，请先按 [会话迁移与记忆使用](../guides/会话迁移与记忆使用.md) 在本机导出并审核。目录验收无需上传私人会话、钱包私钥或服务密钥。
