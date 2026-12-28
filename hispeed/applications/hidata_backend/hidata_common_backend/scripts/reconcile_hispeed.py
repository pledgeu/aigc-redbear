"""Emit a read-only reconciliation report to stdout on an authorized database."""
import argparse
from datetime import date
import json
from zoneinfo import ZoneInfoNotFoundError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--zone", default="Asia/Shanghai")
    parser.add_argument("--stale-minutes", default=15, type=int)
    parser.add_argument("--limit", default=100, type=int, help="Maximum issue examples, 0..1000")
    args = parser.parse_args()
    try:
        from ..src.config.django_config import setup_django
        setup_django()
        from django.db import connections
        from ..src.service.hispeed_reconciliation import reconcile

        try:
            report = reconcile(args.day, zone=args.zone, stale_minutes=args.stale_minutes, limit=args.limit)
        finally:
            connections.close_all()
    except (ValueError, ZoneInfoNotFoundError):
        parser.error("Invalid accounting parameters or stored values")
    except Exception as exc:
        parser.exit(1, f"Reconciliation incomplete ({type(exc).__name__})\n")
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return 3 if report["issue_counts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
