"""Standalone maintenance entry point for production's existing worker architecture.

Run once from a five-minute scheduler, or use --interval 300 in a managed process.
This module does not import Celery or replace any generation worker.
"""
import argparse
import logging
import time

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=int, default=0)
    args = parser.parse_args()
    if args.interval and args.interval < 60:
        parser.error("interval must be at least 60 seconds")
    setup_django()
    from django.db import connections
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService
    while True:
        try:
            ProviderBalanceService.settle()
            ProviderBalanceService.notify_low_balances()
        except Exception:
            logging.exception("Supplier balance maintenance failed")
            if not args.interval:
                raise
        finally:
            connections.close_all()
        if not args.interval:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
