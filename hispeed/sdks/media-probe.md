# HiSpeed 图片、视频和 Suno 接入自测

在独立项目根目录运行 [hispeed_media_probe.py](../scripts/hispeed_media_probe.py)。示例支持 Python 3.10 及以上版本，使用本仓库 [Python SDK](python/) 和 macOS 或 Linux 的文件锁。脚本不需要管理权限，也不读取网页 Cookie。生成请求使用同一个应用的 API Key 和 Base URL。

## 准备

在 HiSpeed 控制台选择应用，创建 API Key，复制应用展示的 Base URL。通过部署环境或密钥管理器注入 `HISPEED_API_KEY`，避免把它写进命令行、代码或提交记录。地址支持站点根地址以及包含 `/api/open/v1` 的完整地址。只使用自己确认过的 HTTPS 服务地址。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install ./sdks/python
export HISPEED_BASE_URL='https://hispeed.hidata.art/api/open/v1'
```

也可以沿用控制台接入指南中的 `HIDATA_API_KEY` 和 `HIDATA_BASE_URL`。两种前缀任选一组，Key 和地址必须成对设置。若两组同时存在，只有两组值完全一致时才会继续。对任意一组的残缺配置或两组值不一致，脚本会在发出网络请求前停止。

已安装项目完整依赖时可以直接使用现有的 `.venv`。SDK 将 Key 作为 Bearer 凭据发送到配置的服务，不跟随跳转，并核对结果下载地址与任务、文件的归属。

## 先报价，再按总上限提交

```sh
.venv/bin/python scripts/hispeed_media_probe.py \
  --jobs image,video,music --reference ./frame.jpg --out .runtime/media-check
```

默认只执行报价。有 `--reference` 时会先把该图片上传至当前应用，报价与生成复用其文件 ID。请使用自己有权上传的图片。确认报价后，设置愿意预扣的总积分上限。下例中的 300 是示例上限，不代表固定价格。

```sh
.venv/bin/python scripts/hispeed_media_probe.py \
  --jobs image,video,music --reference ./frame.jpg --out .runtime/media-check \
  --submit --max-points 300
```

所有所选任务先报价，合计超过上限时本次不会创建新任务。正式提交时，每项请求的 `max_points` 取该项报价。若后台价格上调导致无法提交，请先在控制台核对已有任务和用量。实扣以最终任务的 `charged_points` 为准。相同任务遇到超时请保留输出目录，直接重跑原命令。

| 选择 | 公开模型 ID | 显式发送的生成参数 |
| --- | --- | --- |
| `image` | `doubao-seedream-5-5` | `mode`、`size`、`count`、`resolution`、`output_format` |
| `video` | `muse-video` | `mode`、`count`、`duration`、`mute_voice`、`resolution`、`aspect_ratio`、`skill_preset`、`style_preset` |
| `music` | `music` | `operation`、`mode`、`version`、`title`、`style`、`lyrics`、`vocal_gender`、`negative_tags`、`duration`、`bitrate`、`sample_rate` |

- `--jobs image` 或 `--jobs video` 可单独运行。无参考图时选择文生图或文生视频。有参考图时，图片使用 `image-edit`，视频使用 `first-frame`，同一张图通过 `supplier_images` 分别传给两项任务。视频首帧也可以使用上次生成的本地图片。
- `--jobs music` 选择 Suno 新曲生成。脚本仅传与新曲相关的字段，默认使用自写歌词。时长为目标值，实际时长会浮动。显式指定 MP3 采样率或码率时，若上游编码不符，HiSpeed 会按需转码。转码不会提升原始音质。一次任务可能返回多首，脚本会依次保存。
- 原生接口依次使用 `POST /files`（可选）、`POST /quotes`、`POST /generations`、`GET /generations/{task_id}` 和对应的 `GET /generations/{task_id}/outputs/{file_id}`。路径相对 Base URL。参数的有效值以该应用调用 `GET /models/{model_id}` 的结果为准。

## 修改参数

通过 `--config settings.json` 传入 JSON。脚本按字段合并 `prompt` 和 `parameters`，用 `null` 删除不需要的字段。下例将视频时长改为 3 秒，并让 Suno 生成纯音乐，移除歌词和演唱声线。视频时长为字符串，音乐时长为整数。

```json
{
  "image": {"parameters": {"output_format": "png"}},
  "video": {"parameters": {"duration": "3", "skill_preset": ["match_cut"]}},
  "music": {
    "prompt": "海风与潮声，钟琴与钢琴交织的轻柔器乐曲。",
    "parameters": {"mode": "instrumental", "lyrics": null, "vocal_gender": null, "duration": 30}
  }
}
```

## 中断恢复与记录

- 同一输出目录绑定相同服务地址、Key、请求参数与参考图内容。每个任务提交前将幂等键写入私有文件 `.resume.json`，收到响应后保存任务号。中断后按原参数和目录再次运行，会查询已知任务或使用原幂等键重试。默认每项等待 1200 秒，可用 `--timeout` 调整。任务已失败时脚本停止，避免自动产生新费用。
- `report.json` 记录模型、参数名、任务号、报价、实扣、结果文件大小与 SHA-256，不包含 Key、提示词、歌词、幂等键或下载 URL。脚本根据文件头识别格式，可另外用 FFmpeg 检查完整解码。未完成任务的实扣尚未计入报告。
- 新的输出目录会产生新的幂等键。若上一轮已提交，请先确认任务状态，避免意外重复扣费。结束后可在控制台撤销临时 Key。
- 在独立项目根目录运行 `.venv/bin/python -m unittest scripts.test_hispeed_media_probe`，可离线检查上传、报价、幂等恢复、下载和脱敏，不会访问线上服务。
