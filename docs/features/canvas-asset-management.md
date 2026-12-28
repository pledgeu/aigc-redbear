# 画布资产管理与批量上传

参考：LibTV 画布的“资产管理 → 画布 / 资产”入口、个人资产、文件夹、搜索筛选和批量操作。

## 使用

- 画布底部工具栏新增“资产管理”和“批量上传素材”。节点原有的资产选择、替换和提示词引用流程保留。
- “个人资产”支持全库名称搜索、媒体类型、来源、时间/名称排序、网格/列表视图和分页。
- 文件夹、收藏、显示名称和回收站状态存储在后端；刷新或更换设备后仍然可用。
- 多选资产后可批量添加到画布、移动、收藏、移入回收站；每次最多选择 100 项。
- 批量添加按三列排布，根据节点尺寸留出间距，并保存到当前工作流。
- “画布节点”支持搜索和定位。定位后收起面板，以便查看目标节点。
- 支持多文件选择和拖放到面板或画布。新上传先进入资产库，再按需多选添加到画布。
- 上传队列同时最多处理 3 个文件，显示逐文件状态、完成数量、错误原因、失败重试和取消等待项。同批次重复选择同一文件会跳过。
- 收起面板后上传继续；离开画布会中断未完成上传。重试队列保存在当前页面内存中，不提供跨刷新断点续传。
- 支持格式沿用后端约束：JPG/PNG/WebP/GIF ≤ 20 MB，MP4/MOV/WebM ≤ 200 MB，MP3/WAV/OGG/M4A ≤ 50 MB。

## 数据与接口

使用现有 `files.metadata` 保存 `library_name`、`library_folder`、`library_favorite`、`library_archived`；使用 `user_profiles.metadata.canvas_asset_folders` 保存文件夹。无需数据库结构迁移。

- `GET /api/upload/assets`：增加 keyword/source/sort/folder_id/favorite/archived 查询参数，返回大小、尺寸、收藏和分类信息。
- `GET /api/upload/asset-folders` / `POST /api/upload/asset-folders`：查询和创建个人文件夹。
- `PATCH /api/upload/assets/batch`：rename/move/favorite/unfavorite/archive/restore。
- `POST /api/upload/reference`：支持 folder_id，复用现有上传、类型检查和私有文件交付流程。

批量修改在数据库事务内检查全部资产归属，并锁定记录；混入无权访问的 ID 时整批拒绝。回收站不修改文件状态、不删除 OSS 对象、不改变文件 URL，因此已有画布引用继续有效。审阅模式禁止所有修改。

## 验证与上线

本机 Node 24.14.0：公共前端 `vue-tsc -b`、Vite 生产构建、`node --test tests/assetUploadQueue.test.ts`。

本机 Python 环境为仓库 `.venv`（AGENTS.md 中另一台机器的 `.dev/venv` 路径不存在）。后端测试从仓库根目录执行，资产测试使用独立内存 SQLite，不写入业务数据库；覆盖搜索分页、权限、原子性、恢复、分类、显示名称及上传目标校验。同时运行画布服务、项目审阅和生成可靠性回归。

浏览器检查使用本地新后端与公共前端，验证真实资产列表读取、面板布局和多选操作栏。未向真实资产库上传测试素材或执行批量修改。

上线需同时更新公共前端和公共后端；当前已有后端进程需要重启才能加载新增接口。未自动部署到线上。
