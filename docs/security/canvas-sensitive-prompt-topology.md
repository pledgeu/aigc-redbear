# Canvas 敏感提示词拦截功能拓扑

> 等级保护测评技术材料（功能说明）
> 整理日期：2026-10-08
> 范围：Canvas 文本、图片、视频、音频生成及图片工具的提示词提交检查

## 1. 功能说明

用户在 Canvas 中提交生成、润色提示词或执行部分图片编辑操作时，前端先将提示词发送到 本站 后端的检查接口。后端使用统一的关键词规则检查内容。通过后，前端继续原操作；命中规则时，后端返回业务错误码 `40031`，前端弹出“提示词包含敏感内容，请修改后重试”，不继续发起相应的生成操作。

生成提交接口和图片工具任务创建服务也会再次检查提示词。该后端校验是实际任务创建前的控制点：命中时不会进入生成任务创建、计费和任务队列分发流程。批量工作流接口会先检查全部待执行节点，再保存并提交工作流任务。

## 2. 系统连接拓扑

```mermaid
flowchart LR
    U[用户] -->|输入提示词| FE[浏览器 Canvas 前端]
    FE -->|HTTPS 443| NG[Nginx TLS 入口]
    NG -->|反向代理 /api| BE[本站 Backend FastAPI :8001]

    FE -.->|Canvas 自动保存 /api/canvas/workflows| NG
    NG -.-> DB[(业务数据库<br/>连接参数来自后端环境配置)]

    BE --> AUTH[用户会话认证]
    AUTH --> CHECK[POST /api/canvas/prompt/check]
    CHECK --> RULE[敏感词规则模块<br/>prompt_safety.py]
    RULE -->|通过| PASS[返回检查通过]
    RULE -->|命中：HTTP 400 / code 40031| BLOCK[业务错误响应]
    PASS --> FE
    BLOCK -->|提示词敏感，请修改| POP[前端弹窗]
    POP -->|用户修改提示词| FE

    FE -->|检查通过后提交 /run-node| NG
    NG --> BE
    BE --> GUARD[run_node 后端复核]
    GUARD -->|命中：中止| BLOCK
    GUARD -->|通过| TASK[生成任务创建与计费]
    TASK --> DB
    TASK --> OUTBOX[数据库事务发件箱]
    OUTBOX --> RECOVERY[任务恢复/分发进程]
    RECOVERY -->|Redis Stream| REDIS[(Redis)]
    REDIS --> WORKER[生成 Worker]
    WORKER -->|内部 HTTP :8000| AIEND[本站 AIEND]
    AIEND -->|按模型配置调用| PROVIDER[外部模型供应商]
    PROVIDER --> AIEND --> WORKER --> DB
    DB -->|任务状态/结果查询| BE --> NG --> FE

    TOOL[Canvas 图片工具请求] -->|提示词复核| TOOLGUARD[图片工具任务服务]
    TOOLGUARD -->|通过后才创建任务| TASK
    TOOLGUARD -->|命中：中止| BLOCK
```

虚线表示独立的 Canvas 自动保存路径。正式部署的 Compose 配置中，Nginx 前端容器对外发布 80/443 端口；Backend、AIEND 和任务 Worker 为独立服务。Backend 与 AIEND 在 Compose 网络内通过 `http://aiend:8000` 通信。Backend、Worker 使用环境变量配置数据库和 Redis 连接；Compose 文件将 Redis 配置为宿主机地址 `host.docker.internal:16739`。数据库实际地址由部署环境提供，需以测评环境的配置和网络清单为准。

## 3. 提示词处理时序

```mermaid
sequenceDiagram
    actor User as 用户
    participant UI as Canvas 浏览器
    participant API as 本站 Backend
    participant Guard as 敏感词规则
    participant Task as 任务/计费服务
    participant DB as 业务数据库
    participant Queue as Redis Stream
    participant Worker as 生成 Worker
    participant AI as 本站 AIEND
    participant Provider as 外部模型供应商

    User->>UI: 输入或编辑提示词
    opt Canvas 自动保存触发
        UI->>API: 保存工作流及节点内容
        API-->>UI: 保存结果
    end
    User->>UI: 点击生成/润色/图片工具
    UI->>API: POST /api/canvas/prompt/check
    API->>Guard: 校验提示词
    alt 命中敏感词
        Guard-->>API: 40031 提示词敏感
        API-->>UI: 400 提示词包含敏感内容
        UI-->>User: 弹窗提示修改
    else 检查通过
        Guard-->>API: 通过
        API-->>UI: allowed=true
        UI->>API: 提交生成任务
        API->>Guard: 服务端再次校验
        Guard-->>API: 通过
        API->>Task: 创建任务并按业务规则计费
        Task->>DB: 写入任务与事务发件箱
        DB->>Queue: 恢复进程发布任务
        Queue->>Worker: Worker 消费任务
        Worker->>AI: 内部 HTTP 请求
        AI->>Provider: 按模型配置转发请求
        Provider-->>AI: 生成结果
        AI-->>Worker: 返回处理结果
        Worker->>DB: 更新任务状态与结果
        UI->>API: 查询任务状态
        API->>DB: 读取任务状态
        API-->>UI: 返回任务状态及结果
    end
```

## 4. 检查规则和接口

