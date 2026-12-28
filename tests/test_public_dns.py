"""Development Fake-IP resolution stays bounded and validates both TLS sources."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BoundedSemaphore, Event, Lock
from types import SimpleNamespace

import pytest
import requests

from applications.shared import public_dns as dns


@pytest.fixture
def local_dns(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("HISPEED_LOCAL_DOH", "true")
    monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("198.18.0.1", 443))])
    executor = ThreadPoolExecutor(max_workers=4)
    monkeypatch.setattr(dns, "_resolver", executor, raising=False)
    monkeypatch.setattr(dns, "_resolution_slots", BoundedSemaphore(2), raising=False)
    dns._resolve.cache_clear()
    yield
    executor.shutdown(wait=True, cancel_futures=True)
    dns._resolve.cache_clear()


def install_resolver(monkeypatch, lookup):
    class Session:
        trust_env = True
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, endpoint, **kwargs):
            assert self.trust_env is False
            assert kwargs["timeout"] == (3, 5)
            assert kwargs["headers"] == {"Accept": "application/dns-json"}
            values = lookup(endpoint, kwargs["params"]["name"])
            class Response:
                def raise_for_status(self): pass
                def json(self): return {"Answer": [{"type": 1, "data": value} for value in values]}
            return Response()
    monkeypatch.setattr(requests, "Session", Session)


def test_two_tls_resolvers_start_together_and_preserve_primary_selection(local_dns, monkeypatch):
    entered = Barrier(2)
    calls = []
    def lookup(endpoint, host):
        calls.append((endpoint, host))
        entered.wait(timeout=0.25)
        return {"93.184.216.34"} if "dns.google" in endpoint else {"1.1.1.1"}
    install_resolver(monkeypatch, lookup)
    assert dns.public_addresses("media.example.test") == ["93.184.216.34"]
    assert len(calls) == 2


@pytest.mark.parametrize("private_source", ["dns.google", "cloudflare-dns.com"])
def test_waits_for_both_and_rejects_either_private_answer(local_dns, monkeypatch, private_source):
    public_entered, release = Event(), Event()
    def lookup(endpoint, host):
        if private_source in endpoint:
            return {"127.0.0.1"}
        public_entered.set()
        assert release.wait(1)
        return {"93.184.216.34"}
    install_resolver(monkeypatch, lookup)
    with ThreadPoolExecutor(max_workers=1) as caller:
        result = caller.submit(dns.public_addresses, "private.example.test")
        try:
            assert public_entered.wait(1)
            assert not result.done()
        finally:
            release.set()
        with pytest.raises(ValueError, match="non-public"):
            result.result(timeout=1)


@pytest.mark.parametrize("failure", ["timeout", "both-timeout", "private-with-timeout", "empty", "invalid-address"])
def test_outage_fallback_never_overrides_an_unsafe_answer(local_dns, monkeypatch, failure):
    def lookup(endpoint, host):
        if "dns.google" in endpoint or failure == "both-timeout":
            raise requests.ConnectTimeout("resolver unavailable")
        return {"127.0.0.1"} if failure == "private-with-timeout" else set() if failure == "empty" else {"invalid"} if failure == "invalid-address" else {"1.1.1.1"}
    install_resolver(monkeypatch, lookup)
    if failure == "timeout":
        assert dns.public_addresses("outage.example.test") == ["1.1.1.1"]
    else:
        with pytest.raises(ValueError):
            dns.public_addresses("outage.example.test")


def test_capacity_is_two_resolutions_four_requests_without_queued_overflow(local_dns, monkeypatch):
    four_started, release, guard = Event(), Event(), Lock()
    calls = []
    def lookup(endpoint, host):
        with guard:
            calls.append((endpoint, host))
            if len(calls) == 4:
                four_started.set()
        assert release.wait(1)
        return {"1.1.1.1"}
    install_resolver(monkeypatch, lookup)
    with ThreadPoolExecutor(max_workers=2) as callers:
        first = callers.submit(dns.public_addresses, "one.example.test")
        second = callers.submit(dns.public_addresses, "two.example.test")
        try:
            assert four_started.wait(1)
            with pytest.raises(ValueError, match="busy"):
                dns.public_addresses("three.example.test")
            assert len(calls) == 4
        finally:
            release.set()
        assert first.result(timeout=1) == second.result(timeout=1) == ["1.1.1.1"]
    assert dns.public_addresses("three.example.test") == ["1.1.1.1"]
    assert len(calls) == 6


def test_deadline_does_not_release_slots_while_background_requests_still_run(local_dns, monkeypatch):
    release = Event()
    calls = []
    def lookup(endpoint, host):
        calls.append((endpoint, host))
        assert release.wait(1)
        return {"1.1.1.1"}
    install_resolver(monkeypatch, lookup)
    monkeypatch.setattr(dns, "_DOH_DEADLINE_SECONDS", 0.02)
    try:
        for host in ("one.example.test", "two.example.test"):
            with pytest.raises(ValueError, match="timed out"):
                dns.public_addresses(host)
        with pytest.raises(ValueError, match="busy"):
            dns.public_addresses("three.example.test")
        assert len(calls) == 4
    finally:
        release.set()


def test_successful_resolution_cache_expires_without_caching_failures(local_dns, monkeypatch):
    calls, clock = [], [1]
    def lookup(endpoint, host):
        calls.append((endpoint, host))
        return {"1.1.1.1"}
    install_resolver(monkeypatch, lookup)
    monkeypatch.setattr(dns, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    assert dns.public_addresses("cached.example.test") == dns.public_addresses("cached.example.test")
    assert len(calls) == 2
    clock[0] = 61
    assert dns.public_addresses("cached.example.test") == ["1.1.1.1"]
    assert len(calls) == 4
    install_resolver(monkeypatch, lambda *args: {"127.0.0.1"})
    with pytest.raises(ValueError):
        dns.public_addresses("failed.example.test")
    install_resolver(monkeypatch, lookup)
    assert dns.public_addresses("failed.example.test") == ["1.1.1.1"]


@pytest.mark.parametrize("environment, enabled", [("production", "true"), ("development", "false")])
def test_non_development_or_disabled_fallback_does_not_call_doh(local_dns, monkeypatch, environment, enabled):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("HISPEED_LOCAL_DOH", enabled)
    install_resolver(monkeypatch, lambda *args: pytest.fail("DoH must remain disabled"))
    with pytest.raises(ValueError, match="not public"):
        dns.public_addresses("blocked.example.test")


def test_normal_public_dns_and_invalid_hostname_do_not_call_doh(local_dns, monkeypatch):
    install_resolver(monkeypatch, lambda *args: pytest.fail("No fallback needed"))
    monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("1.1.1.1", 443))])
    assert dns.public_addresses("normal.example.test") == ["1.1.1.1"]
    with pytest.raises(ValueError):
        dns.public_addresses("localhost")


def test_executor_unavailability_does_not_leak_resolution_capacity(local_dns, monkeypatch):
    class Unavailable:
        def submit(self, *args): raise RuntimeError("executor closed")
    original = dns._resolver
    monkeypatch.setattr(dns, "_resolver", Unavailable())
    for _ in range(3):
        with pytest.raises(ValueError, match="unavailable"):
            dns.public_addresses("retry.example.test")
    monkeypatch.setattr(dns, "_resolver", original)
    install_resolver(monkeypatch, lambda *args: {"1.1.1.1"})
    assert dns.public_addresses("retry.example.test") == ["1.1.1.1"]
