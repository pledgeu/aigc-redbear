# 应用结构

采用三个前端、三个业务后端与独立 AIEND 结构。各域目录与启动入口见 [根 README](../README.md)。

前端共享包为 `hidata_frontend/packages/frontend-sdk`，不得恢复仓库根 packages 或跨应用导入页面。Python 从仓库根使用 `applications.*` 导入；生成统一进入 common 报价/任务/计费接口，AIEND 通过模型注册表选择供应商。画布维护独立的模型、schema 与服务边界。

数据库结构与手工迁移资料位于 `lab/postgresql`。

## 分域依赖

| 改动位置 | 依赖方向 |
| --- | --- |
| 画布 | 通过客户端访问 Common。画布自行判定并读取故事规划节点，报价和结算由 Common 负责。画布入口可在不加载 Common 实现的情况下启动 |
| 跨服务协议和日志 | 项目审阅的请求、路径及签名放在 [shared/project_review.py](hidata_backend/shared/project_review.py)。请求上下文、出站跟踪和脱敏由 [shared/observability](shared/observability) 维护。共享代码不导入业务实现 |
| 主站 | 页面组合功能。创作首页和支付页共用的请求、套餐和积分展示放在 [entities/payment](hidata_frontend/hidata_common_frontend/src/entities/payment)，功能层不从页面取代码 |

从仓库根运行 `.dev/venv/bin/python scripts/check_architecture.py` 检查依赖。作品广场读取画布模型、故事规划计价调用画布服务的具体入口见脚本中的 `BRIDGE_IMPORTS`。新增同类需求应优先复用这些入口。
