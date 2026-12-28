# 小橘子 seedance2-5 按条接入

界面名称 `seedance2-5`，内部编码 `xiaojuzi-seedance-2-5-c3`，上游型号固定为 `vip-seedance-2.5-c3`。不更改原有方舟、FullCup 渠道或历史任务编码。

| 分辨率 | 服务商原价/条 | 默认积分（0.01 元/积分） |
|---|---:|---:|
| 480p | 4.8 元 | 480 |
| 720p | 7.8 元 | 780 |

2026-11-21 实时[价格目录](https://api.xjzapi.cc/pricing)及真实 480p 请求账单确认 `per_call`、`route_per_call_price=4.8`、`group_ratio=1`、`route_per_second_price=0`。5–30 秒整数时长同价，不乘参考数量或 Token。默认销售倍率 1；管理员显式规则及平台会员规则仍生效。已提交任务按不可变报价快照结算。

## 环境配置

只需在 `applications/hidata_aiend/.env` 或 AIEND 容器环境中配置：

```dotenv
XIAOJUZI_ENDPOINT=https://api.xjzapi.cc/v1
XIAOJUZI_API_KEY=填写自己的密钥
XIAOJUZI_SEEDANCE_2_5_C3_MODEL=vip-seedance-2.5-c3
```

保存后重启 AIEND；密钥不交给浏览器或写入公开模型配置。生产发布已将这三项通过受限通道注入 AIEND 的 Compose 环境，后端和管理前端无需供应商密钥。

本地模型尚未注册时，从仓库根目录运行 `.dev/venv/bin/python -m scripts.register_xiaojuzi_model --apply`。该命令只允许本地数据库。生产使用发布目录的 `catalog.sql`；保留已有模型、路由、ACL 和管理员定价。

## 管理后台调整

打开[管理后台 → 财务中心 → 模型定价](https://admin.example.com/biz/pricing)，选择模块，搜索 `seedance2-5`，点击“修改定价”：

- 保持原价：成本倍数为 `1`。
- 调整售价：修改“成本倍数”，或选择“固定单价”与“每条视频”。
- 分别调整 480p、720p：勾选“本模块使用独立成本配置”，在每条成本表中填写价格；预估与结算默认同步。若以此配置对外单价，售价倍率保持 `1`。

保存后只影响该模块的新任务，已有任务不重新计价。并发修改有版本冲突检查与审计记录。各模块有独立原价规则，需要调整的模块分别保存。

## 请求与成片

`POST /v1/videos` 使用 Bearer 鉴权及 `X-Xiaojuzi-Media-Contract: 1`。JSON 字段为 `model/prompt/duration/ratio/resolution/images/audios`，素材为 URL 字符串数组。最多 30 图、10 音频，无参考视频；不开放首尾帧、编辑、延长、声音开关。六种画幅，提示词最多 5000 字。

先保存 `task_id`，再 `GET /v1/videos/{task_id}` 查询；C3 总等待至少 7200 秒。提交结果不确定时不重复提交。

真实返回的 `metadata.url` 为需要密钥的 `/videos/{task_id}/content`。AIEND 仅对精确匹配当前服务商及任务的该地址带鉴权下载，不跟随重定向传递密钥；校验类型、MP4 文件头及大小后，通过内部响应交给后端保存。单个成片下载上限 64 MiB，较大结果沿用私有 OSS 检查点；下载失败保留任务 ID 重试，不再次付费生成。生产 C3 单次查询等待 180 秒以容纳成片传输。

已真实生成 5 秒 480p 视频并验证 H.264/AAC、854×480、画面正常。720p 价格已核对目录和报价测试，未额外提交付费生成。发布状态、兼容基线及回滚见[发布说明](../../deploy/releases/20261121-xiaojuzi-c3/README.md)。
