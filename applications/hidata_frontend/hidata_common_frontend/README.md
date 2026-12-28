# Common Frontend

公共前端应用，负责 Landing、登录、首页、项目列表、积分及作品展示页面。

## 本地开发

```bash
npm ci
npm run dev
```

默认地址为 `http://127.0.0.1:5173`。画布应用地址可通过 `.env` 中的 `VITE_CANVAS_APP_URL` 配置。

本地默认启用 `VITE_GUEST_PREVIEW=true`，因此后端未启动时仍可查看 Landing、登录、Home 和 Projects 等视觉页面。后端正式接入后将该值设为 `false` 即可恢复强制会话校验。

## 验证

```bash
npm run format:check
npm run typecheck
npm run build
```
