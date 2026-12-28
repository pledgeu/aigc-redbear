"""From the repository root: python -m scripts.register_wavespeed_grok [--apply]."""

import argparse
import json


def main():
    parser = argparse.ArgumentParser(description="注册WaveSpeed Grok；默认只读预览")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="原子写入模型、Canvas定价及sfba/test隐藏策略",
    )
    args = parser.parse_args()
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
        setup_django,
    )

    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service.wavespeed_grok_catalog import (
        register_wavespeed_grok,
    )

    print(
        json.dumps(
            register_wavespeed_grok(apply=args.apply), ensure_ascii=False, indent=2
        )
    )


if __name__ == "__main__":
    main()
