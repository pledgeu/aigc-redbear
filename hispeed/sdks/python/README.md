# Python SDK

使用 Python 3.10 或更高版本，通过同一套接口生成图片、音频和视频。在模型服务开发者控制台复制应用的 Base URL 和 API Key。公开模型名、可选参数、输入文件角色随发布配置而定，可在模型详情或 `client.models()` 中查询。

从项目仓库根目录安装本地 SDK。

```sh
python -m pip install ./sdks/python
```

## 生成图片

将 `HIDATA_API_KEY` 和 `HIDATA_BASE_URL` 配置到调用方的环境中。Base URL 可填写控制台提供的 HTTPS 域名，或带 `/api/open/v1` 的完整地址。本机调试支持 HTTP 回环地址。下例选择当前账户可用的文生图模型、查询预计积分，并保存任务返回的全部图片。

```python
import os
from pathlib import Path
from uuid import uuid4

from hidata import Client

with Client(os.environ["HIDATA_API_KEY"], os.environ["HIDATA_BASE_URL"]) as client:
    model = next(m for m in client.models()["items"] if m.get("task_type") == "text_to_image")
    prompt = "自然光下的一杯热茶，浅色木桌，产品摄影"
    quote = client.quote(model["id"], prompt)
    request_key = str(uuid4())  # 业务系统可将这个值随业务单号持久化
    task = client.generate(model["id"], prompt, max_points=quote["quoted_points"], idempotency_key=request_key)
    done = client.wait(task, timeout=300)
    for output in done["outputs"]:
        client.download_output(output, Path(f"image-{output['file_id']}.png"))
```

根据已发布模型的输出格式选择文件扩展名。使用旧版图片接口时，也可直接用控制台中的公开模型名执行 `client.generate(model_id, prompt)`。

## 合成语音

先在控制台找到支持系统音色的公开语音模型，把模型名配置为 `HIDATA_TTS_MODEL`。下面使用已发布的默认音色和 MP3 格式。每个结果均有独立的文件 ID。

```python
import os
from hidata import Client

with Client(os.environ["HIDATA_API_KEY"], os.environ["HIDATA_BASE_URL"]) as client:
    model = client.get_model(os.environ["HIDATA_TTS_MODEL"])
    voice = model["defaults"]["speaker"]
    task = client.generate(model["id"], "欢迎使用模型服务。", parameters={"speaker": voice, "output_format": "mp3"})
    for output in client.wait(task)["outputs"]:
        client.download_output(output, f"voice-{output['file_id']}.mp3")
```

## 用首帧生成视频

设置 `HIDATA_VIDEO_MODEL` 为支持 `first_frame` 的公开图生视频模型。上传和提交需使用同一个应用。视频模型会通过 `file_inputs.roles` 公布支持的角色，通过 `parameters` 公布清晰度和时长等选项。

```python
import os
from hidata import Client

with Client(os.environ["HIDATA_API_KEY"], os.environ["HIDATA_BASE_URL"]) as client:
    model = client.get_model(os.environ["HIDATA_VIDEO_MODEL"])
    frame = client.upload_file("frame.png")
    inputs = [{"file_id": frame["file_id"], "role": "first_frame"}]
    prompt = "镜头缓慢靠近，保留首帧主体"
    price = client.quote(model["id"], prompt, input_files=inputs)
    task = client.generate(model["id"], prompt, input_files=inputs, max_points=price["quoted_points"])
    for output in client.wait(task, timeout=900)["outputs"]:
        client.download_output(output, f"video-{output['file_id']}.mp4")
```

## 重试和恢复

每次 `generate` 默认产生新的 `Idempotency-Key`。创建任务遇到网络故障或 HTTP 429、502、503、504 时，SDK 最多重试两次，复用同一份请求体和幂等键。业务进程重启后需要重新提交同一单时，请提供持久化的原键和原请求。请求内容与该键以前受理的请求不一致时，服务返回 HTTP 409。上传文件只发一次。

`Client(..., timeout=30, max_retries=2)` 中的超时单位为秒，包含本次逻辑请求内的网络传输和退避。轮询的 `wait(..., timeout=300)` 统一约束查询和等待。SDK 识别秒数或 HTTP 日期形式的 `Retry-After`。下载流使用单独临时文件，在完整接收后原子替换目标文件。

- `ApiError` 提供 `status_code`、`code`、`request_id` 和 `retry_after`（秒）。`TransportError` 表示网络请求失败。提交失败的异常保留本次 `idempotency_key`，便于重新提交同一单。
- `WaitTimeout` 表示本地时间预算已用尽。已知任务 ID 时可以稍后再次调用 `get_generation(task_id)` 或 `wait(task_id)`。同一应用可用 `list_generations(limit=20, offset=0)` 查找历史任务。
- `GenerationError.task` 保留失败或取消的任务。任务成功时 `wait` 返回完整任务及所有 `outputs`。SDK 校验状态和下载地址的来源与资源路径，下载同样携带应用认证。

## 接收 Webhook

在开发者控制台配置回调地址，并把签名密钥存入 `HIDATA_WEBHOOK_SECRET`。从 HTTP 框架取出原始请求体和请求头，先验签再处理事件。以下是可直接用于接收端的验证函数。

```python
import os
from hidata import verify_webhook

def authenticate_delivery(raw_body: bytes, headers):
    return verify_webhook(raw_body, headers, os.environ["HIDATA_WEBHOOK_SECRET"])
```

`verify_webhook` 校验 HMAC-SHA256、`webhook-id`、`webhook-timestamp`、`webhook-signature` 和正文中的 `event_id`，默认时间窗为 300 秒。它接受轮换期的多项 `v1` 签名，也可传入签名密钥列表。验证失败会抛出 `WebhookVerificationError`。在自己的业务数据库为 `event_id` 建立唯一约束，在同一事务内登记事件和安排后续处理，持久化成功后再返回 2xx。

## 本地验证

从仓库根目录执行以下命令。测试使用回环 HTTP 服务覆盖上传、报价、提交、轮询、下载和重试，也会核对签名固定样例。

```sh
PYTHONPATH=sdks/python/src .dev/venv/bin/pytest -q sdks/python/tests
```
