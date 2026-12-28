# 本站 API 版本与废弃策略

当前公共契约版本为 `1`。所有响应都返回 `X-API-Version`，客户端应记录该值，不能依赖未进入 OpenAPI 的字段。

## 兼容规则

- `/api/**` 属于版本 1 契约。在同一主版本中只增加可选响应字段、可选枚举能力或新端点。
- 删除字段、收紧已有字段语义、修改计费或改变状态机含义，必须进入新的主版本并提供迁移期。
- `/hidata_backend_**` 是历史接口。响应会包含 `Deprecation: true`；配置停止日期后还会包含标准 `Sunset` 响应头。
- 历史接口停止服务前至少保留 90 天迁移期，并在 `API_DEPRECATION_DOC_URL` 指向的迁移文档中公布替代端点、时间表和行为差异。

## 发布流程

1. 后端契约变更后运行 `applications/hidata_backend/hidata_common_backend/scripts/generate_openapi_sdk.py`。
2. 将 OpenAPI 快照和生成的 TypeScript 类型一并提交。
3. CI 校验重新生成后无差异，并运行后端契约测试与三个前端构建。
4. 破坏性变更必须先发布新版本，完成流量迁移后再设置旧版本 `Sunset`。
