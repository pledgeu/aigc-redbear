"""Durable VOD task lifecycle shared by images and videos."""
import math
import re
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from applications.hidata_aiend.src.provider.tencent_vod.client import session_fields, sub_app_id, vod_client
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error, terminal_provider_result_exception


def output_url(value) -> str:
    if not isinstance(value, str):
        raise ValueError("missing URL")
    parsed = urlsplit(value)
    if not parsed.hostname or parsed.username or parsed.password or parsed.scheme not in {"http", "https"}:
        raise ValueError("invalid URL")
    # Tencent examples use HTTP for VOD outputs. Upgrade only its own exact
    # numbered VOD hosts; the backend still performs HTTPS/DNS/redirect checks.
    if parsed.scheme == "http":
        if not re.fullmatch(r"\d+\.vod2\.myqcloud\.com", parsed.netloc):
            raise ValueError("insecure output URL")
        return urlunsplit(parsed._replace(scheme="https"))
    return value


class VodJobs:
    kind: str

    @classmethod
    def build_payload(cls, request, context) -> dict[str, Any]:
        raise NotImplementedError

    @property
    def task_type(self):
        return "AigcImageTask" if self.kind == "image" else "AigcVideoTask"

    def submit_job(self, request, context):
        payload = self.build_payload(request, context)
        payload.update(SubAppId=sub_app_id(), **session_fields())
        response = vod_client.call("Create" + self.task_type, payload)
        task_id = response.get("TaskId")
        if not isinstance(task_id, str) or not task_id.strip():
            raise BusinessException("腾讯VOD未返回任务ID，已停止自动重复提交", 424)
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=5,
            provider_state={"provider_code": "tencent_vod", "model_code": context.model_code,
                "model_id": context.model_id, "sub_app_id": payload["SubAppId"],
                "requested_duration": payload["OutputConfig"].get("Duration"),
                "resolution": payload["OutputConfig"].get("Resolution"),
                "image_count": len(request.images),
                "provider_request_id": response.get("RequestId")})

    def poll_job(self, provider_task_id, provider_state, context):
        app = provider_state.get("sub_app_id")
        if app is None:
            app = sub_app_id()
        if type(app) is not int or app <= 0:
            raise BusinessException("VOD任务缺少有效应用ID", 424)
        response = vod_client.call("DescribeTaskDetail", {"SubAppId": app, "TaskId": provider_task_id})
        task = response.get(self.task_type)
        if response.get("TaskType") != self.task_type or not isinstance(task, dict) or task.get("TaskId") != provider_task_id:
            raise BusinessException("腾讯VOD返回了不匹配的任务，保留原任务继续查询", 424)
        status = str(task.get("Status") or response.get("Status") or "").upper()
        if status in {"WAITING", "PROCESSING"}:
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id,
                poll_after_seconds=5, provider_state=provider_state)
        if status not in {"FINISH", "ABORTED"}:
            raise BusinessException("腾讯VOD返回未知任务状态，保留原任务继续查询", 424)
        if status == "FINISH" and task.get("ErrCode") is None and not task.get("ErrCodeExt"):
            raise BusinessException("腾讯VOD任务缺少结果码，保留原任务继续查询", 502)
        if status == "ABORTED" or task.get("ErrCode") not in (0, "0") or task.get("ErrCodeExt"):
            detail = re.sub(r"https?://[^\s\"'<>]+", "[素材链接]", str(task.get("Message") or ""))[:1000]
            raise BusinessException("腾讯VOD生成任务失败" + (f"：{detail}" if detail else "，供应商未提供具体原因"), 422,
                provider_error=terminal_provider_error(provider_task_id=provider_task_id, provider_status=status,
                    provider_error_code=str(task.get("ErrCodeExt") or task.get("ErrCode") or "ABORTED"),
                    provider_error_message=str(task.get("Message") or ""),
                    provider_request_id=str(response.get("RequestId") or "")))
        try:
            files = task["Output"]["FileInfos"]
            if not isinstance(files, list) or not files:
                raise ValueError()
            outputs = []
            for file in files:
                meta = file.get("MetaData") or {}
                output: dict[str, Any] = {"url": output_url(file.get("FileUrl")),
                          "width": meta.get("Width"), "height": meta.get("Height")}
                if self.kind == "video":
                    duration = float(meta.get("Duration") or meta.get("VideoDuration") or provider_state.get("requested_duration") or 0)
                    if not math.isfinite(duration) or duration <= 0:
                        raise ValueError()
                    output["duration"] = duration
                outputs.append(output)
            response_type = ImageGenerateResponse if self.kind == "image" else VideoGenerateResponse
            usage = {"image_count": len(outputs)} if self.kind == "image" else {
                "output_video_duration": sum(item["duration"] for item in outputs),
                "image_count": provider_state.get("image_count", 0),
            }
            result = response_type(provider_name="tencent_vod", provider_task_id=provider_task_id,
                provider_request_id=response.get("RequestId"), model=context.model_id, created=0,
                **{("images" if self.kind == "image" else "videos"): outputs}, usage=usage,
                provider_metadata={"model_code": context.model_code, "task_status": status,
                    "resolution": provider_state.get("resolution"), "files": files,
                    "raw_usage": task["Output"].get("Usage")})
        except (KeyError, TypeError, ValueError, AttributeError):
            failure = terminal_provider_result_exception(provider_task_id=provider_task_id, provider_status=status,
                message="腾讯VOD任务结束但未返回有效媒体结果", provider_request_id=str(response.get("RequestId") or ""))
            # Durable workers stop polling only on an explicit terminal 422.
            failure.status_code = 422
            failure.code = 422
            raise failure from None
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id,
            provider_state=provider_state, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            result = self.poll_job(job.provider_task_id, job.provider_state, context)
            if result.state == "completed":
                response_type = ImageGenerateResponse if self.kind == "image" else VideoGenerateResponse
                return response_type.model_validate(result.result)
            time.sleep(result.poll_after_seconds)
        raise BusinessException("等待腾讯VOD生成超时，请查询原任务", 504)
