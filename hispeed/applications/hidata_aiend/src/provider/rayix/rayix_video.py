"""RayiX Seedance 2.0 adapter: https://rayix.ruiyiqx.com/#/docs."""
from __future__ import annotations

import time
import math
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_seedance_2_0 import OasSeedance20
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, unavailable_before_send, video_request_timeout
from applications.hidata_aiend.src.utils.provider_request_context import provider_request_headers
from applications.hidata_aiend.src.utils.provider_terminal import (
    provider_failure_fields, terminal_provider_error, terminal_provider_result_exception,
)


class RayixSeedance20(OasSeedance20):
    model_code = "rayix-seedance-2-0"
    SUPPORTED_RESOLUTIONS = {"480p", "720p", "1080p"}
    SUPPORTED_RATIOS = OasSeedance20.SUPPORTED_RATIOS | {"adaptive"}
    PROVIDER_OPTION_KEYS = OasSeedance20.PROVIDER_OPTION_KEYS | {"priority", "safety_identifier"}

    @classmethod
    def build_params(cls, request, context):
        if any(image.url.startswith("asset://") and not image.url.startswith("asset://ast-")
               for image in request.images):
            raise BusinessException("RayiX只能使用RayiX素材库中的素材，请重新选择参考图", 400)
        try:
            params = cls.build_native_params(request, context)
        except BusinessException as exc:
            raise BusinessException(exc.message.replace("Oasis", "RayiX"), exc.status_code) from exc
        options = request.provider_options
        priority = options.get("priority")
        if priority is not None and (type(priority) is not int or not 0 <= priority <= 9):
            raise BusinessException("priority必须是0到9的整数", 400)
        if options.get("frames") is not None and not 29 <= options["frames"] <= 289:
            raise BusinessException("frames必须在29到289之间", 400)
        if options.get("service_tier") not in (None, "default", "flex"):
            raise BusinessException("service_tier必须是default或flex", 400)
        if options.get("safety_identifier") is not None and not isinstance(options["safety_identifier"], str):
            raise BusinessException("safety_identifier必须是字符串", 400)

        # Live Ark-compatible requests require reference_image for both
        # ordinary URLs and asset handles; the console's reference alias fails.
        return params


