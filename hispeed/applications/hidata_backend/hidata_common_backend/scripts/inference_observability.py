"""Private read-only reports. Receives no API keys and publishes no HTTP routes."""
import argparse
from datetime import date, datetime
import json
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="report")
    logs = commands.add_parser("logs", help="Read standard input, one JSON log record per line")
    logs.add_argument("--start", required=True, type=datetime.fromisoformat)
    logs.add_argument("--end", required=True, type=datetime.fromisoformat)
    queue = commands.add_parser("runtime")
    queue.add_argument("--minutes", type=int, default=60)
    queue.add_argument("--redis", action="store_true", help="Also read Redis INFO clients")
    for item in (logs, queue):
        item.add_argument("--worker-slots", type=int)
    finance = commands.add_parser("finance", help="Restricted daily contribution estimate, no cash revenue claims")
    finance.add_argument("--day", type=date.fromisoformat, required=True)
    finance.add_argument("--zone", default="Asia/Shanghai")
    options = parser.parse_args()
    try:
        if options.report == "logs":
            from ..src.utils.inference_rollup import aggregate
            result = aggregate(sys.stdin.buffer, start=options.start, end=options.end, worker_slots=options.worker_slots)
        else:
            from ..src.config.django_config import setup_django
            setup_django()
            from django.db import connections
            from ..src.service.inference_health import snapshot, contribution, cache_pressure
            try:
                if options.report == "runtime":
                    result = snapshot(minutes=options.minutes, worker_slots=options.worker_slots)
                    if options.redis:
                        from ..src.utils.redis_util import redis_util
                        try:
                            result["cache"] = cache_pressure(redis_util.client)
                        finally:
                            redis_util.close()
                else:
                    from ..src.service.hispeed_reconciliation import reconcile
                    result = contribution(reconcile(options.day, zone=options.zone, limit=0))
            finally:
                connections.close_all()
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))
    except Exception as error:
        parser.exit(1, f"Report incomplete ({type(error).__name__})\n")
    return 3 if result.get("issue_counts") or result.get("rejected_lines") else 0


if __name__ == "__main__":
    raise SystemExit(main())
