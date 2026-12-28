# Wan 3.0 接入

- 本站 编码：`wan3-0-video`；名称：`Wan 3.0`。
- 百炼实际模型：`wan3.0-video`（标准版）。可用 `ALIBAILIAN_WAN3_0_VIDEO_MODEL` 覆盖。
- 使用现有百炼客户端，与 HappyHorse 共用 API Key 和 Endpoint；无需新增密钥。配置读取 `ALIBAILIAN_API_KEY` / `ALIBAILIAN_ENDPOINT`，兼容原 `HAPPYHORSE_API_KEY` / `HAPPYHORSE_ENDPOINT`。
- 当前本地配置为北京地域 Workspace 原生 `/api/v1` 地址。

## 支持范围

接入 本站 现有文本、图片、视频、音频输入；包含首帧、首尾帧和多模态参考。支持480p/720p/1080p、2–30秒、音频开关、固定30fps及 `provider_options.prompt_extend`。首尾帧与参考素材互斥。

最多10张参考图、5段视频、5段音频，共20个素材。参考视频和参考音频各自总时长最多15秒，输入视频与输出时长之和最多30秒；供应商仍执行素材格式、音频时长及输入输出总时长校验。

本次沿用本站已有输入界面，不增加文件/网页输入和自动时长（-1）选项。

## 计费

按北京地域官方原价配置：480p 0.3元/秒、720p 0.6元/秒、1080p 1.2元/秒。输入视频与输出视频均计费；保留供应商 `usage.input_video_duration` 和 `usage.output_video_duration` 用于结算。平台积分继续按现有全局规则换算，未固化限时折扣。

## 发布

在项目根目录使用后端Python环境同步目录，再重启AIEND、后端并更新前端构建：

```sh
.venv/bin/python applications/hidata_backend/hidata_common_backend/scripts/sync_fusion_model_catalog.py --execute
```

此现有命令同步整个代码模型目录；保留管理员设置的名称、状态与可见性。本次未执行数据库同步或部署。

已通过轻量模拟检查：密钥复用、模型注册、请求映射、非法参数、提交、轮询、结果用量与提交超时处理。未调用付费生成接口，因此尚未验证账号的Wan 3.0模型授权。

## 官方依据（2026-09-15）

- [API参考](https://help.aliyun.com/zh/model-studio/wan3-video-generation-api-reference)
- [模型原价](https://help.aliyun.com/zh/model-studio/wan3-0-video)
- [输入输出计费规则](https://help.aliyun.com/zh/model-studio/model-pricing)
