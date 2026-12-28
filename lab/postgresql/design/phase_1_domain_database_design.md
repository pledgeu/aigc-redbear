# 画布数据库设计

首次部署请使用[数据库初始化脚本](../../../deploy/app/database/README.md)。以下为旧版画布结构升级的设计记录，配套草案为 [phase_1_target_ddl.sql](phase_1_target_ddl.sql)。

## 数据归属

1. 用户、文件和用户资产仍属于 `hidata_common`。
2. 模型、生成任务、任务输出和 outbox 仍属于 `hidata_ai`。
3. 画布 schema 只保存业务聚合根、领域对象及其到共享任务/资产的关联，
   不复制生成任务或文件记录。
4. 所有业务主表使用软删除；版本/关联表保留审计轨迹，不用 URL 代替文件外键。
5. JSONB 只用于结构确实开放的文档、快照和模型参数；可检索、可约束的业务实体
   应正规化为关系表。
6. 跨 schema 外键采用完整限定名，例如 `hidata_common.users(id)` 和
   `hidata_ai.generate_tasks(id)`。

## 画布 `hidata_canvas`

### 表设计

| 表 | 职责 | 关键关系 |
|---|---|---|
| `canvases` | 当前可编辑画布，保存最新节点、边和视口文档 | `user_id -> hidata_common.users` |
| `canvas_revisions` | 不可变历史版本，用于恢复、发布快照和审计 | `canvas_id -> canvases` |
| `canvas_task_links` | 节点与共享 AI 生成任务的关系 | `generation_task_pk -> hidata_ai.generate_tasks` |
| `canvas_asset_links` | 画布/节点与共享用户资产的关系 | `asset_id -> hidata_common.user_assets` |

`nodes` 和 `edges` 继续保存在当前画布的 JSONB 中。无限画布节点种类、节点参数、
插件字段变化快，把每类节点拆成大量稀疏表会增加演进成本。关系数据库负责项目级检索、
所有权、版本、任务和资产追踪。

### 旧版表兼容调整

- `hidata_canvas.canvas` 重命名为 `hidata_canvas.canvases`。
- `workflow_no` 重命名为 `canvas_no`。
- 同步重命名旧的 `canvas_workflows_*` 约束、索引和序列。
- 暂时保留 `cover_url`，新增 `cover_file_id`；完成 OSS URL 到
  `hidata_common.files` 的回填和核验后，另行评审是否删除 `cover_url`。
- 先为现有画布各生成 revision 1，再允许应用写入版本表。
