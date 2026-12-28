from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from applications.hidata_backend.hidata_common_backend.src.service import (
    billing_read_snapshot as service,
)


def test_postgres_read_uses_single_readonly_snapshot(monkeypatch):
    cursor = Mock()
    connection = SimpleNamespace(
        in_atomic_block=False, vendor="postgresql", cursor=lambda: nullcontext(cursor)
    )
    monkeypatch.setattr(service, "connection", connection)
    atomic = Mock(return_value=nullcontext())
    monkeypatch.setattr(service.transaction, "atomic", atomic)

    @service.consistent_billing_read
    def read():
        cursor.execute.assert_called_once_with(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
        )
        return "snapshot"

    assert read() == "snapshot"
    atomic.assert_called_once_with()


def test_nested_settlement_keeps_its_existing_transaction(monkeypatch):
    monkeypatch.setattr(service, "connection", SimpleNamespace(in_atomic_block=True))
    atomic = Mock(side_effect=AssertionError("must not change settlement transaction"))
    monkeypatch.setattr(service.transaction, "atomic", atomic)
    assert service.consistent_billing_read(lambda: 7)() == 7
    atomic.assert_not_called()
