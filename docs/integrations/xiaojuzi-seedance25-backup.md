# 小橘子稳定 Seedance 2.5 备用线路

Canvas 名称 `seedance2.5（备用）`，独立内部编码 `xiaojuzi-seedance-2-5-stable`，上游固定型号 `稳定seedance-2.5`。这是可手动选择的独立模型，不修改原有 `seedance2.5` 服务商路由、C3 或 `seedance2--5` A1 的身份、价格和历史任务。

| 分辨率 | 服务商成本/秒 | 默认售价/秒 | 默认积分/秒 |
|---|---:|---:|---:|
| 480p | ¥0.33 | ¥0.66 | 66 |
| 720p | ¥0.38 | ¥0.76 | 76 |
| 1080p | ¥1.70 | ¥3.40 | 340 |
| 4K | ¥2.20 | ¥4.40 | 440 |

销售规则为 `multiplier=2`，与实际使用分辨率对应的成本关联；报价和结算使用提交时保存的规则快照。新增模型的模块默认规则均为成本两倍，保留管理员后续通过原有模型定价页面调整新任务规则的能力。

支持 4–30 秒整数时长、六种画幅、最多 30 张普通参考图和 10 个音频。目录虽然包含 `videos` 字段及参考视频价格，但 `max_reference_videos` / `reference_limits.video` 都明确为 0，因此不开放参考视频、首尾帧、编辑、延长或声音开关。平台 `4k` 档位发送给服务商时使用 `4K`。缺省为 720p、1:1、5 秒。

复用现有服务端 `XIAOJUZI_ENDPOINT` 和 `XIAOJUZI_API_KEY`，不要求新增密钥。可选 `XIAOJUZI_SEEDANCE_2_5_STABLE_MODEL` 缺省为固定型号，错误覆盖在付费请求前被拒绝。`POST /v1/videos` 使用 `model/prompt/duration/resolution/ratio/images/audios`、Bearer 鉴权及媒体契约头。保存任务 ID 后查询和下载，不自动重复提交不确定的付费请求。

真实接单、生产兼容基线、验证范围和回退见[发布记录](../../deploy/releases/20261126-seedance25-backup/README.md)。按用户要求，发布只等待服务商成功受理，不等待成片返回 Canvas。
