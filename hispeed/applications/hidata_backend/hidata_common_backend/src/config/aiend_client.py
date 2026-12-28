from typing import Any
import json
import re

import requests

from ..utils.outbound_tracing import traced_headers

from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import (
    SYNC_IMAGE_READ_TIMEOUT,
    job_poll_read_timeout,
    job_submit_read_timeout,
)

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)


from ..utils.inference_metrics import measure


class AiendClientError(Exception):
    """
    调用AIEND服务时产生的异常
    """

    def __init__(
        self,
        message: str,
        error_code: str = "AIEND_ERROR",
        status_code: int = 502,
        *,
        submission_rejected: bool = False,
        asset_preparing: bool = False,
        failover_allowed: bool = False,
        terminal_task_id: str | None = None,
        submission_uncertain: bool = False,
    ):
        super().__init__(message)

        self.message = message
        self.parameter: str | None = None
        self.error_code = error_code
        self.status_code = status_code
        self.submission_rejected = submission_rejected
        self.asset_preparing = asset_preparing
        self.failover_allowed = failover_allowed
        self.terminal_task_id = terminal_task_id
        self.submission_uncertain = submission_uncertain


class AiendClient:
    """
    AIEND内部服务调用客户端
    """

    TASK_TYPE_FAMILY = {
        "text_to_text": "text",
        "text_to_image": "image",
        "image_to_image": "image",
        "text_to_video": "video",
        "image_to_video": "video",
        "video_to_video": "video",
        "text_to_audio": "audio",
    }

    # 已完成统一入口改造的能力族
    FAMILY_ENDPOINTS = {
        "text": ("/hidata_aiend_text/generate"),
        "image": ("/hidata_aiend_image/generate"),
        "video": ("/hidata_aiend_video/generate"),
        "audio": ("/hidata_aiend_audio/generate"),
    }

    CONNECT_TIMEOUT = 10

    @staticmethod
    def _error_code(response_data: Any, default: str) -> str:
        data = response_data.get("data") if isinstance(response_data, dict) else None
        code = data.get("error_code") if isinstance(data, dict) else None
        if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", code):
            return code
        return default

    # 视频生成可能耗时较长
    READ_TIMEOUT = SYNC_IMAGE_READ_TIMEOUT

    def __init__(self):
        base_url = (settings.HIDATA_AIEND_SERVICE_URL or "").strip().rstrip("/")

        if not base_url:
            raise RuntimeError("HIDATA_AIEND_SERVICE_URL未配置")

        self.base_url = base_url

    @staticmethod
    def _normalize_code(value: str, field_name: str) -> str:
        """
        标准化编码字段
        """
        if not value:
            raise AiendClientError(
                message=f"{field_name}不能为空",
                error_code="INVALID_ARGUMENT",
                status_code=500,
            )

        return value.strip().lower()

    def _get_endpoint(self, task_type: str, provider_code: str) -> str:
        """
        根据任务类型映射能力族，
        并取得对应的AIEND统一接口地址。
        """
        task_type = self._normalize_code(task_type, "任务类型")

        provider_code = self._normalize_code(provider_code, "服务商编码")

        family = self.TASK_TYPE_FAMILY.get(task_type)

        if not family:
            raise AiendClientError(
                message=(f"AIEND暂不支持任务类型：{task_type}"),
                error_code=("UNSUPPORTED_TASK_TYPE"),
                status_code=400,
            )

        # 所有能力族均使用统一入口
        endpoint = self.FAMILY_ENDPOINTS.get(family)

        if not endpoint:
            raise AiendClientError(
                message=(f"AIEND暂未配置能力入口：{family}"),
                error_code=("UNSUPPORTED_AIEND_FAMILY"),
                status_code=500,
            )

        return endpoint

    @staticmethod
    def _extract_error_message(response_data: Any, default_message: str) -> str:
        """
        从AIEND响应中提取安全的错误信息
        """
        if not isinstance(response_data, dict):
            return default_message

        message = response_data.get("message")

        if not isinstance(message, str):
            return default_message

        message = message.strip()

        if not message:
            return default_message

        # 防止第三方异常内容过长
        return message[:500]

    @measure("aiend", "generate")
    def generate(
        self, task_type: str, provider_code: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """
        调用AIEND生成接口

        返回AIEND统一响应中的data字段。
        """
        endpoint = self._get_endpoint(task_type=task_type, provider_code=provider_code)
        return self._post(endpoint, payload)

    @measure("aiend", "route")
    def provider_job(self, payload: dict[str, Any]) -> dict[str, Any]:
        from applications.hidata_backend.hidata_common_backend.src.config.env import get_env

        secret = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
        if not secret:
            raise AiendClientError("AIEND内部服务认证未配置", "AIEND_INTERNAL_AUTH", 503)
        return self._post("/internal/provider-jobs", payload, secret)

    @measure("aiend", "image")
    def open_image(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        from applications.hidata_backend.hidata_common_backend.src.config.env import get_env

        secret = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
        if action not in {"generate", "probe"} or not secret:
            raise AiendClientError("图片执行服务未配置", "OPEN_IMAGE_CONFIGURATION",
                                   503, submission_rejected=True)
        return self._post("/internal/open-image/" + action, payload, secret)

    @measure("aiend", "media")
    def open_media(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        from .env import get_env
        secret = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
        if action not in {"probe", "job", "estimate", "catalog"} or not secret:
            raise AiendClientError("音视频执行服务未配置", "OPEN_MEDIA_CONFIGURATION", 503, submission_rejected=True)
        return self._post("/internal/open-media/" + action, payload, secret)

    def stream_chat(self, connection, payload, client_request_id):
        import json
        import re
        from .env import get_env
        secret = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
        if not secret:
            raise AiendClientError("聊天执行服务未配置", "CHAT_CONFIGURATION", 503, submission_rejected=True)
        try:
            with requests.Session() as client:
                client.trust_env = False
                with client.post(self.base_url + "/internal/open-media/chat/stream",
                                   json={"connection": connection, "payload": payload,
                                         "client_request_id": client_request_id},
                                   headers=traced_headers({"X-Service-Secret": secret, "Accept": "text/event-stream"}),
                                   timeout=(self.CONNECT_TIMEOUT, 620), stream=True, allow_redirects=False) as response:
                    if response.status_code != 200:
                        rejected = response.status_code in {400,401,402,403,404,422,429}
                        raw = bytearray()
                        for chunk in response.iter_content(4096):
                            raw.extend(chunk)
                            if len(raw) > 8192:
                                break
                        try:
                            data = json.loads(raw).get('data', {})
                            rejected = rejected or (isinstance(data, dict) and data.get('submission_rejected') is True)
                        except (ValueError, AttributeError):
                            pass
                        raise AiendClientError("聊天执行请求被拒绝", "CHAT_REJECTED", response.status_code,
                                               submission_rejected=rejected)
                    for raw in response.iter_lines():
                        line = raw.decode('utf-8') if isinstance(raw, bytes) else raw
                        if len(line) > 1024 * 1024:
                            raise ValueError("Stream frame too large")
                        if not line.startswith('data:'):
                            continue
                        data = line[5:].strip()
                        if data == '[DONE]':
                            return
                        value = json.loads(data)
                        if not isinstance(value, dict):
                            raise ValueError("Invalid stream frame")
                        if value.get('error'):
                            error = value['error']
                            parameter = error.get('param')
                            if not isinstance(parameter, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.\[\]]{0,99}', parameter):
                                parameter = None
                            failure = AiendClientError(
                                f"供应商拒绝聊天参数 {parameter}" if parameter else "聊天流中断，请查询原任务",
                                "CHAT_PARAMETER_REJECTED" if parameter else "CHAT_STREAM_INCOMPLETE",
                                error.get('status', 502), submission_rejected=error.get('submission_rejected') is True)
                            failure.parameter = parameter
                            raise failure
                        yield value
                    raise ValueError("Stream ended before DONE")
        except (requests.RequestException, ValueError, UnicodeError) as error:
            raise AiendClientError("聊天结果尚无法确认，请查询原任务", "CHAT_STREAM_INCOMPLETE", 502) from error

    @measure("aiend", "upload")
    def open_media_upload(self, connection, stream, filename, mime_type):
        from .env import get_env
        secret = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
        if not secret:
            raise AiendClientError("素材执行服务未配置", "OPEN_MEDIA_CONFIGURATION", 503)
        return self._post("/internal/open-media/upload", {"connection": connection}, secret,
                          files={"file": (filename, stream, mime_type)})

    def describe_models(self, models: list[dict[str, str]]) -> dict[str, Any]:
        from applications.hidata_backend.hidata_common_backend.src.config.env import get_env

        secret = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
        if not secret:
            raise AiendClientError("模型执行服务未配置", "MODEL_READINESS_CONFIGURATION", 503)
        return self._post("/internal/model-readiness", {"models": models}, secret)

    def _post(self, endpoint: str, payload: dict[str, Any], secret: str = "", *, files=None) -> dict[str, Any]:

        url = f"{self.base_url}{endpoint}"
        read_timeout = self.READ_TIMEOUT
        if endpoint in {"/internal/open-image/probe", "/internal/model-readiness"}:
            read_timeout = 20
        if endpoint.startswith("/internal/open-media/"):
            read_timeout = 30
        if endpoint == "/internal/open-media/upload":
            read_timeout = 120
        if endpoint == "/internal/provider-jobs":
            read_timeout = (job_poll_read_timeout(payload.get("model")) if payload.get("action") == "poll"
                            else job_submit_read_timeout(payload.get("model")))

        try:
            response = requests.post(
                url=url,
                **({"data": {"connection": json.dumps(payload["connection"])}, "files": files}
                   if files else {"json": payload}),
                headers=traced_headers({
                    "Accept": "application/json",
                    **({} if files else {"Content-Type": "application/json"}),
                    **({"X-Service-Secret": secret} if secret else {}),
                }),
                # Requests otherwise follows a 307/308 by sending the paid POST again.
                allow_redirects=False,
                proxies={"http": "", "https": "", "all": ""},
                timeout=(
                    self.CONNECT_TIMEOUT,
                    read_timeout,
                ),
            )

        except requests.ConnectTimeout as exc:
            raise AiendClientError(
                message="连接AIEND服务超时",
                error_code="AIEND_CONNECT_TIMEOUT",
                status_code=504,
            ) from exc

        except requests.ReadTimeout as exc:
            raise AiendClientError(
                message="等待AIEND生成结果超时",
                error_code="AIEND_READ_TIMEOUT",
                status_code=504,
            ) from exc

        except requests.ConnectionError as exc:
            raise AiendClientError(
                message="无法连接AIEND服务",
                error_code="AIEND_CONNECTION_ERROR",
                status_code=502,
            ) from exc

        except requests.RequestException as exc:
            raise AiendClientError(
                message="调用AIEND服务失败",
                error_code="AIEND_REQUEST_ERROR",
                status_code=502,
            ) from exc

        if 300 <= response.status_code < 400:
            raise AiendClientError("AIEND 返回非预期重定向，执行结果待核实", "AIEND_REDIRECT", 502)

        try:
            response_data = response.json()

        except ValueError as exc:
            raise AiendClientError(
                message="AIEND返回了非JSON响应",
                error_code="AIEND_INVALID_RESPONSE",
                status_code=502,
            ) from exc

        evidence = response_data.get("data") if isinstance(response_data, dict) else None
        uncertain = isinstance(evidence, dict) and (
            evidence.get("submission_uncertain") is True or bool(evidence.get("provider_task_id")))
        if endpoint == "/internal/provider-jobs" and isinstance(response_data, dict):
            if not response.ok and isinstance(evidence, dict) and evidence.get("task_outcome"):
                identifier = payload.get("provider_task_id")
                if (payload.get("action") == "poll" and isinstance(identifier, str) and identifier
                        and response.status_code in {400, 422, 424}
                        and response_data.get("success") is False and response_data.get("code") == response.status_code
                        and not evidence.get("submission_uncertain") and not evidence.get("submission_rejected")
                        and evidence.get("provider_task_id") == identifier
                        and evidence["task_outcome"] in ("failed", "unusable")):
                    if evidence["task_outcome"] == "unusable":
                        raise AiendClientError("上游已完成但回执不可用", "INVALID_PROVIDER_OUTPUT", 502,
                                               terminal_task_id=identifier)
                    raise AiendClientError(
                        self._extract_error_message(response_data, "上游任务失败"),
                        "PROVIDER_FAILED", 422, terminal_task_id=identifier,
                    )
                raise AiendClientError("供应商任务身份或状态待核对", "PROVIDER_UNCONFIRMED", 502)

        if not response.ok:
            message = self._extract_error_message(
                response_data=response_data, default_message=("AIEND服务请求失败")
            )

            raise AiendClientError(
                message=message,
                error_code=self._error_code(response_data, f"AIEND_HTTP_{response.status_code}"),
                status_code=response.status_code,
                submission_uncertain=uncertain,
                failover_allowed=(isinstance(response_data, dict)
                                  and isinstance(response_data.get("data"), dict)
                                  and response_data["data"].get("failover_allowed") is True),
                submission_rejected=(
                    isinstance(response_data, dict)
                    and isinstance(response_data.get("data"), dict)
                    and response_data["data"].get("submission_rejected") is True
                ),
                asset_preparing=(
                    isinstance(response_data, dict)
                    and isinstance(response_data.get("data"), dict)
                    and response_data["data"].get("asset_preparing") is True
                ),
            )

        if not isinstance(response_data, dict):
            raise AiendClientError(
                message="AIEND响应结构不正确",
                error_code="AIEND_INVALID_RESPONSE",
                status_code=502,
            )

        # AIEND目前可能在HTTP 200中返回业务失败，
        # 因此还需要检查success和code字段
        success = response_data.get("success")

        code = response_data.get("code")

        if success is not True or code != 200:
            message = self._extract_error_message(
                response_data=response_data, default_message=("AIEND生成任务执行失败")
            )

            raise AiendClientError(
                message=message,
                error_code=self._error_code(response_data, f"AIEND_BUSINESS_{code or 'ERROR'}"),
                status_code=code if type(code) is int and 400 <= code <= 599 else 502,
                submission_uncertain=uncertain,
                failover_allowed=(isinstance(response_data.get("data"), dict)
                                  and response_data["data"].get("failover_allowed") is True),
                submission_rejected=(
                    isinstance(response_data.get("data"), dict)
                    and response_data["data"].get("submission_rejected") is True
                ),
                asset_preparing=(
                    isinstance(response_data.get("data"), dict)
                    and response_data["data"].get("asset_preparing") is True
                ),
            )

        data = response_data.get("data")

        if not isinstance(data, dict):
            raise AiendClientError(
                message="AIEND响应缺少有效data字段",
                error_code="AIEND_INVALID_DATA",
                status_code=502,
            )

        return data


aiend_client = AiendClient()