| 项目 | 当前实现 |
|---|---|
| 规则位置 | `applications/hidata_backend/hidata_common_backend/src/service/canvas/prompt_safety.py` |
| 前端检查接口 | `POST /api/canvas/prompt/check`，需要当前用户会话 |
| 生成提交复核 | `POST /api/canvas/workflows/run-node` 对应的 `CanvasService.run_node` |
| 批量工作流复核 | `/api/canvas/workflows/run` 在保存和提交前检查所有待运行节点 |
| 图片工具复核 | 图片工具服务在创建任务前检查工具提示词和节点提示词 |
| 命中响应 | HTTP 400，业务码 `40031`，消息“提示词包含敏感内容，请修改后重试” |
| 前端行为 | Element Plus 警告弹窗，提供“返回修改”按钮 |
| 规则类型 | 中英文关键词匹配；进行 Unicode 兼容规范化、大小写折叠，并降低空格、标点、部分不可见字符造成的绕过 |

规则覆盖色情裸露、性暴力及未成年人性内容、血腥虐杀、炸弹制作、制毒贩毒、自杀指导和诈骗指导等短语。具体规则以代码词库为准。该机制是关键词筛查，不是语义模型审核；含有命中词的否定句或公益文本也可能被拦截，未覆盖的变体也可能漏过。

## 5. 数据存储与安全边界

提示词由浏览器通过 HTTPS 请求发送至 Backend 检查接口。检查服务只在当前请求中处理文本并返回结果；规则模块本身不写入命中词记录或单独保存请求正文。通过检查后，提示词会随生成任务进入现有任务、计费、队列和模型供应商处理链路，并按现有业务流程保存在工作流或任务数据中。

**自动保存路径不经过敏感词检查接口。** 用户编辑提示词期间，Canvas 自动保存可能先将节点提示词保存到工作流数据库。因此，当前控制目标是阻止命中内容继续生成、计费和提交给模型供应商；它不等同于禁止敏感提示词进入业务数据库。测评材料及数据分级说明应如实体现这一点。

Browser 中的前置检查用于快速提示用户；直接请求后端生成接口仍会触发服务端复核。Nginx 到浏览器的 TLS 配置见 `deploy/nginx/nginx.conf`。内部 Backend 到 AIEND 连接在 Compose 中使用 HTTP，应结合容器网络隔离、主机网络策略和实际部署形态评估内部链路保护。

## 6. 等保测评配套证据清单

以下材料需从实际测评环境、运维平台或责任部门取得；代码库只能说明配置和设计，不能证明生产环境已按配置运行。

| 证据 | 建议准备内容 |
|---|---|
| 系统边界与资产清单 | 域名、入口 IP、Nginx、Backend、AIEND、Worker、数据库、Redis、对象存储、外部模型供应商及责任人 |
| 网络拓扑与访问控制 | 公网入口、服务器/容器网络、管理网络、数据库与 Redis 来源限制、防火墙/安全组规则和端口用途 |
| 部署配置 | 生产 Compose/编排配置、镜像版本、环境变量来源说明；提交测评副本前移除密码、令牌和密钥 |
| 账号与认证 | 用户登录和会话控制、管理员双重验证、运维账号权限及定期复核证据 |
| TLS 与证书 | 生产证书有效期、TLS 扫描结果、续期记录，以及内部服务链路是否加密的评估 |
| 数据与备份 | 工作流/任务数据库的敏感数据分类、加密配置、访问权限、备份策略、恢复演练和保留期限 |
| 日志与审计 | Nginx、Backend、认证、数据库、Redis、Worker 的日志来源、集中保存位置、留存期、访问权限和审计样例 |
| 变更与发布 | 规则词库责任人、审批记录、代码版本、构建发布记录、回滚方案和生产部署确认 |
| 安全验证 | 敏感提示词拦截、普通内容放行、绕过尝试、未授权请求、任务未创建/未计费的验证记录 |
| 第三方与数据出境 | 模型供应商清单、调用的数据字段、供应商安全/隐私条款、保存期限及数据跨境评估材料（如适用） |

**测评前建议补齐：** 自动保存对敏感提示词的处理策略、命中事件是否需要记录且避免在日志中泄露完整提示词、规则词库维护和审批流程、生产内部链路加密情况，以及外部模型供应商的数据处理说明。这些事项需要由系统负责人和安全负责人结合制度要求确认。

## 7. 代码定位

- 前端检查和提示：`applications/hidata_frontend/hidata_common_frontend/src/features/canvas/api/canvasApi.ts`、`applications/hidata_frontend/hidata_common_frontend/src/features/canvas/model/generationController.ts`、`applications/hidata_frontend/hidata_common_frontend/src/features/canvas/model/promptSafetyNotice.ts`
- 后端规则和接口：`applications/hidata_backend/hidata_common_backend/src/service/canvas/prompt_safety.py`、`applications/hidata_backend/hidata_common_backend/src/controller/canvas_controller.py`
- 服务端生成复核：`applications/hidata_backend/hidata_common_backend/src/service/canvas_service.py`
- 图片工具复核：`applications/hidata_backend/hidata_common_backend/src/service/image_tool_task_service.py`
- 生产服务连接配置：`deploy/docker-compose.yml`
- TLS 与反向代理：`deploy/nginx/nginx.conf`
