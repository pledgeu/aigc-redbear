# 管理后台后端实现开发计划

> 目标：把 `hidata_manage_frontend`（端口 5174，base `/admin/`）当前「mock 数据 + 空态占位」的管理页面，**从数据面到写操作**逐步落地为真实后端接口。
> 前置成果：`docs/admin-development-plan.md`（前端框架 + 交互）、`docs/admin-api.md`（接口契约，标 ⏳ 未实现）。本文档聚焦**后端实现 + 前端切真**。
>
> 版本：v1（草案，待评审）

---

## 0. 背景与现状（普查结论）

管理端后端 `hidata_manage_backend`（端口 8002，`FastAPI + Django ORM`）目前**仅实现了日志类接口**：

- `/api/admin/auth/me`、`/api/admin/logs/{health,tasks,summary,users}`
- `/api/admin/logs/tasks/{task_id}`、`/api/admin/logs/media/{file_id}`

其余管理接口（用户 / 内容 / AI 模型 / 服务商 / 套餐 / 积分 / 订单 / 系统配置 / 操作记录）**均未实现**。前端 `src/api/admin.ts` 对未实现列表接口以「请求 404 → 回退本地 mock」的方式展示（`withMock` + `MOCK_*`），写操作按钮统一弹 toast「接口待后端实现」。

### 前端 ↔ 数据来源现状矩阵

| 前端路由 | 页面 | 当前数据 | 当前写操作 |
|---|---|---|---|
| `/users` | 用户管理 | **mock**（`MOCK_USERS`） | ❌ 全部 toast |
| `/content/:type` | 内容管理 | ✅ 复用日志接口（前端过滤） | ❌ 删除 toast |
| `/ai/models` | 模型管理 | ✅ 复用 `/api/ai/models`（只读、仅启用中） | ❌ 新增/编辑/删除 toast |
| `/ai/providers` | 服务商管理 | ✅ 复用 `/api/ai/providers`（只读） | ❌ 新增/编辑/删除 toast |
| `/ai/calls` | 调用记录 | ✅ 复用日志接口 | 只读（无操作） |
| `/biz/plans` | 套餐 | **mock**（`MOCK_PLANS`） | ❌ 全 toast |
| `/biz/points` | 积分 | **mock**（`MOCK_POINTS`） | ❌ toast；mock 下 keyword 不生效 |
| `/biz/orders` | 订单 | **mock**（`MOCK_ORDERS`） | ❌ 退款 toast |
| `/system/config` | 系统配置 | **mock**（`MOCK_CONFIGS`） | ❌ toast（`saveAdminConfig` 已写但未接线） |
| `/system/logs` | 日志 | ✅ 已实现 | — |
| `/system/operations` | 操作记录 | **mock**（`MOCK_OPERATIONS`） | 只读 |

### 已备好的积木（不需要新建）
- 数据模型齐全：`User`（`status`）、`AiProvider`/`AiModel`（`status`）、`Plan`/`Order`/`PointTransaction`/`UserPointAccount`、`SystemConfig`、`OperationLog`。
- 鉴权完备：`require_admin`（白名单 + 二次密码 428），`OperationLog` 审计表已定义。
- 前端 API 层 & 空态回退机制完备：`adminFetch`、`unwrap`/`unwrapMain`、`useAdminList`、`notFoundError`、`withMock`。

---

## 1. 范围与优先级

### P0 —— 纯列表 + 基础写操作（数据面已具备，收益最大）
1. 用户管理：列表 / 封号解封（`User.status` 已支持，登录已按 status 拦截）
2. 系统配置：list / save（`SystemConfig` 表已存在，`SystemMapper` 有单键读）
3. 套餐管理：CRUD（`Plan` 表已存在）

### P1 —— 管理端写操作缺失较多，涉及跨用户视角
4. 积分管理：管理端全量流水 + 管理员调整积分（含余额原子更新）
5. 订单管理：管理端列表 + 退款（含幂等、支付流水状态）
6. 操作记录：写入层（审计落库）+ 分页查询接口

### P2 —— 依赖主后端已有只读接口之上的管理写能力
7. AI 模型管理：新增 / 编辑 / 禁用启用 / 删除（`AiModel.status` 已具备）
8. AI 服务商管理：新增 / 编辑 / 删除（`AiProvider.status` 已具备）
9. 内容管理：删除 / 上·下架（可选，当前已通过日志接口展示；建议后置）

---

## 2. 统一约定（实现所有接口时必须遵守）

