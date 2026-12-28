"""Repository regressions are offline; live checks belong in explicit tools."""
import socket

import pytest
from django.db.backends.base.base import BaseDatabaseWrapper


@pytest.fixture(autouse=True)
def offline_services(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError('Mock external network calls in repository regression tests')

    def deny_database(*args, **kwargs):
        raise AssertionError('Mock database access in repository regression tests')

    monkeypatch.setattr(socket.socket, 'connect', deny_network)
    monkeypatch.setattr(socket.socket, 'connect_ex', deny_network)
    monkeypatch.setattr(BaseDatabaseWrapper, 'ensure_connection', deny_database)
