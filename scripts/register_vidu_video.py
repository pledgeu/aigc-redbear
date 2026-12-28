"""Register the six Bailian Vidu video routes in the selected business database."""

import argparse

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import (
    RUNTIME_MODEL_PRICING_CONFIGS,
)


def register(*, apply: bool) -> None:
    from django.db import transaction

    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
        AiModel,
        AiProvider,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import (
        AiService,
    )

    with transaction.atomic():
        provider = AiProvider.objects.get(code="alibailian", status=1)
        for tier in ("Pro", "Turbo"):
            for suffix, label in (
                ("t2v", "文生视频"),
                ("i2v", "首帧"),
                ("first-last", "首尾帧"),
            ):
                code = f"vidu-q3-{tier.lower()}-{suffix}"
                defaults = dict(
                    provider=provider,
                    model_type="video",
                    name=f"Vidu Q3 {tier} {label}",
                    input_types=["text"] if suffix == "t2v" else ["text", "image"],
                    output_types=["video"],
                    default_params={
                        "resolution": "720p",
                        "duration": 5,
                        "generate_audio": False,
                    },
                    pricing_config=RUNTIME_MODEL_PRICING_CONFIGS[code],
                    status=1,
                )
                if suffix == "t2v":
                    defaults["default_params"]["ratio"] = "16:9"
                if apply:
                    model, created = AiModel.objects.get_or_create(
                        code=code, defaults=defaults
                    )
                else:
                    model = AiModel.objects.filter(code=code).first()
                    created = False
                if model and (
                    model.provider_id != provider.id or model.model_type != "video"
                ):
                    raise ValueError(f"模型编码冲突：{code}")
                print(code, "created" if created else "existing" if model else "new")
        if apply:
            transaction.on_commit(AiService.clear_catalog_cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="写入缺少的模型，保留已有定价和状态"
    )
    args = parser.parse_args()
    setup_django()
    register(apply=args.apply)
