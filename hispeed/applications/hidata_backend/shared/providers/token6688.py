"""Token6688's documented media envelope, shared by estimates and submissions."""
from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation
from typing import TypedDict
from urllib.parse import urlparse

import httpx


class MediaModel(TypedDict):
    name: str
    duration: int
    images: int
    videos: int
    audios: int
    total: int


MODELS: dict[str, MediaModel] = {"magi-2": {"name": "MAGI-2", "duration": 5, "images": 10, "videos": 1, "audios": 4, "total": 13},
          "magi-2-special": {"name": "MAGI-2 特价按次", "duration": 12, "images": 10, "videos": 5, "audios": 5, "total": 20}}
RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]


class Token6688Error(Exception):
    def __init__(self, message, status=422, *, uncertain=False, upstream_status=None, error_code=None):
        super().__init__(message)
        self.status = status
        self.uncertain = uncertain
        self.upstream_status = upstream_status
        self.error_code = error_code


def amount(value):
    try:
        if isinstance(value, bool) or value is None:
            raise ValueError()
        result = Decimal(str(value))
        if not result.is_finite() or result < 0:
            raise ValueError()
        return result
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise Token6688Error("MAGI 服务商未返回有效计费金额", 502) from exc


def build_body(code, values):
    spec = MODELS.get(code)
    if spec is None:
        raise Token6688Error("未知 MAGI 模型")
    if values.get("provider_options"):
        raise Token6688Error("MAGI 不支持额外供应商参数")
    if values.get("generation_mode") in {"video_edit", "video_extend"}:
        raise Token6688Error("MAGI 支持视频参考，不支持视频编辑或延长")
    # Canvas drafts and older clients include this generic audio toggle even
    # when model capabilities hide it. MAGI always supplies its own soundtrack;
    # accept either toggle value, but never forward it in the supplier envelope.
    for field in ("negative_prompt", "fps", "seed", "guidance_scale", "watermark", "return_last_frame"):
        if values.get(field) is not None:
            raise Token6688Error(f"MAGI 当前渠道不支持 {field}；声音由上游自动生成")
    duration = values.get("duration") if values.get("duration") is not None else spec["duration"]
    resolution = values.get("resolution") or "1080p"
    ratio = values.get("ratio") or "16:9"
    if isinstance(duration, bool) or duration not in range(4, 31) or resolution != "1080p" or ratio not in RATIOS:
        raise Token6688Error("MAGI 仅支持 1080p、4–30 秒及目录中的画面比例")
    images = values.get("images") or []
    videos = list(values.get("videos") or [])
    audios = list(values.get("audios") or [])
    for items, maximum in ((images, spec["images"]), (videos, spec["videos"]), (audios, spec["audios"])):
        if len(items) > maximum:
            raise Token6688Error("MAGI 参考素材数量超过当前模型上限")
    if len(images) + len(videos) + len(audios) > spec["total"]:
        raise Token6688Error("MAGI 参考素材总数超过当前模型上限")
    for url in [item["url"] for item in images] + videos + audios:
        parsed = urlparse(url)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise Token6688Error("MAGI 素材必须使用公开的 HTTP/HTTPS 地址")
    first = [item for item in images if item.get("role") == "first_frame"]
    last = [item for item in images if item.get("role") == "last_frame"]
    refs = [item for item in images if item.get("role", "reference_image") == "reference_image"]
    if len(first) + len(last) + len(refs) != len(images):
        raise Token6688Error("MAGI 图片角色无效")
    if first or last:
        if len(first) != 1 or len(last) > 1 or refs or videos or audios:
            raise Token6688Error("MAGI 首帧/首尾帧不能混用其他参考素材")
        if last and code == "magi-2-special":
            raise Token6688Error("MAGI 特价版不支持首尾帧")
        mode = "first-last" if last else "first-frame"
        images = first + last
    else:
        mode = "reference" if images or videos or audios else "text-to-video"
    if code == "magi-2-special" and mode == "reference" and len(images) == 1:
        raise Token6688Error("MAGI 特价版全模态参考至少需要两张参考图；单张图片请使用首帧模式")
    return {"model": code, "prompt": values.get("prompt") or "", "params": {
        "resolution": resolution, "duration": duration, "aspect_ratio": ratio, "mode": mode,
        "count": 1, "images": [item["url"] for item in images], "videos": videos, "audios": audios,
    }}


def request(method, path, *, key_env="TOKEN6688_API_KEY", label="MAGI", **kwargs):
    endpoint = (os.getenv("TOKEN6688_ENDPOINT") or "https://wxs.token6688.com").strip().rstrip("/")
    key = (os.getenv(key_env) or "").strip()
    if not key:
        raise Token6688Error(f"请配置 {key_env}", 503)
    paid_submit = method == "POST" and path in {"/v1/media/generate", "/api/v1/model-runtime/invoke"}
    try:
        response = httpx.request(method, endpoint + path, headers={"Authorization": f"Bearer {key}"},
                                 timeout=httpx.Timeout(60 if paid_submit else 20, connect=5),
                                 follow_redirects=False, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise Token6688Error(f"{label} 服务商暂时无法连接，尚未提交任务", 503) from exc
    except httpx.HTTPError as exc:
        raise Token6688Error(f"{label} 提交结果不确定，请核查供应商记录" if paid_submit else f"{label} 服务商查询暂时失败",
                             424 if paid_submit else 502, uncertain=paid_submit) from exc
    try:
        envelope = response.json()
    except ValueError:
        envelope = {}
    envelope = envelope if isinstance(envelope, dict) else {}
    task = envelope["data"] if isinstance(envelope.get("data"), dict) else envelope
    if paid_submit and (task.get("task_id") or task.get("id")):
        return {**task, "task_id": task.get("task_id") or task.get("id")}
    error = envelope.get("error")
    error_code = (error.get("code") if isinstance(error, dict) else None) or envelope.get("error_code")
    if (response.status_code >= 500 or response.status_code in {408, 409, 425}
            or 300 <= response.status_code < 400 or (response.status_code == 422 and not envelope)):
        raise Token6688Error(f"{label} 提交结果不确定，请核查供应商记录" if paid_submit else f"{label} 服务商查询暂时失败",
                             424 if paid_submit else 502, uncertain=paid_submit,
                             upstream_status=response.status_code, error_code=error_code)
    if response.status_code >= 300:
        raise Token6688Error(f"{label} 服务商拒绝请求（HTTP {response.status_code}）", 422 if paid_submit else 503, upstream_status=response.status_code, error_code=error_code)
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError()
    except ValueError as exc:
        raise Token6688Error(f"{label} 服务商响应格式无效", 424 if paid_submit else 502, uncertain=paid_submit) from exc
    task = data["data"] if isinstance(data.get("data"), dict) else data
    accepted_task = bool(task.get("task_id") or task.get("id"))
    if (data.get("error") and not accepted_task) or ("code" in data and data["code"] not in (0, 200, "0", "200")):
        # Some gateways return an error object with HTTP 200. Without an
        # explicit HTTP rejection a paid submit remains ambiguous.
        raise Token6688Error(f"{label} 服务商返回错误", 424 if paid_submit else 502, uncertain=paid_submit)
    return task
