# 管理后台开发计划（Admin Console）

> 目标：把管理后台（hidata_manage_frontend，端口 5174，base `/admin/`）从当前「仅有任务日志」扩展为覆盖完整功能树的控制台。
>
> 约定：很多后端管理接口尚未实现，本期**只做前端交互 + 生成接口文档**，后端按文档后续补齐。前端对未实现接口展示统一「接口待后端实现」空态，不报错。

## 1. 功能树 vs 现状（差距分析）

前端现状：仅 `AdminLogs.vue`（任务日志），无 vue-router，侧边栏「用户管理 / 系统配置」为 disabled。
后端现状（8002）：仅日志类接口 `/api/admin/{auth/logs}/*`，鉴权 `require_admin`（白名单 + 二次密码）。
主后端（8001）：已有 135 个接口与 8 个数据模型，但多为用户视角只读接口，缺管理增删改。

| 一级 | 子项 | 现状 | 处置 |
|---|---|---|---|
| 用户管理 | 用户管理 | 数据模型有；缺 ADMIN 接口 | 前端交互 + 接口文档 |
| 内容管理 | 图片/视频/音频/文本生成 | 数据在 `GenerateTask`；现仅日志列表 | 前端交互 + 接口文档 |
| AI 服务 | 模型管理 | `/api/ai/models` 仅 GET | 前端交互 + 接口文档 |
| AI 服务 | 服务商管理 | `/api/ai/providers` 仅 GET | 前端交互 + 接口文档 |
| AI 服务 | 调用记录 | `GenerateTask`/日志有数据；无统计接口 | 前端交互 + 接口文档 |
| 商业 | 套餐 | 无 ADMIN 接口 | 前端交互 + 接口文档 |
| 商业 | 积分 | `/api/billing/*` 用户只读 | 前端交互 + 接口文档 |
| 商业 | 订单 | `/api/orders/*` 用户只读 | 前端交互 + 接口文档 |
| 系统 | 系统配置 | 无 | 前端交互 + 接口文档 |
| 系统 | 日志 | ✅ 已有完整实现 | 保留，不新建接口 |
| 系统 | 操作记录 | 无 | 前端交互 + 接口文档 |

结论：仅「系统→日志」已有后端，其余全部需要「前端交互 + 接口文档」。

## 2. 前端改造方案（hidata_manage_frontend）

- 引入 `vue-router`（v5，与主前端一致），`base: '/admin/'`；`App.vue` 改为布局 + `<router-view>`。
- 菜单树对齐功能树；未实现接口的页面统一「接口待后端实现」空态占位。
- 复用 `adminFetch`（401→登录页、403→无权访问、428→二次验证）作为统一请求层。

### 目录结构（规划）
```
src/
  main.ts                 # 挂载 router
  App.vue                 # <router-view>
  layout/AdminLayout.vue  # 侧边菜单 + 内容区
  router/index.ts         # 路由表
  services/adminAuth.ts   # 已有，保留
  api/                    # 各功能页 API 模块（adminFetch）
  components/             # 通用 DataTable / EmptyPlaceholder / PageHeader
  views/
    AdminLogs.vue         # 系统→日志（现有，保留）
    UserList.vue
    ContentManage.vue     # 内容管理（类型参数复用一份）
    AiModels.vue
    AiProviders.vue
    AiCallRecords.vue
    PlanList.vue          # 套餐
    Points.vue            # 积分
    OrderList.vue         # 订单
    SystemConfig.vue
    OperationLogs.vue
```

### 路由表（base: '/admin/'）
| 路径 | 页面 | 功能树位置 |
|---|---|---|
| `/` （redirect `/users`） | — | — |
| `/users` | UserList | 用户管理 |
| `/content/:type` | ContentManage | 内容管理（image/video/audio/text） |
| `/ai/models` | AiModels | AI 服务·模型管理 |
| `/ai/providers` | AiProviders | AI 服务·服务商管理 |
| `/ai/calls` | AiCallRecords | AI 服务·调用记录 |
| `/biz/plans` | PlanList | 商业·套餐 |
| `/biz/points` | Points | 商业·积分 |
| `/biz/orders` | OrderList | 商业·订单 |
| `/system/config` | SystemConfig | 系统·系统配置 |
| `/system/logs` | AdminLogs | 系统·日志（已有） |
| `/system/operations` | OperationLogs | 系统·操作记录 |

### 菜单（功能树）
- 用户管理
- 内容管理 ▸ 图片 / 视频 / 音频 / 文本
- AI 服务 ▸ 模型管理 / 服务商管理 / 调用记录
- 商业 ▸ 套餐 / 积分 / 订单
- 系统 ▸ 系统配置 / 日志 / 操作记录

## 3. 交互统一约定
- 列表页：搜索/筛选/分页/详情展开/行操作按钮。
- 未实现接口的操作按钮仍渲染，点击后调用接口；接口未返回则显示「功能待后端接口实现」提示，不产生白屏或未捕获错误。
- 所有请求经 `adminFetch`（SDK），沿用现有 401/403/428 处理。

## 4. 实施顺序
1. 开发计划文档（本文）
2. 导航框架（router + 布局 + 菜单 + 全部路由占位）
3. 公共组件（DataTable / EmptyPlaceholder / PageHeader）
4. 各功能页 UI（列表/筛选/详情/操作占位）
5. 接口文档（`docs/admin-api.md`，与页面一一对应）
6. vue-tsc + vite build 验证

## 5. 产物清单
- 前端：`applications/hidata_manage_frontend/src/**`（router、layout、views、components）
- 文档：`docs/admin-development-plan.md`（本文件）、`docs/admin-api.md`（接口契约）