- **接口前缀**：一律 `/api/admin`，落在 `hidata_manage_backend`（8002）。复用主后端（8001）已有只读接口时仍走 `/api/`。
- **鉴权**：管理端写/读用 `require_admin`；对应的 `OperationLog` 审计写入必须可与操作同一事务提交或同请求完成。
- **响应包裹**：沿用 `{ code, success, message, data }`（`schema.py` 的 `success_response` / `error_response`），业务错误用 `BusinessException`。
- **分页**：`offset`（从 0）、`limit`（默认 50 ≤200）、`keyword`，返回 `{ items, total }`。
- **状态字段语义**：`status` 统一 `1`=正常/启用，`2`=禁用，`3`=删除/归档；**前端 `disabled` 由后端按 `status != 1` 映射输出**，不在前端推断。
- **时间**：统一返回 ISO 8601（含 `+08:00`），与 `docs/admin-api.md` 示例一致。
- **审计（OperationLog）**：新增一个公共写入函数（如 `AdminAudit.record(admin, action, resource_type, resource_id, request, **kw)`），在所有管理端写接口落库；`action` 命名沿用现有 `user.enable`、`order.refund`、`points.adjust`、`config.update`、`plan.disable` 等风格。
- **前端切真**：API 层移除对应 `withMock` 回退与 `MOCK_*`、`paginate` 对 mock 的限制；`SystemConfig.onSave` 接线到已存在的 `saveAdminConfig`；写操作按钮改为「提交 → 处理成功/失败」而不是 toast 占位。

---

## 3. 分步实施

每步都以「后端实现 → 前端切真 → 验证 → 审计」为闭合单元，独立可合入、可回滚。

### Step 1 — 公共能力：审计写入层 + 管理端分页工具

**做什么**
- 新增 `applications/hidata_manage_backend/src/admin_audit.py`：`AdminAudit.record(...)`，写入 `OperationLog`（`user`、`username`、`action`、`resource_type`、`resource_id`、`description`、`request_method`、`request_path`、`ip_address`、`user_agent`、`status`、`metadata`），并供后续各写接口复用。
- 新增 `applications/hidata_manage_backend/src/admin_page.py`：统一 `page_query(queryset, offset, limit, keyword_field=None, keyword=...)`，返回 `{ items, total }`，封装 `count` + 切片，避免各接口重复。

**文件**
- 新增：`applications/hidata_manage_backend/src/admin_audit.py`、`applications/hidata_manage_backend/src/admin_page.py`
- 修改：`applications/hidata_manage_backend/src/main.py`（注册 Step 2 相关路由时再依赖）

**验收**
- 单元测试：`AdminAudit.record` 成功落库一条 `OperationLog`；`page_query` 在空/满/跨页场景分页与总数正确。
- 命令：`.dev/venv/bin/pytest applications/hidata_manage_backend/tests/`（沿用 `test_log_service.py` 的 `setup_django` 方式）。

---

### Step 2 — 用户管理（P0）

**后端接口**（`applications/hidata_manage_backend/src/main.py` 新增）
- `GET /api/admin/users`：`keyword` 对 `account/username/email`（Join `UserProfile`）模糊；`points_balance` 来自 `UserPointAccount.balance`；`disabled = status != 1`。
- `PATCH /api/admin/users/{user_id}/toggle`：`status` 1↔2；同时失效该用户全部 `AuthSession`（参考 logout-all 批量撤销逻辑）。
- `POST /api/admin/users/invite`：创建 `User` + `UserProfile`（可选初始积分创建 `UserPointAccount`）。

**前端切真**（`src/api/admin.ts` + `UserManage.vue`）
- `fetchAdminUsers` 移除 `withMock/MOCK_USERS`，直接请求 `/api/admin/users`。
- `onToggle` 改为真实调用 `toggle`（成功后刷新并提示）；`onInvite` 打开邀请表单（或保留「后续排期」暂不接表单，见 7.范围取舍）。

**验收**
- 后端：列表 mock 消失 → 返回真实 User；封号后该账号立即无法登录；接口均写 `OperationLog`。
- 前端：`/users` 展示真实数据，「禁用/启用」不再 toast、可生效并持久化。
- 命令：pytest 新增 `test_users_admin.py`；前端 `vue-tsc/build` 通过。

---

### Step 3 — 系统配置（P0）

**后端接口**
- `GET /api/admin/system/configs`：`SystemConfig` 全量（含描述）。
- `PUT /api/admin/system/configs`：Body `{ key, value }`，按 key 更新/新增（`upsert`）；写审计。

