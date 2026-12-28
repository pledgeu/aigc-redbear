"""Obtain an exact-request quote; settlement uses the supplier's paid receipt."""
from copy import deepcopy

from applications.hidata_backend.hidata_common_backend.src.config.env import get_env
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import token6688 as api


def quoted_config(code, config, params, files, prompt, usd_cny_rate):
    if not config.get("enabled", True):
        return config
    if config.get("quote_rule", {}).get("strategy") != "provider_quote":
        raise BusinessException("MAGI 必须使用服务商实时成本计价", 503)
    values = {**params, "prompt": prompt, "images": [], "videos": [], "audios": []}
    seconds = 0
    try:
        for item in files:
            role = item.get("role")
            url = item.get("public_url")
            if role in {"reference_image", "first_frame", "last_frame"}:
                values["images"].append({"url": url or "", "role": role})
            elif role in {"reference_video", "reference_audio"}:
                raw_duration = item.get("duration")
                if role == "reference_video" and raw_duration is None:
                    raise api.Token6688Error("MAGI 参考视频缺少时长信息，请重新上传素材")
                # Current audio uploads do not always carry duration metadata.
                # Let the supplier inspect those files; never drop the audio.
                duration = api.amount(raw_duration) if raw_duration is not None else None
                if duration is not None and (duration <= 0 or (code == "magi-2-special" and duration < 2)):
                    raise api.Token6688Error("MAGI 参考音视频时长无效（特价版每段至少2秒）")
                if role == "reference_video":
                    values["videos"].append(url or "")
                    seconds += duration
                else:
                    values["audios"].append(url or "")
            else:
                raise api.Token6688Error("MAGI 不支持当前素材角色")
        body = api.build_body(code, values)
        if seconds:
            body["params"]["video_total_duration_sec"] = float(seconds)
        # Honour the same model override as AIEND.
        env_name = "TOKEN6688_MAGI_2_SPECIAL_MODEL" if code.endswith("special") else "TOKEN6688_MAGI_2_MODEL"
        body["model"] = get_env(env_name) or code
        response = api.request("POST", "/v1/pricing-estimate", json=body)
        cost = api.amount(response.get("effective_total_rmb"))
        ceiling = api.amount(response.get("max_effective_total_rmb", cost))
        if ceiling < cost:
            raise api.Token6688Error("MAGI 服务商估价上限无效", 502)
    except api.Token6688Error as exc:
        raise BusinessException(str(exc), exc.status) from exc
    result = deepcopy(config)
    # Reserve the fallback-channel ceiling; final cost is the actual receipt.
    rule = {"strategy": "provider_quote", "quote_amount_cny": str(ceiling),
            "usd_cny_rate": str(usd_cny_rate)}
    result.update(quote_rule=rule.copy(), settlement_rule=rule.copy())
    return result
