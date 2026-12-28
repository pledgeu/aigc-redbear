# 小橘子 Seedance 2.5 全参线路

界面名称为 `seedance2-5-全参`，内部编码为 `xiaojuzi-seedance-2-5-full`，上游线路名固定为 `新上-seedance-2.5-全参`。现有 `seedance2-5` C3 按条线路继续保留，避免历史任务和旧客户端切换计费方式。

| 分辨率 | 服务商原价 |
|---|---:|
| 480p | 0.28 元/秒 |
| 720p | 0.45 元/秒 |
| 1080p | 0.95 元/秒 |

全参线路支持 4–30 秒、六种画幅、30 张图片、10 个参考视频和 10 个参考音频。仅支持普通参考，不支持首尾帧、编辑、延长或智能时长。真实接口请求使用 `model/prompt/duration/resolution/ratio` 字段；服务商实际拒绝 `size`、`aspect_ratio`、`fps` 和 `response_format`，因此适配器不发送这些字段；成片地址按服务商鉴权下载。

## 环境配置

```dotenv
XIAOJUZI_ENDPOINT=https://api.xjzapi.cc/v1
XIAOJUZI_API_KEY=填写自己的密钥
XIAOJUZI_SEEDANCE_2_5_FULL_MODEL=新上-seedance-2.5-全参
```

密钥只放在 AIEND 服务端环境中。模型注册可从仓库根目录执行 `.dev/venv/bin/python -m scripts.register_xiaojuzi_model --apply`（仅允许本地数据库）；生产注册使用对应发布 SQL。

## 计费与管理后台

报价和结算均按请求时长乘以对应分辨率的每秒原价，参考素材数量不增加费用。任务接受时保存报价快照，管理员后续可在模型定价后台为模块设置倍率或固定单价/每秒成本；新规则只影响新任务，已接受任务按快照结算。
