"""Private HiSpeed token and cost report by settlement completion date. No writes."""
import argparse
from datetime import date, datetime
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    period = parser.add_mutually_exclusive_group(required=True)
    period.add_argument("--day", type=date.fromisoformat, metavar="YYYY-MM-DD")
    period.add_argument("--month", type=lambda x: datetime.strptime(x, "%Y-%m").date(), metavar="YYYY-MM")
    parser.add_argument("--zone", default="Asia/Shanghai")
    parser.add_argument("--account-id", type=int, help="Restrict to a single verified application owner")
    args = parser.parse_args()
    try:
        from ..src.config.django_config import setup_django
        setup_django()
        from django.db import connections
        from ..src.service.hispeed_token_usage import report
        try:
            result = report(args.day or args.month, monthly=args.month is not None,
                            zone=args.zone, account_id=args.account_id)
        finally:
            connections.close_all()
    except Exception as error:
        parser.exit(1, f"Usage report incomplete ({type(error).__name__})\n")
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 3 if result["issue_counts"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
