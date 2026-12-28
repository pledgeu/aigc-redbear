# 小橘子 Seedance 2.5 480p A1

Canvas 显示名为 `seedance2--5`（两个连字符），独立编码 `xiaojuzi-seedance-2-5-480p-a1`，上游型号固定为 `特价seedance-2.5-480p-A1`。保留既有 `SD2.5` C3 按条线路和 `seedance2.5` 全参线路及其历史任务、报价、路由策略。

Canvas 默认固定售价 **80 积分/秒**：4 秒 320、5 秒 400、30 秒 2400 积分。通过现有模块固定每秒售价配置，不使用成本倍率凑价；报价与结算使用提交时的不可变快照。服务商目录的 480P 分辨率成本为 0.32 元/秒，通用基础价 0.26 不用于覆盖该分辨率成本。销售价与服务商成本独立；管理员之后可以通过现有模型定价功能修改新任务规则。

支持 480p、4–30 秒整数时长、16:9/9:16、文生视频与普通参考生成，最多 30 图、10 音频；不支持参考视频、首尾帧、编辑、延长或声音开关。使用 `POST /v1/videos` 的 `model/prompt/duration/resolution/ratio/images/audios` 和 `X-Xiaojuzi-Media-Contract: 1`，随后按持久化的任务 ID 查询。复用已有鉴权 MP4 下载和成片保存机制。

使用现有服务端 `XIAOJUZI_ENDPOINT` / `XIAOJUZI_API_KEY`。可选 `XIAOJUZI_SEEDANCE_2_5_A1_MODEL` 缺省为上述固定型号，错误覆盖会在付费提交前被拒绝。浏览器不接触供应商密钥，无新增依赖或数据库 schema 迁移。

本地目录可用 `python -m scripts.register_xiaojuzi_model` 预览，`--apply` 沿用该脚本的本地数据库限制。生产使用[本次发布目录](../../deploy/releases/20261125-seedance-a1/README.md)的独立 `catalog.py`，只添加 A1，避免批量更新旧模型。
