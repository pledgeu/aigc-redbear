"""Price selected lanes; reserve Vidu's upper bound and settle its exact receipt."""
from copy import deepcopy
from decimal import Decimal

from applications.hidata_backend.shared.providers import token6688_video as video
from applications.hidata_backend.shared.providers.token6688 import Token6688Error, amount
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def quoted_config(code, config, params, files, prompt, usd_cny_rate):
    values = {**params, "prompt": prompt, "images": [], "videos": [], "audios": []}
    options = dict(params.get("provider_options") or {})
    options.pop("_quoted_lane_ids", None)
    options.update(videos_durations=[], audios_durations=[])
    values["provider_options"] = options
    try:
        for item in files:
            role = item.get("role")
            url = item.get("public_url") or ""
            if not url and item.get("storage_path"):
                # Production keeps private object keys in task snapshots and
                # signs them only when needed. Pricing needs the same access
                # URL as submission, without persisting a temporary signature.
                from types import SimpleNamespace
                from .files_service import FileService
                record = SimpleNamespace(**{**item, "storage_type": item.get("storage_type") or "oss",
                                           "metadata": item.get("metadata") or {}})
                url = FileService.build_access_url(record) or ""
            if role in {"first_frame", "last_frame", "reference_image"}:
                values["images"].append({"url": url, "role": role})
            elif role in {"input_video", "reference_video", "reference_audio"}:
                field = "audios" if role == "reference_audio" else "videos"
                values[field].append(url)
                options[f"{field}_durations"].append(item.get("duration"))
            else:
                raise Token6688Error("当前视频模型不支持该素材角色")
        body = video.build_body(code, values)
        lanes = body["params"].pop("lane_ids")
        def estimate(selected):
            result = video.call_for_provider(video.provider_for_model(code), "POST", "/v1/pricing-estimate", json={**body,
                "pinned_lane_ids": selected, "include_all_channels": True, "strategy": "cost_first"})
            if not isinstance(result, dict):
                raise Token6688Error("服务商未返回有效报价", 502)
            return result
        try:
            response = estimate(lanes)
        except Token6688Error as exc:
            if code in video.STABLE_MODELS:
                # An unpriced selected lane may be the most expensive one.
                # Do not turn a partial supplier outage into a lower tariff.
                raise
            if len(lanes) < 2 or exc.status not in {502, 503}:
                raise
            # Read-only probes isolate unavailable lanes. Only successfully
            # priced lanes enter the signed snapshot and the later submission.
            channels = []
            for lane in lanes:
                try:
                    single = estimate([lane]).get("channels")
                except Token6688Error as unavailable:
                    if unavailable.upstream_status != 422 or unavailable.error_code != "pinned_channel_unavailable":
                        raise
                    continue
                if not isinstance(single, list) or len(single) != 1 or not isinstance(single[0], dict) or single[0].get("lane") != lane:
                    raise Token6688Error("服务商单渠道报价范围无效", 502)
                channels.extend(single)
            if not channels:
                raise exc
            lanes = [channel["lane"] for channel in channels]
            response = {"channels": channels}
        channels = response.get("channels")
        if not isinstance(channels, list) or not channels:
            raise Token6688Error("服务商未返回所选渠道价格，暂不能报价", 502)
        prices = {}
        for channel in channels:
            lane = channel.get("lane") if isinstance(channel, dict) else None
            if lane not in lanes or lane in prices:
                raise Token6688Error("服务商返回的渠道范围与配置不一致", 502)
            prices[lane] = amount(channel.get("effective_total_rmb"))
        # A successful batch estimate can omit a temporarily unavailable
        # channel. Only a specific, independent rejection permits exclusion.
        # Fail closed on transport errors, malformed quotes or changed prices.
        for lane in set(lanes) - prices.keys():
            try:
                estimate([lane])
            except Token6688Error as exc:
                if exc.upstream_status == 422 and exc.error_code == "pinned_channel_unavailable":
                    lanes = [candidate for candidate in lanes if candidate != lane]
                    continue
                raise
            raise Token6688Error("所选渠道报价发生变化，请重新报价", 503)
        if set(prices) != set(lanes) or any(p <= 0 for p in prices.values()):
            raise Token6688Error("所选渠道报价不完整，不能确定最高成本", 503)
        highest = max(prices.values())
        reserve = highest
        if code == "token6688-viduq4":
            # Vidu advertises fixed_amount but its real BB6 receipts exceed
            # effective_total_rmb. The documented freeze limit is a reserve,
            # never an actual cost or a fixed selling price.
            if set(lanes) != {"viduq4@BB6:default"}:
                raise Token6688Error("Vidu 实扣结算须为已核实的单一 BB6 渠道", 503)
            reserve = amount(response.get("required_freeze_rmb"))
            if reserve < highest:
                raise Token6688Error("Vidu 预冻结上限低于渠道估价，暂停报价", 503)
    except Token6688Error as exc:
        if exc.error_code == "pinned_channel_unavailable":
            raise BusinessException("当前视频线路暂不可用，请切换模型或稍后再试。", 503) from exc
        raise BusinessException(str(exc), exc.status) from exc
    result = deepcopy(config)
    # Rebuild the authoritative rule so stale admin overrides cannot change
    # the selected-lane maximum or Vidu's verified single-lane receipt policy.
    rule = {"strategy": "provider_quote", "sale_basis": "selected_channel_max",
            "quote_amount_cny": str(highest), "usd_cny_rate": str(usd_cny_rate),
            "channel_costs_cny": {lane: str(cost) for lane, cost in prices.items()}}
    result.update(currency="CNY", cost_basis="effective", quote_rule=rule.copy(), settlement_rule=rule.copy())
    if code == "token6688-viduq4":
        result["quote_rule"].update(quote_amount_cny=str(reserve), sale_basis="actual_receipt")
        result["settlement_rule"]["sale_basis"] = "actual_receipt"
        snapshot = result.setdefault("provider_price_snapshot", {})
        snapshot.update(billing_basis="single_selected_channel_actual_receipt",
            estimated_cost_cny=str(highest), reserved_cost_cny=str(reserve),
            quote_cost_kind="reservation_upper_bound")
    return result


