# 前端工作区

本目录集中管理三个独立前端应用。每个应用拥有独立依赖、构建产物和开发端口，可以由不同团队并行开发。

## 应用与端口

| 应用                        | 职责                           | 开发端口 | 默认入口                                |
| --------------------------- | ------------------------------ | -------: | --------------------------------------- |
| `hidata_common_frontend`    | 公共首页、登录、项目与作品展示 |     5173 | <http://127.0.0.1:5173/>                |
| `hidata_canvas_frontend`    | 万能画布                       |     5174 | <http://127.0.0.1:5174/canvas>          |
| `hidata_manage_frontend`    | 管理后台                       |     5177 | <http://127.0.0.1:5177/dashboard>       |

## 独立开发

每个团队只需进入负责的应用目录：

```powershell
npm ci
npm run dev
```

统一质量检查命令：

```powershell
npm run format:check
npm run typecheck
npm run build
```

需要自动格式化时执行：

```powershell
npm run format
```

三个应用都使用 `@/` 指向各自的 `src`，并采用 `app / pages / features / entities / shared` 分层。应用之间通过浏览器路由跳转，不直接引用另一个应用的源码。

本地地址默认启用前端视觉预览数据，后端未启动时页面仍可查看。以后开始联调时，可在对应应用环境变量中设置 `VITE_GUEST_PREVIEW=false`。

## 页面导航

### Common · 5173

- <http://127.0.0.1:5173/>
- <http://127.0.0.1:5173/login>
- <http://127.0.0.1:5173/home>
- <http://127.0.0.1:5173/projects>
- <http://127.0.0.1:5173/quantity>
- <http://127.0.0.1:5173/showcase/preview-demo>
- <http://127.0.0.1:5173/showcase/preview-demo/replay>

### Canvas · 5174

- <http://127.0.0.1:5174/canvas>
- <http://127.0.0.1:5174/canvas/new>
- <http://127.0.0.1:5174/canvas/preview-demo>

### Manage · 5177

- <http://127.0.0.1:5177/dashboard>
- <http://127.0.0.1:5177/users>
- <http://127.0.0.1:5177/content/image>
- <http://127.0.0.1:5177/content/video>
- <http://127.0.0.1:5177/content/audio>
- <http://127.0.0.1:5177/content/text>
- <http://127.0.0.1:5177/ai/models>
- <http://127.0.0.1:5177/ai/providers>
- <http://127.0.0.1:5177/ai/calls>
- <http://127.0.0.1:5177/biz/pricing>
- <http://127.0.0.1:5177/biz/points>
- <http://127.0.0.1:5177/biz/operations-center>
- <http://127.0.0.1:5177/system/config>
- <http://127.0.0.1:5177/system/logs>
- <http://127.0.0.1:5177/system/operations>

## 协作约定

- 不修改三个应用的顶层目录名。
- 页面组件使用 `PascalCase` 并以 `Page.vue` 结尾；普通 TypeScript 和 CSS 文件使用 `kebab-case`。
- 业务页面放在 `pages`，业务能力放在 `features`，领域类型放在 `entities`，跨页面基础能力放在 `shared`。
- 不提交 `node_modules` 和 `dist`。
- 数据库和后端接口变更不属于本工作区的前端重构范围。
