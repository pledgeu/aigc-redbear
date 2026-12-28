# 管理后台 API 接口文档

> 用途：管理后台（`hidata_manage_frontend`，base `/admin/`，端口 5174）各功能页所依赖的后端接口契约。
>
> 实现状态标注（本次后端普查结论，详见文末「状态一览」）：
> - ✅ **已实现** = 后端已有完整体实现，前端可直接调用/复用，能跑通。
> - ⏳ **未实现** = 后端缺失该接口（数据模型可能已存在但无接口，或无任何相关接口）。前端目前对其显示「接口待后端实现」空态。
>
> 约定：
> - 所有接口前缀 `/api/admin`，部署在管理后台后端（`hidata_manage_backend`，8002）。
> - 鉴权：管理端沿用 `require_admin`（HttpOnly Cookie 会话 + 管理员白名单 + 可选二次密码）；主后端业务接口为 `get_current_user_id`（普通登录用户自助视角）。
> - 分页参数：`offset`（从 0 开始）、`limit`（默认 50，最大 200）、`keyword`（搜索关键字）。
> - 统一响应包裹：`{ "code": 200, "success": true, "message": "ok", "data": <业务数据> }`；业务错误 `success=false` + `code`。
> - 常见错误码：`401` 未登录、`403` 无权访问、`428` 需管理员二次验证、`404` 接口/资源不存在。

---

## 1. 用户管理

> 后端现状（实测）：`User` 表已有 `status` 字段（`1` 正常 / `2` 禁用 / `3` 删除）；登录接口会在 `status=2` 时拒绝登录并返回「账号已被禁用」(403)。**即封号的『数据面 + 登录拦截』已具备**，但缺少管理端改 `status` 的接口与用户列表接口。

### 1.1 用户列表 ⏳ 未实现
- `GET /api/admin/users`
- Query：`offset`、`limit`、`keyword`（账号/昵称/邮箱模糊）
- Data 示例：
```json
{
  "items": [
    {
      "id": 1,
      "account": "hms_boss",
      "username": "老板",
      "email": "boss@example.com",
      "role": "user",
      "points_balance": 1200,
      "disabled": false,
      "created_at": "2026-08-01T10:00:00+08:00",
      "last_login_at": "2026-08-18T15:00:00+08:00"
    }
  ],
  "total": 1
}
```
- 注：`disabled` 建议由后端按 `status != 1` 映射输出。

### 1.2 封号 / 解封 ⏳ 未实现
- `PATCH /api/admin/users/{user_id}/toggle`
- Body：`{}`（后端将 `status` 在 1↔2 之间切换，返回 `{ "disabled": true }`）
- 实现要点：改 `User.status`，并失效该用户所有 `AuthSession`（可参考 logout-all 的批量撤销逻辑），使其立即下线。
- `DELETE /api/admin/users/{user_id}`（可选：置 `status=3` 逻辑删除）

### 1.3 邀请用户 ⏳ 未实现
- `POST /api/admin/users/invite`
- Body：`{ "account": "string", "email": "string", "role": "user", "initial_points": 0 }`

### 1.4 修改用户密码 ✅ 已实现
- `PATCH /api/admin/users/{user_id}/password`
- Body：`{ "new_password": "StrongPass!2026" }`
- 不接收、不校验用户原密码；新密码必须为 8–128 位，且同时包含大写字母、小写字母、数字和特殊符号。
- 密码只会以 Argon2id 哈希写入；成功后立即撤销该用户的全部现有会话。旧的 SHA-256 哈希不再支持登录验证。

---

## 2. 内容管理

> **实现说明（本次调整）**：前端内容管理不再依赖未实现的 `/api/admin/content/{type}`，而是**复用已实现的日志接口 `/api/admin/logs/tasks` + 前端按 `task_type` 精确分档**（图片/视频/音频/文本）。任务列表会返回受管理员鉴权保护的原始媒体与缩略图地址。

