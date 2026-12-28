# Phase 17/18: generation task FK rename

第十六阶段已经把 `hidata_ai.generate_tasks.task_id` 固定为对外公开的字符串任务号。
下面四个历史列原本也叫 `task_id`，但实际保存的是 `hidata_ai.generate_tasks.id` 这个 bigint 主键：

- `hidata_ai.generate_task_outputs.task_id`
- `hidata_ai.generation_outbox.task_id`
- `hidata_common.user_assets.task_id`
- `hidata_canvas.canvas_task_links.task_id`

为了避免“公开字符串 task_id”和“内部数字外键”继续混名，这四列统一改名为：

- `generation_task_pk`

## 当前状态

第十八阶段 SQL 执行并验证成功后，第十九阶段代码已经固定读取 `generation_task_pk`。
当前生产代码不再使用 `GENERATION_TASK_FK_DB_COLUMN` 过渡开关。

## 执行方式

这些脚本都是纯 SQL，适合直接在 DBeaver、Navicat、DataGrip、pgAdmin 等 GUI 客户端里执行。

如果使用 `psql` 命令行，可以在执行前自行开启：

```sql
\set ON_ERROR_STOP on
```

GUI 客户端不要执行上面这一行，因为它是 `psql` 专用元命令，不是 PostgreSQL SQL 语句。

## 迁移顺序

1. 停止所有读写这些表的后端及相关 Celery worker、beat。
2. 备份 `app`。
3. 手工执行 `phase_17_generation_task_fk_migrate.sql`。
4. 执行 `phase_17_generation_task_fk_verify.sql`，确认所有 `problem_count` 都是 `0`。
5. 部署第十九阶段或更新后的代码。
6. 重启后端和 worker，再执行相关链路的 Mock/真实冒烟测试。

## 回退

如需回退，必须先停止所有使用 `generation_task_pk` 的相关进程，再执行：

```text
phase_17_generation_task_fk_rollback.sql
```

回退后需要切回第十八阶段兼容代码，或重新执行迁移后再启动第十九阶段代码。

## 迁移性质

迁移脚本只执行：

- `RENAME COLUMN`
- `RENAME CONSTRAINT`
- `ALTER INDEX ... RENAME`

不会插入、删除、更新业务数据。
