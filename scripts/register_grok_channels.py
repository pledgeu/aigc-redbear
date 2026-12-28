"""Initialize the local Grok catalog. Preview by default; run with --apply to save."""
import argparse
from copy import deepcopy

from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django


@transaction.atomic
def register(apply=False):
    from django.db import connection
    from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
    from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import _image_price, _video_price
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import GROK_ROUTES, FAMILY_NAMES, access_key, route_key
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User

    host = str(connection.settings_dict.get("HOST") or "")
    if apply and host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("此脚本只初始化本地联调目录")
    # Preserve existing ACLs and prices; new routes inherit the corresponding
    # channel's visibility. Fresh WaveSpeed catalogs use its existing account ACL.
    ws_hidden = list(User.objects.filter(account__in=["sfba", "test"]).values_list("id", flat=True)) if apply else []
    titles = {"ws-grok-video-1-5-reference": "Grok Video 1.5 多图参考",
              "ws-grok-image-2-0-edit": "Grok Image 2.0 图生图", "ws-grok-video-reference": "Grok Video 多图参考", "ws-grok-video-edit": "Grok Video 编辑",
              "ws-grok-video-extend": "Grok Video 延长"}
    for family, channels in GROK_ROUTES.items():
        for provider, codes in channels.items():
            for code in codes:
                video = "video" in code
                caps = get_model_capabilities(code)
                inputs = ["text"]
                if caps.get("max_reference_images"):
                    inputs.append("image")
                if caps.get("max_reference_videos"):
                    inputs.append("video")
                name = titles.get(code, FAMILY_NAMES[family]) + ("（WaveSpeed）" if provider == "wavespeed" else "")
                print(provider, code, ",".join(caps["modes"]))
                if not apply:
                    continue
                channel, _ = AiProvider.objects.get_or_create(code=provider, defaults={
                    "name": "API易" if provider == "apiyi" else "WaveSpeed", "status": 1, "provider_type": "api"})
                model = AiModel.objects.select_for_update().filter(code=code).first()
                if model and model.provider_id != channel.pk:
                    if provider != "apiyi" or model.provider.code != "spacex_ai":
                        raise ValueError(f"{code} 已属于其他服务商")
                    model.provider = channel
                    model.name = name
                    config = deepcopy(model.pricing_config or {})
                    if not video:
                        # Existing 1k/2k customer prices survive the migration.
                        # Add the intermediate tier for the local quote simulator.
                        from decimal import Decimal
                        for phase in ("quote_rule", "settlement_rule"):
                            for row in config.get(phase, {}).get("price_matrix", {}).values():
                                if "1k" in row and "2k" in row:
                                    row.setdefault("1.5k", str((Decimal(str(row["1k"])) + Decimal(str(row["2k"]))) / 2))
                    model.pricing_config = config
                    model.save(update_fields=["provider", "name", "pricing_config", "updated_at"])
                if not model:
                    label = dict(price_source="本地 Grok 联调测试价格", price_version="local-grok")
                    if video:
                        rates = {"480p": "0.35", "720p": "0.49", "1080p": "0.98"}
                        price = _video_price(rates, **label)
                        params = {"duration": 6, "resolution": "720p"}
                        if code.endswith("-extend"):
                            params.pop("resolution")
                    else:
                        price = _image_price({"1k": "0.35", "1.5k": "0.42", "2k": "0.49"}, **label)
                        params = {"max_images": 1, "output_format": "png"}
                    base = ("ws-" if provider == "wavespeed" else "") + ("grok-video" if video else "grok-image")
                    acl = SystemConfig.objects.filter(config_key=access_key(base), status=1).first()
                    if acl or provider == "wavespeed":
                        SystemConfig.objects.get_or_create(config_key=access_key(code), defaults={
                            "config_value": deepcopy(acl.config_value) if acl else {"hidden_user_ids": ws_hidden},
                            "status": 1, "is_public": False})
                    AiModel.objects.create(provider=channel, code=code, name=name, model_type="video" if video else "image",
                                           input_types=inputs, output_types=["video" if video else "image"],
                                           default_params=params, pricing_config=price, status=1)
        if apply:
            SystemConfig.objects.get_or_create(config_key=route_key(family), defaults={
                "config_value": {"primary_provider_code": "apiyi", "enabled_provider_codes": list(channels)},
                "is_public": False, "status": 1})
    if apply:
        from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
        transaction.on_commit(AiService.clear_catalog_cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    setup_django()
    register(args.apply)
