# RayiX Seedance 2.0 接入

接口依据：[RayiX API 文档](https://rayix.ruiyiqx.com/#/docs)（2026-09-24）。

- 本站 模型编码：`rayix-seedance-2-0`
- 供应商：`rayix`，展示名称：RayiX Seedance 2.0
- 默认产品编码：`doubao-seedance-2-0`，与当前渠道「我的模型」和成员授权一致；其他渠道应使用其控制台显示的完整产品编码覆盖。
- 支持文生视频、首尾帧、参考图片/视频/音频，480p/720p/1080p、4–15 秒。
- 使用实测通过的原生端点：提交 `POST /ark/v3/contents/generations/tasks`，查询 `GET /ark/v3/contents/generations/tasks/{id}`，5 秒轮询；兼容统一响应与 HTTP 200 业务错误。
- 图片、视频、音频统一使用原生 `content[]`，图片参考角色为 `reference_image`，首尾帧保持 `first_frame/last_frame`。2026-09-24 线上复现确认：控制台文档中的 `reference` 别名会被上游拒绝；同一失败图片改为原生角色后成功生成视频。不要把普通图片转为 `prompt + images[]` 或改写角色。
- 图片节点直接连到 Rayix 视频节点时，Worker 在首次提交视频前自动将普通图片存入当前账号的素材组，保存用户独立映射后改用 `asset://ast-...`。同一用户文件加锁预约映射，后续任务复用，查询已有视频任务时不执行入库；创建响应不确定时查询已预约记录，不重复上传。无需用户手动打开人像上传入口。
- 虚拟人像上传会调用
  `POST /ark/v3/visual/assets?Action=CreateAsset&Version=2024-01-01`，并只使用
  Rayix `Result.Id`（当前实测格式为 `ast-...`）构造 `asset://` 引用，不复用火山素材 ID。创建后使用同一端点的
  `GetAsset` 核对登记信息；异常创建可用 `ListAssets` 按组和素材名恢复，字段结构与火山
  素材库接口并不完全一致：Rayix 使用 `PageNo/PageSize/Keyword` 和 `Result.Assets/Total/PageNo`，不支持直接套用火山的 `Filter/Items/TotalCount`。名称和组归属需本地精确校验，并遍历模糊搜索结果的所有分页。

## 启用

在 `applications/hidata_aiend/.env`（或部署环境）设置：

```dotenv
RAYIX_ENDPOINT=https://open-api.ruiyiqx.com/rxai/open
RAYIX_API_KEY=填写已授权Seedance产品的成员APIKey
RAYIX_SEEDANCE_2_0_MODEL=doubao-seedance-2-0
RAYIX_POLL_TIMEOUT_SECONDS=1800
```

Rayix 虚拟人像还需要在 V4 `system_configs` 的
`ark_portrait_asset_groups_v4.providers.rayix` 配置当前账号的真实数字 `group_id`。
可先用 `configure_ark_portrait_assets_v4.py --rayix-group-id <真实groupId>` dry-run
检查合并结果，再由管理员显式加 `--execute` 写入。也可在 Backend 环境配置
`RAYIX_PORTRAIT_GROUP_ID` 作为运行时兜底；数据库中的显式配置优先。

上传只提交到所选供应商：Seedance 2.0（`rayix-seedance-2-0`）使用 RayiX，
Seedance 2.5（`doubao-seedance-2-5`）仍使用火山引擎及其 `asset://asset-...` 素材。
上传到火山不再额外同步到 RayiX；后续选用 RayiX 生成时按用户文件独立入库、复用映射。
两个适配器都拒绝另一供应商的素材句柄。

`CreateAsset` 只提交一次，随后调用 `GetAsset` 核对身份。当前 RayiX 详情响应包含
`Id/Name/AssetType/URL/GroupId`，但没有 `Status`。此时本地 `ACTIVE` 仅表示素材已登记，
不能证明上游已经处理完成。视频提交明确返回 `InvalidParameter` 且
`The asset is still processing and is not available yet`、未返回任务 ID 时，
AIEND 返回结构化的未受理标记，Backend 将原任务放回准备队列：

- 每 5 秒继续检查/提交，最多等待 300 秒；没有状态字段时只能依据提交端的明确未就绪拒绝判断。
- 等待起点和检查次数持久化，等待不消耗普通失败重试次数、不退还积分，也不重复上传素材。
- 超过 5 分钟明确失败并走原有失败退款流程；已有视频任务 ID 时只查询该任务。
- 网络超时、其他参数错误不作为素材未就绪信号；不据此反复提交收费视频。

更新数据库模型目录，在项目根目录使用后端 Python 环境执行：

```sh
.dev/venv/bin/python applications/hidata_backend/hidata_common_backend/scripts/sync_fusion_model_catalog.py --execute
```

该现有命令同步整个代码模型目录，并保留管理员设置的名称、可见性和状态。随后重启 AIEND 和后端；前端需使用更新后的构建。

积分默认沿用 本站 Seedance 2.0 标准版积分规则，供应商成本并未根据 RayiX 报价核实。相关规则位于 `runtime_model_pricing.py` 的 `rayix-seedance-2-0` 配置中。

## 当前渠道验证

2026-09-15 查看控制台：成员 API Key 已启用，并授权 `doubao-seedance-2-0`；「我的模型」同一编码显示启用。使用该编码提交最低配置视频时，RayiX 返回 `invalid_authentication_error`，提示“当前账号未订购 Seedance 2.0 模型资费包，或资费包已到期”。账号余额接口正常，说明 Key 有效，但仍需在 RayiX 完成相应模型资费包订购或续期后才能生成视频。

本站 已将该类错误作为终止性业务错误处理，任务不再重复提交，预扣积分退回；Canvas 会提示管理员在 RayiX 完成资费包订购或续期。模拟检查仍覆盖提交、轮询、成功结果和失败终止路径；当前渠道因供应商资费包限制，尚未取得实际视频成品。

## 2026-09-24 服务器部署核对

线上仅升级视频适配器不够：Backend 的虚拟人像供应商枚举、数字组 ID、
`ast-` 句柄校验、独立映射和上传同步链路，以及 AIEND 的素材创建/查询/搜索路由
必须一起发布。前端已支持 Rayix 时不需要重复构建前端。

部署前从同一 AIEND Key 的 `ListAssetGroups` 核实 AIGC 组，再用配置脚本合并到
生产 `system_configs`，不能假定本地数据库配置会随镜像发布。
本次核查的线上版本 `467844b8` 尚缺 Backend 素材接入及 Rayix 组配置，
同一线上 Key 返回 AIGC 组 `11`；该数字仅适用于这个已核实账号。

必要验证覆盖图片角色、真实列表信封、跨组分页、查询失败后保留素材 ID；
线上通过素材创建及 GetAsset/ListAssets 回读验证入库，不提交收费视频测试。