### 2.1 内容列表 ⏳ 未实现（前端已改复用日志接口）
- 建议接口：`GET /api/admin/content/{type}`（`type ∈ {image|video|audio|text}`）
- 现状：后端无此接口。**前端 `ContentManage.vue` 当前改用已实现的 `GET /api/admin/logs/tasks`**（带 `keyword=类型词` 粗过滤 + 前端白名单精确分档），分页为前端内的近似分页。

### 2.2 删除内容 ✅ 已实现
- `DELETE /api/admin/content/{task_id}`：成功任务软删关联作品；失败、取消或错误任务直接删除无结果的任务记录，积分流水继续保留。

### 2.3 上/下架 ✅ 已实现
- `PATCH /api/admin/content/{task_id}/visibility`

---

## 3. AI 服务

> 后端现状（实测）：主后端仅提供**只读、且强制只返回启用中数据**的接口（`ai_mapper.py` 全部 `.filter(status=1)`），基于普通用户鉴权。模型 42 个、服务商 10 个均为启用状态，**无任何管理端写接口**（新增/编辑/禁用启用均缺失）。

### 3.1 模型管理 ✅ 已接入（只读，复用）
- 前端「模型管理」已**接入**已实现接口 `GET /api/ai/models`（分页查启用中模型）。
  - Query：`offset`、`limit`（前端传入）；后端另支持 `model_type`、`provider_code`、`input_type`、`output_type`。
  - 返回：`items[]`（`code`、`name`、`model_type`、`input_types`、`output_types`、`pricing_config`、`provider{code,name,...}`）、`total`。
- ⏳ **未实现**（管理操作，前端按钮仍为占位提示）：模型**新增 / 编辑 / 禁用启用 / 删除**，以及『含禁用模型』的管理端列表。

### 3.2 服务商管理 ✅ 已接入（只读，复用）
- 前端「服务商管理」已**接入**已实现接口 `GET /api/ai/providers`。
  - 返回：`[{ id, code, name, provider_type }]`。
- ⏳ **未实现**（管理操作，前端按钮仍为占位提示）：服务商**新增 / 编辑 / 删除**。

### 3.3 调用记录（模型消费） ✅ 已接入（复用）
- 前端「调用记录」已**接入**已实现接口 `GET /api/admin/logs/tasks`（`require_admin`）。
- 展示每任务：`id`、`account`、`task_type`、`model`、`cost_point`、`submitted_time`、`status`。

---

## 4. 商业

### 4.1 套餐管理 ⏳ 未实现
- `GET /api/admin/billing/plans` / `POST /api/admin/billing/plans` / `PUT /api/admin/billing/plans/{plan_code}` / `DELETE /api/admin/billing/plans/{plan_code}`
- 后端现状：无套餐管理层接口；主后端仅有用户视角的订阅能力（`/hidata_backend_billing/subscription`），无套餐 CRUD。

### 4.2 积分管理 ✅ 已实现（管理端）
- `GET /api/admin/billing/point-transactions`（全量流水）/ `POST /api/admin/billing/point-transactions/adjust`
- 积分流水列表同时返回 `summary: { total_consumed, keyword }`。`total_consumed` 为相同账号关键词模糊筛选范围内，全部历史成功生成任务的 `cost_point` 合计，不受 `offset` / `limit` 影响；不含失败退款、处理中冻结及管理员手动扣减，无消耗返回 `0`。关键词为空统计全部账号，匹配多个账号时返回这些账号的合计。
- 管理端接口由 `manage_backend` 提供并校验管理员身份；`/hidata_backend_billing/point-transactions` 仍为用户自助视角，只看本人流水。

### 4.3 订单管理 ⏳ 未实现（管理端）
- `GET /api/admin/billing/orders` / `POST /api/admin/billing/orders/{order_no}/refund`
- 后端现状：`/hidata_backend_orders/orders/*` 为**用户自助视角**，非全量、非管理端；无管理员退款接口。

---

## 5. 系统