**前端切真**（`SystemConfig.vue`）
- 复用 `fetchAdminConfigs`（去掉会 404 回退的 `withMock`），`onSave` 接线到 `saveAdminConfig`（已存在但从未调用），逐条或批量 PUT 后刷新；成功 toast，失败展示后端 message。

**验收**
- 后端：list/save 读写真实库；`item.save` 后可读回。
- 前端：保存按钮不再 toast，能真实写库并刷新显示。
- 命令：pytest `test_system_config.py`；前端 build 通过。

---

### Step 4 — 套餐管理（P0）

**后端接口**（`Plan` 表已存在）
- `GET /api/admin/billing/plans`
- `POST /api/admin/billing/plans`（新建）
- `PUT /api/admin/billing/plans/{plan_code}`（编辑）
- `DELETE /api/admin/billing/plans/{plan_code}`（置 `status=3` 逻辑删除；若已有订阅引用则拦截）

**前端切真**（`PlanManage.vue`）
- `fetchAdminPlans` 移除 mock；新增/编辑表单（对话框）、删除二次确认；成功刷新。

**验收**
- 后端：CRUD 全链路；删除被订阅引用的套餐返回业务错误。
- 前端：`/biz/plans` 增删改真实生效。
- 命令：pytest `test_billing_plans.py`；前端 build。

---

### Step 5 — 积分管理（P1）

**后端接口**
- `GET /api/admin/billing/point-transactions`：管理端**全量**流水（现有 `/hidata_backend_billing/...` 仅用户自助本人视角，不可复用）。
- `POST /api/admin/billing/point-transactions/adjust`：Body `{ account, change_amount, reason }`；事务内 `select_for_update` 锁定 `UserPointAccount` → 更新 `balance` → 记 `PointTransaction`（`transaction_type='admin_adjust'`）→ 审计。

**前端切真**（`PointsManage.vue`）
- `fetchAdminPoints` 移除 mock；`onAdjust` 弹表单（账号/数额/原因），mock 下 keyword 失效的问题随真实接口自行消除。

**验收**
- 后端：调整后余额原子一致；流水全量可分页。
- 前端：`/biz/points` 展示真实流水，「手动调整积分」真实落账。
- 命令：pytest `test_points_admin.py`；前端 build。

---

### Step 6 — 订单管理（P1）

**后端接口**
- `GET /api/admin/billing/orders`：管理端全量订单分页（`keyword=order_no/account`）。
- `POST /api/admin/billing/orders/{order_no}/refund`：退款（幂等：已退款返回当前状态；事务内锁订单）；成功后若订单含 `grant_points` 需回滚对应积分（沿用既有发放逻辑），并审计。

**前端切真**（`OrderManage.vue`）
- `fetchAdminOrders` 移除 mock；`onRefund` 弹确认后真实调用，成功后刷新并显示新状态。

**验收**
- 后端：退款幂等、状态机正确（pending/paid→refunded），积分回滚一致。
- 前端：`/biz/orders` 真实列表，「退款」真实生效。
- 命令：pytest `test_orders_admin.py`；前端 build。

---

### Step 7 — 操作记录（P1）

**后端接口**
- `GET /api/admin/system/operations`：`OperationLog` 分页（`keyword=action/account/resource`）。
- 依赖 Step 1 的 `AdminAudit.record` 写入（此步让现有管理写操作产生真实审计数据）。

**前端切真**（`OperationLogs.vue`）
- `fetchAdminOperations` 移除 mock，接真实接口。

**验收**
- 后端：在用户管理/配置等接口操作后，操作记录页能查到对应审计条目。
- 前端：`/system/operations` 展示真实操作日志。
- 命令：pytest `test_operations.py`；前端 build。

---

### Step 8 — AI 模型 / 服务商管理（P2）

**后端接口**（主后端 `ai_controller.py`，用 `require_admin` 管理权限或在 manage_backend 内自建管理只读+写接口；建议新增管理端口径）
- 模型：`GET`（含禁用）`/api/admin/aimodels`，`POST`/`PUT`/`DELETE`/`PATCH ./{code}/toggle`。
- 服务商：`GET`/`POST`/`PUT`/`DELETE /api/admin/aiproviders`。
- 写操作同步 `OperationLog`。

**前端切真**（`AiModels.vue` / `AiProviders.vue`）
- 列表改为管理端口径（显示真实 `enabled` 状态，不再写死「启用」）；新增/编辑/删除表单真实提交。

**验收**
- 后端：CRUD 与启用状态真实变更；前端状态列反映真实 `disabled`。
- 命令：pytest；前端 build。

---

### Step 9 — 内容管理：删除 / 上·下架（P2，可选/后置）

