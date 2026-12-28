# 第十六阶段：Common 公共任务标识迁移

## 目标与不变量

本阶段只把 `hidata_ai.generate_tasks.task_no` 物理列改名为 `task_id`，使数据库主表与公共 API 的字符串标识命名一致。它不重建任务、不修改任何任务标识值，也不修改数值主键或数值 FK。

迁移前后必须保持以下不变量：

- `generate_tasks.id` 仍是 `bigint` 主键，值不变。
- `generate_task_outputs.task_id`、`generation_outbox.task_id`、`hidata_common.user_assets.task_id` 仍是数值关联，继续指向 `generate_tasks.id`，列名、类型和值不变。
- 公共字符串标识仍为 `varchar(64) NOT NULL UNIQUE`，只改变物理列名。
- `provider_task_id`、Celery task id 和幂等键不参与迁移。

这里保留数值 FK 的旧物理列名是为了限制停机范围。应用内部必须将数值主键变量命名为 `task_pk`；新表使用 `generation_task_pk`。旧 FK 列的物理改名应作为独立迁移处理。

## 为什么 `task_no` 改为 `task_id`

`task_no` 适合人工可读、可录入或有业务排序规则的流水号。当前 `GT...` 值是机器生成的不透明公共标识，用于查询、轮询和跨服务关联，因此 `task_id` 更符合实际语义。原命名并不会导致数据错误，但继续保留会让 API 与代码长期携带两套词汇。

## 执行前

1. 确认数据库是 `app`，且已核对 `hidata_ai.generate_tasks` 的表结构。
2. 备份 `hidata_ai.generate_tasks` 的 schema 和数据。
3. 停止 8001 API、Common Celery worker、定时任务，以及所有会读写 `generate_tasks` 的消费者。
4. 确认所有 Common 进程仍配置 `GENERATION_TASK_ID_DB_COLUMN=task_no`。
5. 确认没有另一批发布进程使用 `GENERATION_TASK_ID_DB_COLUMN=task_id`。

## 执行顺序

1. 手动执行 `phase_16_common_task_id_migrate.sql`。
2. 手动执行 `phase_16_common_task_id_verify.sql`。
3. 校验结果中每一行 `problem_count` 都必须为 `0`；任何非零结果都不得启动服务。
4. 将 API、Celery worker、定时任务和管理进程统一改为 `GENERATION_TASK_ID_DB_COLUMN=task_id`。
5. 同一批次重启这些进程，验证创建、详情、轮询、取消、任务输出、资产关联和 outbox 链路。

迁移脚本持有表级排他锁，锁等待上限为 10 秒，语句上限为 5 分钟；拿不到锁或前置条件不满足时会整体回滚。脚本没有 `INSERT`、`UPDATE`、`DELETE` 或类型转换。

## 回滚

只有在尚未启动新配置进程，或已经停止所有 `GENERATION_TASK_ID_DB_COLUMN=task_id` 进程时，才可执行 `phase_16_common_task_id_rollback.sql`。回滚后将所有 Common 进程统一恢复为 `GENERATION_TASK_ID_DB_COLUMN=task_no`，再启动服务并重新验证。

数据库回滚只恢复物理列名，不恢复公共 API 的旧字段；公共契约仍使用 `task_id`。禁止让使用两种物理列配置的 Common 进程同时运行。
