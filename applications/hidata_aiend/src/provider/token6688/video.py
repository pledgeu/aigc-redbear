"""Selected video lanes share MAGI's durable task and receipt protocol."""
import logging
from copy import deepcopy

from applications.hidata_aiend.src.provider.token6688.magi_video import MagiVideo
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import token6688_video as video
from applications.hidata_backend.shared.providers.token6688 import Token6688Error, amount


class TokenVideo(MagiVideo):
    label = "AI工坊视频"
    provider_code = video.PROVIDER
    sequential_retry = True

    def _receipt_usage(self, task, context):
        receipt = task.get("usage") if isinstance(task.get("usage"), dict) else {}
        billing = task.get("billing") if isinstance(task.get("billing"), dict) else {}
        lane = task.get("channel_id")
        if lane and lane not in video.ALL_MODELS[context.model_code]["channels"]:
            raise Token6688Error("实扣回执渠道不在所选范围内", 502)
        result = {"provider_channel_id": lane} if lane else {}
        raw = task.get("actual_cost_micro_usd", billing.get("actual_cost_micro_usd"))
        if raw is not None:
            result["provider_cost_usd"] = str(amount(raw) / 1000000)
        if billing.get("credits_per_usd") is not None:
            result["provider_credits_per_usd"] = str(amount(billing["credits_per_usd"]))
        if billing.get("actual_cost_credits") is not None:
            cost, source = amount(billing["actual_cost_credits"]), "billing.actual_cost_credits"
        elif receipt.get("cost_rmb") is not None:
            cost, source = amount(receipt["cost_rmb"]), "usage.cost_rmb"
        elif raw is not None and amount(billing.get("credits_per_usd")) > 0:
            cost = amount(raw) / 1000000 * amount(billing["credits_per_usd"])
            source = "billing.actual_cost_micro_usd*credits_per_usd"
        else:
            raise Token6688Error("缺少账户实扣金额或供应商换算率", 502)
        result.update(provider_cost_cny=str(cost), provider_cost_source=source)
        return result

    @staticmethod
    def build_params(request, context):
        try:
            body = video.build_body(context.model_code, request.model_dump())
            if context.model_id != body["model"]:
                raise Token6688Error("视频模型路由与已选渠道配置不一致")
            return body
        except Token6688Error as exc:
            raise BusinessException(str(exc), exc.status) from exc

    @classmethod
    def _request(cls, method, path, **kwargs):
        body = kwargs.get("json") or {}
        lanes = body.get("params", {}).get("lane_ids", [])
        retry_lanes = cls.sequential_retry and method == "POST" and path == "/v1/media/generate" and str(body.get("model", "")).startswith("seedance-2-5-")
        selected = lanes if retry_lanes else [None]
        for index, lane in enumerate(selected):
            request_kwargs = kwargs
            if lane is not None:
                request_kwargs = {**kwargs, "json": deepcopy(body)}
                request_kwargs["json"]["params"]["lane_ids"] = [lane]
            try:
                return video.call_for_provider(cls.provider_code, method, path, **request_kwargs)
            except Token6688Error as exc:
                logging.getLogger(__name__).warning(
                    "video provider failure model=%s lane=%s http=%s code=%s uncertain=%s message=%s",
                    body.get("model"), lane, exc.upstream_status, exc.error_code, exc.uncertain, exc,
                )
                terminal = any(word in str(exc.error_code or "").lower() for word in
                    ("content", "policy", "moderation", "sensitive", "invalid", "parameter", "privacy"))
                received_failure = isinstance(exc.upstream_status, int) and 500 <= exc.upstream_status <= 599
                safe_next = not terminal and ((not exc.uncertain and exc.status == 503) or received_failure)
                if retry_lanes and safe_next and index + 1 < len(selected):
                    continue
                raise BusinessException(str(exc), exc.status,
                    submission_rejected=method == "POST" and not exc.uncertain,
                    provider_error={"provider_code": cls.provider_code, "submission_uncertain": exc.uncertain,
                        "upstream_http_status": exc.upstream_status, "error_code": exc.error_code,
                        "phase": "provider_submit" if method == "POST" else "provider_poll"}) from exc


token_video = TokenVideo()


class StableTokenVideo(TokenVideo):
    label = "视频稳定"
    provider_code = video.STABLE_PROVIDER
    # The gateway performs failover within the complete eligible lane set.
    # A lost paid-submit response must never cause another POST from the application.
    sequential_retry = False


stable_token_video = StableTokenVideo()
