# Kimi K3.1 Pro 与 Canvas 3D

## 使用

在 Canvas 创建菜单选择独立的“3D Make”节点，填写模型描述后生成。节点自动选择 K3.1 Pro，并设置 32K 输出上限与深入推理，可添加参考图片。详细交互与动画、视频导出见 [3D Make](3d-make.md)。

结果作为独立的 Canvas 节点返回，选择结果节点后可以拖动旋转、滚轮缩放、重置视角、全屏预览和下载 GLB。保存、刷新及任务恢复复用现有 Canvas 链路。支持“3D Make”动画与“3D Modeling”模型两种模式。

当前通用链路让 Kimi 根据任意提示词或参考图片输出 `hidata.scene3d.program.v1` 建模程序，在 opaque-origin iframe 的无网络 Worker 中构建，经过主页面二次数据校验后由 Three.js 预览和生成1080p视频。支持自由曲面、轮廓挤出、程序化材质纹理与独立部件动画；新任务不选择固定产品配方。旧版声明式场景仍可读取。

代码不会在应用来源或后端执行。构建限时12秒、最多1200网格和60万顶点，资源与动画预算及图片字节处理见 [3D Make](3d-make.md)。GLB 可导入 Blender 等支持 glTF 的软件。

## 配置与注册

- 模型编码：`kimi-k3.1-pro`。
- 与 K3 共用现有 `MOONSHOT_API_KEY`、`MOONSHOT_ENDPOINT`，不需要新 key。
- 可选 `MOONSHOT_KIMI_K31_PRO_MODEL=kimi-k3.1-pro`；不配置也有默认值。
- 始终开启思考，支持 `low/high/max`；固定采样参数不传给上游。
- Canvas 的参考图 URL 在接入层安全下载并转为 base64，满足 K3.1 Pro 的视觉输入要求。
- 初始计费配置：输入 13、缓存命中 1.30、输出 68 元/百万 tokens；来源为 [Kimi 官方首页](https://platform.kimi.com/)，核对日期 2026-10-26。默认 5 分钟缓存写入与普通输入单价相同，写入 tokens 已包含在 prompt_tokens 中，不重复累加。

已新增模型种子配置。对于已有数据库，交付代码后使用下列脚本注册；脚本复用已启用的 Moonshot provider，不覆盖已有模型的管理员价格、可见性或权限。

```sh
.dev/venv/bin/python scripts/register_kimi_k31_pro.py --database <目标数据库名>
.dev/venv/bin/python scripts/register_kimi_k31_pro.py --database <目标数据库名> --apply
```

第一条仅预览，第二条写入所明确选择且与环境配置一致的数据库。本次仅修改并验证本地代码，没有向服务器部署或修改服务器模型目录。

API 契约参考：[官方 K3.1 Pro 快速开始](https://platform.kimi.com/docs/guide/kimi-k3-1-pro-quickstart)。
