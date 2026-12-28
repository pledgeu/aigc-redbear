"""Price selected lanes; reserve Vidu's upper bound and settle its exact receipt."""
from copy import deepcopy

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
            return video.call_for_provider(video.provider_for_model(code), "POST", "/v1/pricing-estimate", json={**body,
                "pinned_lane_ids": selected, "include_all_channels": True, "strategy": "cost_first"})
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
                    if unavailable.status not in {502, 503}:
                        raise
                    continue
                if not isinstance(single, list) or len(single) != 1 or single[0].get("lane") != lane:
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
            lane = channel.get("lane")
            if lane not in lanes or lane in prices:
                raise Token6688Error("服务商返回的渠道范围与配置不一致", 502)
            prices[lane] = amount(channel.get("effective_total_rmb"))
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
    if code in video.ALL_MODELS and (body.sale.mode != "multiplier"
            or body.sale.multiplier != amount("1.6") or body.cost_config is not None):
        raise BusinessException("AI工坊视频统一按已选渠道最高成本 × 1.6，成本由供应商实时更新", 422)


def catalog_sample(code):
    """Admin inventory uses recorded costs; browsing never triggers a vendor quote."""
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
