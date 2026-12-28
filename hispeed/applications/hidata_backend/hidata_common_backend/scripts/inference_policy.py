"""Operator-only release review, accepted-usage export and explicit policy updates."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from uuid import UUID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    release = commands.add_parser("release")
    release.add_argument("model")
    usage = commands.add_parser("usage")
    usage.add_argument("--start", required=True, type=datetime.fromisoformat)
    usage.add_argument("--end", required=True, type=datetime.fromisoformat)
    for name in ["scope", "quotas"]:
        policy = commands.add_parser(name)
        if name == "scope":
            policy.add_argument("--key-id", type=UUID, required=True)
        policy.add_argument("--file", type=Path, required=True)
        policy.add_argument("--apply", action="store_true", help="Persist the next revision. Default is preview.")
    args = parser.parse_args()
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service import open_inference_operations as ops

    if args.command == "usage":
        for item in ops.usage_minutes(args.start, args.end):
            print(json.dumps(item, ensure_ascii=False))
        return
    if args.command == "release":
        result = ops.release(args.model)
    else:
        payload = json.loads(args.file.read_bytes())
        result = (ops.configure_scope(args.key_id, payload, apply=args.apply) if args.command == "scope"
                  else ops.configure_quotas(payload, apply=args.apply))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