### 5.1 系统配置 ⏳ 未实现
- `GET /api/admin/system/configs` / `PUT /api/admin/system/configs`
- 后端现状：`SystemConfig` 表存在，`SystemMapper` 仅有单键只读（`get_active_config_by_key`），**无管理端 list/save 接口**。

### 5.2 系统日志 ✅ 已实现
- 现有 `GET /api/admin/logs/health`、`/api/admin/logs/tasks`、`/api/admin/logs/users`、`/api/admin/logs/summary`、`/api/admin/logs/tasks/{task_id}`、`/api/admin/logs/media/{file_id}` 已由 `hidata_manage_backend`（log_service）完整实现，前端「系统→日志」页可直接使用。

### 5.3 操作记录（管理端审计） ⏳ 未实现
- `GET /api/admin/system/operations`
- 后端现状：**`OperationLog` 表已定义**（含 `action`、`resource_type`、`request_method`、`request_path`、`ip_address`、`status`、`description` 等），但：
  1. **没有 AOP/中间件写入**——实测表中仅 5 条，且全部来自迁移脚本（`migrate_*`），无一来自管理端操作；
  2. **没有查询接口**。
- 实现建议：新增一个写入层（管理端操作在写接口中落审计），并提供分页查询接口。

---

## 6. 实现状态一览

| 功能 | 接口 | 状态 |
|---|---|---|
| 用户管理 | `GET /api/admin/users` | ⏳ 未实现 |
| 用户管理 | `PATCH /api/admin/users/{id}/toggle`（封/解） | ⏳ 未实现（数据面 & 登录拦截已具备） |
| 用户管理 | `PATCH /api/admin/users/{id}/password` | ✅ 已实现 |
| 内容管理 | `GET /api/admin/content/{type}` | ⏳ 未实现（前端已改复用日志接口） |
| 内容管理 | `DELETE/PATCH .../content/{task_id}` | ✅ 已实现 |
| AI 模型 | `GET /api/ai/models`(只读) | ✅ 已接入（仅启用中） |
| AI 模型 | 新增 / 编辑 / 禁用启用 / 删除 | ⏳ 未实现 |
| AI 服务商 | `GET /api/ai/providers`(只读) | ✅ 已接入 |
| AI 服务商 | 新增 / 编辑 / 删除 | ⏳ 未实现 |
| 调用记录 | `GET /api/admin/logs/tasks`(复用) | ✅ 已接入（有管理端鉴权） |
| 套餐 | CRUD | ⏳ 未实现 |
| 积分 | 管理端流水/调整 | ⏳ 未实现（现有为用户自助视角） |
| 订单 | 管理端列表/退款 | ⏳ 未实现（现有为用户自助视角） |
| 系统配置 | list / save | ⏳ 未实现（表已存在） |
| 系统日志 | `/api/admin/logs/*` | ✅ 已实现 |
| 操作记录 | `GET /api/admin/system/operations` | ⏳ 未实现（`OperationLog` 表已存在，无写入无查询） |

### 附：前端页面 ↔ 数据来源
| 前端路由 | 页面 | 数据来源 |
|---|---|---|
| `/users` | 用户管理 | 待后端 1.1/1.2/1.3（当前空态） |
| `/content/:type` | 内容管理 | **已复用** `GET /api/admin/logs/tasks` + 前端分类 |
| `/ai/models` | 模型管理 | **已接入** `GET /api/ai/models`（只读）；管理操作待后端 |
| `/ai/providers` | 服务商管理 | **已接入** `GET /api/ai/providers`（只读）；管理操作待后端 |
| `/ai/calls` | 调用记录 | **已接入** `GET /api/admin/logs/tasks` |
| `/biz/plans` | 套餐 | 待后端（当前空态） |
| `/biz/points` | 积分 | 待后端管理端（当前空态） |
| `/biz/orders` | 订单 | 待后端管理端（当前空态） |
| `/system/config` | 系统配置 | 待后端（当前空态） |
| `/system/logs` | 日志 | **已实现** `/api/admin/logs/*` |
| `/system/operations` | 操作记录 | 待后端（当前空态） |
