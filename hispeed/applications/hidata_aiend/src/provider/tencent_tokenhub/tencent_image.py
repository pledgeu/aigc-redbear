"""Tencent TokenHub synchronous Hy Image adapters.

Official contract: https://cloud.tencent.com/document/product/1823/135745
"""

import math
import re
from copy import deepcopy
from urllib.parse import urlparse
from uuid import uuid4

import requests

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class TencentImage:
    READ_TIMEOUT = 600

    def submit_job(self, request, context):
        result = self.generate(request, context).model_dump(mode="json")
        identifier = result.get("provider_request_id") or f"sync-{uuid4().hex}"
        return ProviderJobResponse(
            state="completed", provider_task_id=identifier, result=result
        )

    def poll_job(self, identifier, provider_state, context):
        # Synchronous requests have no provider-side task lookup endpoint.
        # Common reuses its durable completed result; never repeat the paid POST.
        raise BusinessException(
            "同步腾讯图片结果需通过已保存的任务结果恢复，禁止重复提交", 503
        )

    MODELS = {"hy-image-3-0": "v3", "hy-image-3-5-preview": "v35"}
    V3_SIZES = [(2048 - i * 64, 512) for i in range(9)] + [
        (1472, 576),
        (1408, 640),
        (1344, 704),
        (1280, 768),
        (1216, 832),
        (1152, 896),
        (1088, 960),
        (1024, 1024),
    ]
    V3_SIZES += [(h, w) for w, h in V3_SIZES[:-1]] + [
        (768, 1024),
        (720, 1280),
        (1024, 768),
        (1280, 720),
    ]

    @classmethod
    def resolve_size(
        cls, size: str | None, ratio: str | None, version: str
    ) -> str | None:
        if size is None and ratio is None:
            return None  # Keep the documented prompt-dependent automatic size.
        ratio_value = 1.0
        if ratio:
            a, b = map(int, ratio.split(":"))
            ratio_value = a / b
        if size is None or size in {"1k", "2k", "4k"}:
            tier = size or "1k"
            if version == "v3":
                if tier != "1k":
                    raise BusinessException("Hy-Image-3.0仅支持1K面积档位", 400)
                w, h = min(
                    cls.V3_SIZES,
                    key=lambda item: abs(math.log(item[0] / item[1] / ratio_value)),
                )
            else:
                pixels = {"1k": 1024**2, "2k": 2048**2, "4k": 4096**2}[tier]
                w = math.floor(math.sqrt(pixels * ratio_value))
                h = math.floor(math.sqrt(pixels / ratio_value))
        else:
            match = re.fullmatch(r"(\d+)x(\d+)", size)
            if not match:
                raise BusinessException("腾讯图片size必须是1k/2k/4k或宽x高", 400)
            w, h = map(int, match.groups())
            if ratio and abs(w / max(h, 1) / ratio_value - 1) > 0.02:
                raise BusinessException("腾讯图片size与ratio不一致", 400)
        minimum, maximum, area = (
            (512, 2048, 1024**2) if version == "v3" else (256, 8192, 4096**2)
        )
        if not (minimum <= w <= maximum and minimum <= h <= maximum and w * h <= area):
            raise BusinessException("腾讯图片尺寸超出模型宽高或面积限制", 400)
        return f"{w}x{h}"

    @classmethod
    def build_payload(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> tuple[str, dict]:
        version = cls.MODELS.get(context.model_code)
        if version is None:
            raise BusinessException("不支持的腾讯图片模型", 400)
        if request.max_images != 1:
            raise BusinessException("腾讯图片接口每次仅支持生成1张图片", 400)
        if (
            request.negative_prompt
            or request.guidance_scale is not None
            or request.quality not in {None, "auto"}
        ):
            raise BusinessException(
                "腾讯图片不支持negative_prompt、guidance_scale或quality参数", 400
            )
        if request.output_format != "png":
            raise BusinessException(
                "腾讯图片接口不支持指定输出格式，请使用默认png", 400
            )
        if request.watermark:
            raise BusinessException(
                "腾讯自定义水印请通过provider_options.footnote传入", 400
            )
        if len(request.images) > (3 if version == "v3" else 16):
            raise BusinessException("参考图片数量超过当前模型或平台上限", 400)
        if version == "v3" and len(request.prompt) > 8192:
            raise BusinessException("Hy-Image-3.0提示词不能超过8192字符", 400)
        allowed = (
            {"footnote", "revise"}
            if version == "v3"
            else {
                "footnote",
                "history",
                "session",
                "generate_max_pixels",
                "resize_max_pixels",
                "use_search_tool",
            }
        )
        options = deepcopy(request.provider_options)
        if set(options) - allowed:
            raise BusinessException("腾讯图片包含不支持的provider_options参数", 400)
        footnote = options.get("footnote")
        if footnote is not None and (
            not isinstance(footnote, str) or len(footnote) > 16
        ):
            raise BusinessException("footnote必须是最多16字符的字符串", 400)
        if "revise" in options and not isinstance(options["revise"], bool):
            raise BusinessException("revise必须是布尔值", 400)
        for name in ("generate_max_pixels", "resize_max_pixels"):
            if name in options and (
                type(options[name]) is not int or options[name] <= 0
            ):
                raise BusinessException(f"{name}必须是正整数", 400)
        if "session" in options and (
            not isinstance(options["session"], str) or not options["session"].strip()
        ):
            raise BusinessException("session必须是非空字符串", 400)
        if "use_search_tool" in options:
            search = options["use_search_tool"]
            if (
                not isinstance(search, dict)
                or set(search) != {"value"}
                or type(search["value"]) is not bool
            ):
                raise BusinessException("use_search_tool必须是{value: true/false}", 400)
        payload = {"model": context.model_id}
        size = cls.resolve_size(request.size, request.ratio, version)
        if size:
            if "generate_max_pixels" in options:
                raise BusinessException(
                    "指定size/ratio时请勿同时传generate_max_pixels", 400
                )
            payload["size"] = size
        if request.seed is not None:
            # The input -1 means random; the Tencent API represents it as 0.
            payload["seed"] = max(0, request.seed)
        if version == "v3":
            payload["prompt"] = request.prompt
            if request.images:
                payload["images"] = request.images
        else:
            history = options.pop("history", [])
            if not isinstance(history, list) or any(
                not isinstance(m, dict)
                or m.get("role") not in {"user", "assistant", "tool"}
                for m in history
            ):
                raise BusinessException("history必须是腾讯messages历史消息数组", 400)
            if any(
                m.get("content") is not None and not isinstance(m["content"], list)
                for m in history
            ):
                raise BusinessException("history消息content必须是数组", 400)
            reference_count = len(request.images) + sum(
                1
                for m in history
                for part in (m.get("content") or [])
                if isinstance(part, dict) and part.get("type") == "image_url"
            )
            if reference_count > 20:
                raise BusinessException("当前参考图与编辑历史合计不能超过20张图片", 400)
            content = [{"type": "text", "text": request.prompt}]
            content += [
                {"type": "image_url", "image_url": {"url": url}}
                for url in request.images
            ]
            payload["messages"] = [*history, {"role": "user", "content": content}]
        payload.update(options)
        return version, payload

    @staticmethod
    def connection_config() -> tuple[str, str]:
        endpoint = (
            (
                get_env("TENCENT_TOKENHUB_ENDPOINT", "https://tokenhub.tencentmaas.com")
                or ""
            )
            .strip()
            .rstrip("/")
        )
        parsed = urlparse(endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise BusinessException(
                "TENCENT_TOKENHUB_ENDPOINT必须是HTTPS服务域名，不包含路径", 424
            )
        key = (get_env("TENCENT_TOKENHUB_API_KEY") or "").strip()
        if not key:
            raise BusinessException(
                "请配置TENCENT_TOKENHUB_API_KEY并开通所需模型的后付费", 424
            )
        return endpoint, key

    @staticmethod
    def provider_failure(
        status: int, payload: dict, request_id: str | None
    ) -> BusinessException:
        error = payload.get("error") or {}
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, int):
            code = str(code)
        code = (
            code
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", code)
            else None
        )
        message = {
            400: "腾讯图片请求参数不符合接口要求",
            401: "腾讯TokenHub API Key认证失败",
            403: "腾讯图片模型未开通或无访问权限",
            422: "腾讯图片内容审核未通过",
            429: "腾讯图片并发或额度限制已触发",
        }.get(status, "腾讯图片服务响应异常，已停止自动重复提交")
        if code == "content_filter":
            message = "腾讯图片内容审核未通过"
        if status == 402 and code in {"401007", "401008"}:
            message = "腾讯图片模型无可用免费额度且后付费未生效，请核对对应模型的后付费开通状态"
        if status == 402 and code == "403004":
            message = "腾讯TokenHub账号欠费，图片服务已被隔离；请管理员充值并在腾讯控制台重新启用服务后再试"
        if not request_id and isinstance(error, dict):
            request_id = error.get("request_id")
        return BusinessException(
            message,
            400 if status in {400, 422} or code == "content_filter" else 424,
            provider_error={
                "provider": "tencent_tokenhub",
                "status_code": status,
                "provider_error_code": code,
                "provider_request_id": request_id,
            },
        )

    def generate(
        self, request: ImageGenerateRequest, context: ProviderContext
    ) -> ImageGenerateResponse:
        version, params = self.build_payload(request, context)
        endpoint, key = self.connection_config()
        try:
            response = requests.post(
                f"{endpoint}/v1/wand/hunyuan-image/{version}-generation",
                json=params,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                timeout=(10, self.READ_TIMEOUT),
                allow_redirects=False,
            )
        except requests.RequestException:
            raise BusinessException(
                "腾讯图片连接异常或超时，已停止自动重复提交", 424
            ) from None
        request_id = response.headers.get("x-request-id")
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError()
        except ValueError:
            raise BusinessException("腾讯图片返回无效JSON响应", 424) from None
        request_id = payload.get("request_id") or request_id or payload.get("id")
        if response.status_code != 200 or payload.get("error"):
            raise self.provider_failure(response.status_code, payload, request_id)
        try:
            metadata = {
                "model_code": context.model_code,
                "size": params.get("size"),
                "url_expires_in_seconds": 43200,
            }
            if version == "v3":
                images = payload["data"]
            else:
                result = payload["choices"][0]["delta"]["image"]
                images = [
                    {k: result[k] for k in ("url", "width", "height") if k in result}
                ]
                history = payload.get("assembled_history", [])
                if not isinstance(history, list):
                    raise ValueError()
                metadata.update(
                    {
                        "assembled_history": history,
                        "history": params["messages"] + history,
                        "session": params.get("session"),
                    }
                )
            if (
                not isinstance(images, list)
                or len(images) != 1
                or any(
                    not isinstance(item, dict)
                    or not isinstance(item.get("url"), str)
                    or urlparse(item["url"]).scheme not in {"http", "https"}
                    or not urlparse(item["url"]).netloc
                    for item in images
                )
            ):
                raise ValueError()
            return ImageGenerateResponse(
                provider_name="tencent_tokenhub",
                provider_request_id=request_id,
                model=context.model_id,
                created=payload.get("created") or 0,
                images=images,
                usage=payload.get("tokenhub_usage") or payload.get("usage"),
                provider_metadata=metadata,
            )
        except (KeyError, IndexError, TypeError, ValueError):
            raise BusinessException(
                "腾讯未返回有效图片结果，已停止自动重复提交", 424
            ) from None


tencent_image = TencentImage()
