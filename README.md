# 画布与管理后台

[项目仓库](https://github.com/pledgeu/aigc-redbear) 的默认分支为 `main`。主站、画布和管理后台独立构建，通过公共服务共享登录状态、项目、素材与积分。

| 应用 | 开发入口 | 前端目录 | 后端目录 |
| --- | --- | --- | --- |
| 首页、账号、项目、积分与作品广场 | [主站](http://127.0.0.1:5173/) | `hidata_common_frontend` | `hidata_common_backend` |
| 节点编辑、图像、视频和故事规划 | [画布](http://127.0.0.1:5174/canvas) | `hidata_canvas_frontend` | `hidata_canvas_backend` |
| 用户、模型、计费和运营管理 | [后台](http://127.0.0.1:5177/dashboard) | `hidata_manage_frontend` | `hidata_manage_backend` |

前端位于 `applications/hidata_frontend`，后端位于 `applications/hidata_backend`，模型服务位于 `applications/hidata_aiend`。技术目录、SDK 包名和接口标识与现有客户端兼容。

## 开发和验证

使用 Python 3.12、Node.js 24.14.0 和 FFmpeg（含 FFprobe）。从仓库根目录为三个前端安装依赖，分别做类型检查和生产构建。

```sh
for app in common canvas manage; do
  (
    cd "applications/hidata_frontend/hidata_${app}_frontend" &&
    npm ci --registry=https://registry.npmjs.org --replace-registry-host=always &&
    npm run typecheck &&
    npm run build
  ) || break
done
```

在对应应用目录执行 `npm run dev` 打开上表中的开发入口。各端地址和预览选项见[前端说明](applications/hidata_frontend/README.md)。

后端离线测试使用隔离配置，运行时禁止访问业务数据库及外部网络。

```sh
python3.12 -m venv .dev/venv
.dev/venv/bin/python -m pip install -r requirements-dev.txt \
  -r applications/hidata_aiend/requirements.txt \
  -r applications/hidata_backend/hidata_common_backend/requirements.txt \
  -r applications/hidata_backend/hidata_canvas_backend/requirements.txt \
  -r applications/hidata_backend/hidata_manage_backend/requirements.txt
( . tests/offline.env && .dev/venv/bin/python -m pytest -q --tb=short )
.dev/venv/bin/python scripts/check_architecture.py
```

## 模型和部署

主站[模型目录](https://aigc.redbearai.com/models)展示从 [CRB](https://www.aicrb.com) 选取的模型。现有视频定价和后续新增模型的定价均以 CRB 平台终端价为准。视频按时长或百万 Token 计费，HappyWan 和 HappyWan Prime 另按输入视频时长加价。

前端使用 `www.aicrb.com` 作为展示名称。接口和历史数据保留原模型编号。应用专用的 `REDBEARHUB_API_KEY` 只写入 AIEND 私有配置。管理端「AI 中心 → 模型管理」可同步模型目录。没有设定费率的模型可以浏览，不能提交计费任务。参见[模型与定价配置](DEPLOYMENT.md#redbear-hub-模型服务)。

离线回归保留旧接口兼容测试。使用当前站点的网关配置单独运行适配器与结算测试。

```sh
( . tests/offline.env && APP_MODEL_PROVIDER=redbearhub .dev/venv/bin/python -m pytest -q \
    applications/hidata_aiend/tests/provider/test_redbearhub*.py \
    applications/hidata_backend/hidata_common_backend/tests/test_redbearhub*.py )
```

[应用结构](applications/README.md) · [运行与部署](DEPLOYMENT.md) · [数据库初始化](deploy/app/database/README.md) · [调用 SDK](sdks/README.md)
