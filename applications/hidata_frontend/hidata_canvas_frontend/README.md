# Canvas Frontend

Canvas 独立前端应用，默认运行在 `http://127.0.0.1:5174`。

## 页面

- `/canvas`：Canvas 工作台。
- `/canvas/new`：新建空白 Canvas。
- `/canvas/:canvasId`：按 Canvas ID 打开指定画布。
- `/integration`：开发环境 Canvas 全链路联调页。

## 本地开发

```bash
npm ci
npm run dev
```

## 验证

```bash
npm run format:check
npm run typecheck
npm run build
```
