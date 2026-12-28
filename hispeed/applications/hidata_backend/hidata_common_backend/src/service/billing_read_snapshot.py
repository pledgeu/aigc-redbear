"""One committed snapshot for financial pages with counts, rows and summaries."""

from functools import wraps

from django.db import connection, transaction


def consistent_billing_read(function):
    @wraps(function)
    def read(*args, **kwargs):
        # Settlement/recovery callers already own their transaction and locks.
        # Do not change that transaction's isolation or read/write permissions.
        if connection.in_atomic_block:
            return function(*args, **kwargs)
        with transaction.atomic():
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
                    )
            return function(*args, **kwargs)

    return read