def validate_tariff(code, body):
    from applications.hidata_backend.shared.providers import dreamkey, hispeed
    if code == hispeed.CODE and (
        body.sale.mode != "multiplier" or body.sale.multiplier != Decimal(hispeed.SALE["multiplier"])
        or body.cost_config is not None
    ):
        raise BusinessException("HiSpeed 按实际积分回执原价结算，仅支持倍率 1，不能覆盖成本", 422)
    if code == dreamkey.CODE and (body.sale.mode != "multiplier" or body.sale.multiplier != Decimal("1.6") or body.cost_config is not None):
        raise BusinessException("DreamKey Seedance 2.5按折后Token成本×1.6定价，不支持成本覆盖", 422)
    from applications.hidata_backend.shared.providers import nano_banana_3
    if code in nano_banana_3.CODES and (body.sale.mode != "multiplier" or body.sale.multiplier != 1 or body.cost_config is not None):
        raise BusinessException("Nano Banana 3按WaveSpeed成本价销售，不支持额外倍率或成本覆盖", 422)
    from applications.hidata_backend.shared.providers import happywan
    if (code in video.ALL_MODELS or code in happywan.MODEL_CODES) and (body.sale.mode != "multiplier"
            or body.sale.multiplier != amount(happywan.SALE["multiplier"] if code in happywan.MODEL_CODES else "1.6") or body.cost_config is not None):
        if code in happywan.MODEL_CODES:
            raise BusinessException("HappyWan标准/快速版按百炼官方成本8折定价，输入与输出分别计费", 422)
        raise BusinessException("AI工坊视频统一按已选渠道最高成本 × 1.6，成本由供应商实时更新", 422)


def catalog_sample(code):
    """Admin inventory uses recorded costs; browsing never triggers a vendor quote."""
    from applications.hidata_backend.shared.providers import happywan
    if code in happywan.MODEL_CODES:
        from decimal import ROUND_CEILING
        cost = amount(happywan.pricing(code)["quote_rule"]["price_per_second"]["480p"]) * 5
        sale = cost * amount(happywan.SALE["multiplier"])
        return {"params": {"resolution": "480p", "duration": 5, "mode": "text-to-video"},
                "cost_cny": str(cost), "sale_cny": str(sale),
                "points": int((sale * 100).to_integral_value(rounding=ROUND_CEILING)), "source": "official_price_discount"}
    if code not in video.ALL_MODELS:
        return None
    from decimal import ROUND_CEILING
    samples = video.ALL_MODELS[code]["price_samples"]
    first = samples[0]
    fields = ("resolution", "duration", "mode", "quality")
    cost = max(amount(s["cost_cny"]) for s in samples if all(s[f] == first[f] for f in fields))
    sale = cost * amount("1.6")
    receipt_samples = video.ALL_MODELS[code].get("verified_receipts", [])
    if receipt_samples:
        sample = receipt_samples[0]
        cost = amount(sample["actual_cost_cny"])
        sale = cost * amount("1.6")
        return {"params": {f: sample[f] for f in fields}, "cost_cny": str(cost), "sale_cny": str(sale),
                "points": int((sale * 100).to_integral_value(rounding=ROUND_CEILING)),
                "source": "verified_receipt", "task_id": sample["task_id"]}
    return {"params": {f: first[f] for f in fields}, "cost_cny": str(cost), "sale_cny": str(sale),
            "points": int((sale * 100).to_integral_value(rounding=ROUND_CEILING)), "source": "recorded_sample"}