class RayixVideo:
    PATH = "/ark/v3/contents/generations/tasks"
    API_KEY_SETTING = "RAYIX_API_KEY"

    @classmethod
    def _api_key(cls):
        key = (getattr(settings, cls.API_KEY_SETTING, "") or "").strip()
        if not key:
            raise BusinessException(f"{cls.API_KEY_SETTING}未配置", 424)
        return key

    @staticmethod
    def _is_balance_error(code: str, message: str) -> bool:
        text = f"{code} {message}".lower().replace("_", " ")
        return "insufficient balance" in text or "余额不足" in text

    @classmethod
    def _query_funding_status(cls) -> dict | None:
        # This read-only endpoint does not create or retry a generation job.
        try:
            response = httpx.request(
                "POST", settings.RAYIX_ENDPOINT.rstrip("/") + "/v1/balance",
                headers={"Authorization": f"Bearer {cls._api_key()}"},
                json={}, timeout=httpx.Timeout(10, connect=5),
            )
            payload = response.json()
            if response.is_error or not isinstance(payload, dict):
                return None
            amount = float(payload["availableAmount"])
            if amount < 0 or amount > 1e15:
                return None
            return {"available_amount": amount, "balance_status": str(payload.get("balanceStatus") or "")[:100]}
        except (httpx.HTTPError, ValueError, TypeError, KeyError, BusinessException):
            return None

    @staticmethod
    def _balance_message(funding: dict | None = None) -> str:
        if funding and funding["available_amount"] > 0:
            return (
                "RayiX视频接口仍拒绝扣费，但同一API Key查询可用余额为"
                f"{funding['available_amount']:.2f}元、资金状态为{funding['balance_status'] or '未知'}。"
                "请联系RayiX核查渠道资金状态及视频扣费链路"
            )
        return (
            "RayiX返回供应商账户余额不足（与平台积分无关）。"
            "若已充值，请核对当前API Key所属账户、模型资费包及可用额度，"
            "到账后重新发起生成"
        )

    def _request(self, method, path, **kwargs):
        api_key = self._api_key()
        endpoint = (settings.RAYIX_ENDPOINT or "").strip().rstrip("/")
        if not endpoint:
            raise BusinessException("RAYIX_ENDPOINT未配置", 503)
        try:
            response = httpx.request(
                method, endpoint + path,
                headers={"Authorization": f"Bearer {api_key}", **provider_request_headers()},
                timeout=video_request_timeout(method, submit_read=60), **kwargs,
            )
        except PRE_SEND_ERRORS as exc:
            raise unavailable_before_send(method, "rayix", exc) from exc
        except httpx.TimeoutException as exc:
            # Submission may already have been accepted; do not retry the POST.
            raise BusinessException("RayiX任务提交响应超时，已停止自动重复提交" if method == "POST" else "RayiX查询超时", 424 if method == "POST" else 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接RayiX服务", 502) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("RayiX返回无效响应", 502,
                                    provider_error={"upstream_http_status": response.status_code}) from exc
        if not isinstance(payload, dict):
            raise BusinessException("RayiX返回无效响应", 502,
                                    provider_error={"upstream_http_status": response.status_code})
        # A failed task normally includes an error object, even with HTTP 200.
        # Let poll_job interpret task-bound terminal evidence before generic
        # request errors hide it as a retryable 502.
        task_id = str(payload.get("id") or "").strip()
        if method == "POST" and path == self.PATH and response.status_code >= 500 and task_id:
            return payload
        if (
            method == "GET"
            and task_id
            and path == f"{self.PATH}/{quote(task_id, safe='')}"
            and str(payload.get("status") or "").strip().lower()
            in {"failed", "expired", "cancelled", "canceled"}
        ):
            return payload
        # Auth/funding errors can arrive with HTTP 200 and a numeric code.
        if response.is_error or isinstance(payload.get("error"), dict) or payload.get("code") not in (None, 0, 200, "0", "200"):
            if (method == "POST" and path == self.PATH
                    and response.status_code in {401, 403, 404, 429}
                    and not any(payload.get(key) for key in ("id", "task_id", "data"))):
                raise BusinessException("RayiX暂时无法受理生成请求", response.status_code,
                                        submission_rejected=True)
            code, message, _ = provider_failure_fields(payload)
            message = message or str(payload.get("msg") or "请求失败")
            # RayiX wraps model/product authorization and validation failures
            # in HTTP 500. They are terminal business errors: retrying the
            # same request can submit duplicate paid jobs once the upstream
            # accepts it. Keep transport/server failures retryable, but make
            # the documented video-generation envelope a client-visible 422.
            error = payload.get("error")
            error_type = str(error.get("type") or "").strip().lower() if isinstance(error, dict) else ""
            error_code = str(code or "").strip().lower()
            auth_errors = {"member_product_not_authorized", "member_key_invalid",
                           "member_disabled", "member_key_not_enabled"}
            auth_error = next((item for item in auth_errors if item in {error_code, message.strip().lower()}), None)
            if auth_error:
                # The HTTP handler forwards the exception flag, not the private
                # evidence dict. Only an unaccepted generation POST is safe to
                # classify as rejected; retain uncertainty if an ID was returned.
                rejected = (
                    method == "POST" and path == self.PATH
                    and not any(payload.get(key) for key in ("id", "task_id", "data"))
                )
                explanation = ("当前API Key未获该模型授权，请在RayiX开通对应模型及成员权限"
                               if auth_error == "member_product_not_authorized"
                               else "当前API Key无效或成员未启用，请检查RayiX成员配置")
                raise BusinessException(f"RayiX：{explanation}", 424,
                    submission_rejected=rejected,
                    provider_error={"provider_code": "rayix", "provider_error_code": auth_error,
                                    "phase": "provider_request", "submission_rejected": rejected})
            if (
                "invalid_authentication_error" in {error_code, error_type}
                and ("未订购" in message or "资费包已到期" in message)
            ):
                # A funded, enabled RayiX account can receive an authorization
                # failure from its upstream relay. Do not diagnose the user's
                # wallet/package from that relay message or resubmit a paid job.
                funding = self._query_funding_status()
                raise BusinessException(
                    f"RayiX视频通道授权异常：{message}（invalid_authentication_error）",
                    422,
                    provider_error={
                        "provider_code": "rayix",
                        "provider_error_code": "invalid_authentication_error",
                        "provider_error_message": message[:2000],
                        "phase": "provider_request",
                        "submission_rejected": not any(
                            payload.get(key) for key in ("id", "task_id", "data")
                        ),
                        "wallet_available": (
                            funding["available_amount"] > 0 if funding else None
                        ),
                        "wallet_status": funding.get("balance_status") if funding else None,
                    },
                )
            if self._is_balance_error(error_code, message):
                funding = self._query_funding_status()
                raise BusinessException(
                    self._balance_message(funding), 402,
                    provider_error={
                        "provider_code": "rayix",
                        "provider_error_code": code,
                        "provider_error_message": message[:2000],
                        "phase": "provider_request",
                        "funding_status": funding,
                    },
                )
            # GetAsset only confirms registration; it has no readiness field.
            # Only this explicit rejection proves no video task was accepted.
            if (
                method == "POST"
                and path == self.PATH
                and error_code in {"invalidparameter", "invalid_parameter", "video_generation_error", "asset_not_synced"}
                and (
                    "asset is still processing and is not available yet" in message.lower()
                    or message.strip().lower() == "asset_not_synced"
                    or error_code == "asset_not_synced"
                )
                and not any(payload.get(key) for key in ("id", "task_id", "data"))
            ):
                raise BusinessException(
                    "RayiX素材仍在处理中，等待就绪后继续生成", 409,
                    submission_rejected=True,
                    provider_error={
                        "phase": "asset_preparing",
                        "provider_code": "rayix",
                        "submission_rejected": True,
                        "error_code": "RAYIX_ASSET_NOT_READY",
                        "provider_error_code": (
                            "asset_not_synced" if message.strip().lower() == "asset_not_synced"
                            or error_code == "asset_not_synced" else code
                        ),
                        "provider_error_message": message[:2000],
                    },
                )
            if "product_error" in {error_code, error_type, message.strip().lower()}:
                message = (
                    "视频产品不可用，请检查RayiX“我的模型”中的产品编码、"
                    "成员授权和资费包状态"
                )
            business_failure = error_code in {
                "video_generation_error",
                "product_error",
                "invalidparameter",
                "invalid_parameter",
            } or error_type in {
                "invalid_authentication_error",
                "invalid_request_error",
            }
            status_code = (
                422
                if business_failure
                else 400
                if response.status_code in (400, 422)
                else 502
            )
            raise BusinessException(
                f"RayiX：{message}（{code or error_type or response.status_code}）",
                status_code,
                provider_error={"provider_code": "rayix", "upstream_http_status": response.status_code,
                                "submission_has_task_id": bool(task_id or payload.get("task_id") or payload.get("data"))},
            )
        return payload

    def submit_job(self, request, context):
        params = RayixSeedance20.build_params(request, context)
        payload = self._request("POST", self.PATH, json=params)
        task_id = str(payload.get("id") or "").strip()
        if not task_id:
            raise BusinessException("RayiX未返回视频任务ID", 502)
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=5)

    def poll_job(self, provider_task_id, provider_state, context):
        task = self._request("GET", f"{self.PATH}/{quote(provider_task_id, safe='')}")
        if str(task.get("id") or "").strip() != str(provider_task_id):
            raise BusinessException("RayiX返回的任务ID不匹配", 502)
        status = str(task.get("status") or "").strip().lower()
        if status in {"failed", "expired", "cancelled", "canceled"}:
            code, message, request_id = provider_failure_fields(task)
            user_message = self._balance_message() if self._is_balance_error(code, message) else (
                f"RayiX视频生成失败：{message}" if message else
                "RayiX已返回任务失败，但未提供具体原因，请联系管理员凭供应商任务ID核查"
            )
            raise BusinessException(user_message, 422,
                provider_error=terminal_provider_error(
                    provider_task_id=provider_task_id, provider_status=status,
                    provider_error_code=code, provider_error_message=message,
                    provider_request_id=request_id))
        if status != "succeeded":
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id,
                poll_after_seconds=5, provider_state={"provider_status": status, "provider_progress": task.get("progress")})
        content = task.get("content") or {}
        content = content if isinstance(content, dict) else {}
        video = {"url": task.get("url") or content.get("video_url")}
        if content.get("last_frame_url"):
            video["last_frame_url"] = content["last_frame_url"]
        try:
            usage = dict(task["usage"]) if isinstance(task.get("usage"), dict) else {}
            # RayiX uses output_seconds; normalize it so the application persists and
            # settles actual provider duration instead of the requested value.
            duration = usage.get("output_seconds") or task.get("duration")
            metadata = {"model_code": context.model_code, "task_status": status}
            if duration is not None:
                if isinstance(duration, bool):
                    raise ValueError("Invalid video duration")
                duration = float(duration)
                if not math.isfinite(duration) or duration <= 0:
                    raise ValueError("Invalid video duration")
                video["duration"] = duration
                usage["output_video_duration"] = duration
                metadata["duration"] = duration
            if task.get("resolution"):
                metadata["resolution"] = str(task["resolution"])
            result = VideoGenerateResponse(
                provider_name=context.provider_code, provider_task_id=provider_task_id,
                model=context.model_id, created=task.get("created_at") or 0, videos=[video],
                usage=usage or None, provider_metadata=metadata)
        except (ValidationError, ValueError, TypeError) as exc:
            raise terminal_provider_result_exception(provider_task_id=provider_task_id,
                provider_status=status, message="RayiX任务成功但返回的视频结果无效") from exc
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + float(settings.RAYIX_POLL_TIMEOUT_SECONDS)
        while time.monotonic() < deadline:
            time.sleep(job.poll_after_seconds)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
            if job.state == "completed":
                return VideoGenerateResponse.model_validate(job.result)
        raise BusinessException("RayiX视频生成等待超时", 504)


rayix_video = RayixVideo()
