"""python -m scripts.register_vega [--apply]; preview by default."""
import argparse
import json

def main():
    parser = argparse.ArgumentParser(description="Vega Pro 1.0/1.5：每次生成100积分")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service.vega_catalog import register_vega
    print(json.dumps(register_vega(apply=args.apply), ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