- 复用日志接口展示列表；实现 `DELETE /api/admin/content/{content_id}` 与 `PATCH .../visibility`（`GenerateTask` 相关隐藏字段或走「隐藏=逻辑」），前端 `onRemove` 接线。

**验收**：删除/可见性切换真实生效。
**取舍**：若 `GenerateTask` 无可见性字段，则先行跳过、仅保留删除；由评审确认。

---

## 4. 前端收尾（贯穿各步）

- 移除 `src/api/admin.ts` 中对已实现接口的 `withMock(...)` 与 `MOCK_*`、`paginate`（仅保留还在 mock 的接口使用）。
- 写操作统一：按钮不再 `show('warn', ...)`, 改为执行真实请求 + 成功/失败 toast（沿用 `useAdminToast`，失败展示后端 `message`）。
- 兜底：任何仍后端缺失的接口继续走 `notFoundError` → 空态（不报错），保证增量合入。

---

## 5. 验证与回归

- 每条接口新增 `applications/hidata_manage_backend/tests/test_*.py`（沿用 `test_log_service.py` 的 `setup_django + unittest` 风格，不连真实外部支付）。
- 后端 pytest（仓库根执行；按所在 OS 选择路径）：
  - Unix / macOS：`.dev/venv/bin/pytest applications/hidata_manage_backend/tests/`（见 `docs/AGENTS.md`，仓库根另有 `.dev/venv` 时用此写法）。
  - Windows（本机 F:\hidata-ai-cjk）：若已建本地 venv，则 `.dev\venv\Scripts\python.exe -m pytest applications/hidata_manage_backend/tests/`；**当前本机未配置 venv / 无 pytest**，需先 `.dev` 下建虚拟环境装 `requirements.txt` 与 `pytest` 后方可跑单测（详见第 6 节注意 7）。
- 前端：`hidata_manage_frontend` 目录下 `npm run build`（`vue-tsc -b && vite build`）；不合并要求不同 cwd 的校验。
- 手工：启动 8001 + 8002 + 5174，逐页确认 mock 徽标消失、列表/写操作走真实库。

---

## 6. 风险与注意

1. **跨后端写法**：manage_backend（FastAPI 薄层）复用 Django ORM；写操作务必事务化（`transaction.atomic`）、余额类用 `select_for_update` 防并发。
2. **权限边界**：`/api/ai/models`（主后端）是普通用户只读接口，管理 CRUD 不能加在会暴露给普通用户的路由上；新增管理端前缀 `/api/admin/aimodels` 更安全。
3. **积分/退款一致性**：调整积分、订单退款涉及余额与支付状态，必须幂等 + 事务，避免重复扣/退回。
4. **审计完整性**：OperationLog 写入应尽量与管理操作同事务或同请求，避免「有操作无审计」。
5. **时间时区**：统一上海时区 ISO 输出与前端显示一致，避免 `SystemConfig` 等 `updated_at` 串位。
6. **mock 残留**：切真后记得清理对应 `MOCK_*` 与 `withMock`，避免误读残留数据。
7. **本机测试环境**：本机（Windows，`F:\hidata-ai-cjk`）尚无 `.dev` 虚拟环境、也无全局 `pytest`。跑后端单测前，先 `python -m venv .dev\venv` 并安装 `applications/hidata_manage_backend/requirements.txt` 与 `pytest`；测试是否能连 DB 取决于本地是否已配 Django/数据库（`setup_django` 依赖）。若本机无法起完整栈，至少保证每步的「前端 `vue-tsc` + `vite build`」通过，作为最低验收。

---

## 7. 范围取舍（需评审确认）

- **邀请用户**：数据面（建号+初始积分）可在此实现，但完整邀请流程（邮件/链接）建议另立需求，本期可只实现建号接口、前端暂不接表单或接「手动建号」。
- **内容上·下架**：是否引入 `GenerateTask` 可见性字段须评审；否则只做删除。
- **AI 模型/服务商**：涉及主后端 schema/校验（`pricing_config`、`default_params` 等），为多配置项表单，属最后期、高风险，建议独立排期。

---

## 产出一览

- 后端新增/改造：`applications/hidata_manage_backend/src/`（`admin_audit.py`、`admin_page.py`、`main.py` 路由）、必要时扩展 `applications/hidata_backend/hidata_common_backend/src/mapper/*`。
- 前端改造：`applications/hidata_manage_frontend/src/api/admin.ts`、各 `views/*.vue`。
- 测试：`applications/hidata_manage_backend/tests/` + 前端 build。
- 文档：更新 `docs/admin-api.md` 状态（⏳ → ✅ 逐条推进）。
