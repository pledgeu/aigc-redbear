# 项目协作

- 本项目使用 GitHub 仓库 [pledgeu/aigc-redbear](https://github.com/pledgeu/aigc-redbear)。默认开发分支为 `main`，提交和推送前核对 `origin` 指向此仓库。
- 代码推送与站点发布分开执行。部署时使用本站独立的数据库、对象存储、缓存和私有配置。
- 后端使用 Python 3.12，按 [README](README.md) 运行离线回归和架构检查。前端使用 `.nvmrc` 指定的 Node.js 版本，在涉及的应用目录分别做类型检查、测试和生产构建。
- 变更跨端协议时核对接口、鉴权、任务编号、存储键和环境变量的兼容性。数据库及部署变更同时检查初始化、升级和回退路径。
