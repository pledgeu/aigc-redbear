# 作品广场后端边界

作品广场的发布单位是完整项目，不是单张图片、视频或单条
`user_assets`。支持 `canvas`，后续项目类型通过
相同的适配器接口接入。

## 不可突破的边界

1. 发布请求只接受当前登录用户的项目类型和项目标识。客户端不能提交作者 ID、
   快照正文或文件归属信息。
2. 发布服务必须通过项目适配器执行带 `user_id` 的所有权查询，再在服务端生成快照。
3. 广场回放只读取 `showcase_project_snapshots`，不得调用原项目的详情或更新接口。
4. 快照中的私有文件引用必须转换为资源逻辑键。发布完成前，将资源复制到平台管理的
   快照存储空间。
5. 做同款必须以当前发布快照为输入，在目标用户目录创建全新项目，并为目标用户创建
   新的文件归属记录。禁止复用原作者的 `files.id`、私有 OSS 路径或项目 ID。
6. 原作者后续编辑源项目不会更新已发布快照。再次发布会创建新快照版本，并显式切换
   广场卡片的 `current_snapshot_id`。

## 数据库变更责任

四张作品广场表由项目负责人审核并手动创建。Django 模型均设置为
`managed = False`，后端启动、测试和 Django 管理命令不会自动创建、修改或删除这些表。

## 分阶段实现

- 第一阶段：领域模型、接口契约、适配器边界和契约测试。
- 第二阶段：我的项目列表、服务端快照发布、广场列表和详情。
- 第三阶段：只读回放、资源物化和跨用户做同款。
- 第四阶段：审核、幂等恢复、限流、审计和全链路安全回归。

## 第二阶段接口

- `GET /api/showcase/source-projects`：分页列出当前用户可以发布的项目。
- `POST /api/showcase/projects`：按项目类型和源项目标识生成服务端快照。
- `GET /api/showcase/projects`：分页读取已经完成安全发布的广场卡片。
- `GET /api/showcase/projects/{public_id}`：读取广场项目卡片详情。

包含媒体资源的新快照在第二阶段保持 `pending`，资源复制完成前不会进入公开查询。
没有外部资源的项目可以直接进入 `published`。

## 第三阶段接口与资源流程

- `POST /api/showcase/projects`：快照提交成功后同步固化资源；只有全部资源复制成功才
  切换为 `published`。
- `POST /api/showcase/projects/{public_id}/finalize`：仅发布者可重试处于 pending 的
  快照资源固化，不重新读取或覆盖甲时间快照。
- `GET /api/showcase/projects/{public_id}/replay`：返回不可变快照、资源逻辑键与短时
  OSS 访问地址，并明确返回 `readonly=true`。
- `POST /api/showcase/projects/{public_id}/remix`：按幂等键创建做同款任务，把快照资源
  再复制到当前用户的 OSS 目录和 `files` 归属下，再创建画布项目。

资源固化只接受能够由发布者自己的有效 `files` 记录解析出的 OSS 对象。任意外链、
其他用户文件 ID、本地临时文件和不受管理的路径都会被拒绝。快照资源使用
`hidata_ai/showcase/snapshots/{snapshot_id}/...` 平台目录；做同款不会把该目录直接
写入 B 的项目，而是生成 B 自己的 `/api/upload/content/{new_file_id}` 引用。

上线这些接口前，项目负责人仍需先手动执行并核验四张作品广场表的 SQL。后端没有
迁移或自动建表逻辑。

## 第四阶段上线保护

- `GET /api/showcase/admin/projects`：管理员查看全部状态的作品项目。
- `POST /api/showcase/admin/projects/{public_id}/moderate`：执行通过、拒绝、下架、
  推荐和取消推荐。仅有效的 `admin`、`super_admin` 用户可以调用。
- `POST /api/showcase/admin/recovery/stale-remixes`：把超过 15 分钟仍处于
  `processing` 的做同款记录标记为可安全重试的 `failed`。

审核操作同时写入服务日志以及 `showcase_projects.metadata.moderation_audit`，最多保留
最近 50 条，不需要增加审计表。被拒绝或下架的项目不能靠作者重新提交相同项目直接
恢复公开；资源重新固化后保持 `review_pending`，必须由管理员通过审核。

发布、资源固化重试和做同款使用 Redis 用户级原子限流。Redis 不可用时，这些有资源
复制副作用的操作返回 503；回放仍可用，但暂时不累计浏览量。浏览量按用户和作品在
6 小时窗口去重，做同款次数只在幂等任务首次成功时增加。

## 数据库建表后的只读核验

服务器配置好 `applications/hidata_backend/hidata_common_backend/.env` 后运行：

```powershell
python applications/hidata_backend/hidata_common_backend/scripts/verify_showcase_schema.py `
  --database hidata_v4_migration
```

脚本显式开启 PostgreSQL `READ ONLY` 事务，只读取 `information_schema`、`pg_indexes`
和触发器元数据，不读取作品业务行，也不执行插入、更新或删除。输出
`RESULT: compatible` 表示四张表的字段、唯一约束和外键符合后端契约；不可变快照触发器
缺失会输出警告。
