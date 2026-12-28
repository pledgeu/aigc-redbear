"""Expire private upload reservations and retry deletion, independent of Worker type.

From the repository root, with the target runtime's normal environment:
    python -m scripts.cleanup_open_uploads --limit 200

Schedule this command with an independent cron/timer (for example every five
minutes) in both Celery and Redis Stream deployments. Ticket creation also reaps
its owner's expired reservations, so missing cron does not permanently lock quota.
The command emits counts only, never signed URLs, credentials or storage paths.
"""
import argparse
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=200, help="Maximum reservations and deletion attempts per run (1..1000)")
    parser.add_argument("--user-id", type=int, default=None, help="Optionally limit maintenance to one owner")
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000 or args.user_id is not None and args.user_id <= 0:
        parser.error("limit must be 1..1000; user-id must be positive")
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service.open_upload_service import cleanup_expired_uploads
    print(json.dumps(cleanup_expired_uploads(user_id=args.user_id, limit=args.limit, purge_limit=args.limit), sort_keys=True))


if __name__ == "__main__":
    main()
