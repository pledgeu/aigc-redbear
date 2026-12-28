"""Public-address resolution, with explicit local Fake-IP development support."""
import ipaddress
import os
import socket
from concurrent.futures import Future, ThreadPoolExecutor, wait
from functools import lru_cache
from threading import BoundedSemaphore, Lock
import time


_DOH_ENDPOINTS = ('https://dns.google/resolve', 'https://cloudflare-dns.com/dns-query')
_DOH_DEADLINE_SECONDS = 10
_resolver = ThreadPoolExecutor(max_workers=4, thread_name_prefix='hispeed-doh')
# Each admitted resolution submits exactly two jobs. Timed-out callers keep
# their slot until both workers finish, so neither threads nor queues can grow.
_resolution_slots = BoundedSemaphore(2)
_system_resolver = ThreadPoolExecutor(max_workers=4, thread_name_prefix="hispeed-dns")
_system_slots = BoundedSemaphore(4)
_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")


def is_public_address(value: str) -> bool:
    """Only direct, public unicast destinations can be pinned for TLS."""
    addr = ipaddress.ip_address(value)
    if not addr.is_global or addr.is_multicast or addr.is_reserved:
        return False
    if addr.version == 6:
        return (addr.scope_id is None and addr in _GLOBAL_UNICAST
                and not (addr.sixtofour or addr.teredo))
    return True


def _lookup(host: str, timeout: float) -> list[str]:
    # getaddrinfo cannot be cancelled. A timed-out lookup retains its slot
    # until it actually finishes, bounding outstanding work in this process.
    if timeout <= 0 or not _system_slots.acquire(blocking=False):
        raise TimeoutError("DNS lookup unavailable")
    try:
        future = _system_resolver.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    except RuntimeError:
        _system_slots.release()
        raise OSError("DNS lookup unavailable") from None
    future.add_done_callback(lambda _: _system_slots.release())
    addresses = []
    for row in future.result(timeout=timeout):
        address = row[4][0]
        if not isinstance(address, str):
            raise ValueError("Unexpected DNS answer")
        addresses.append(address)
    return addresses


def resolve_public_address(host: str, timeout: float = 3, *, media_deadline: float | None = None) -> str:
    """Uncached lookup for each outbound hop. Webhooks use system DNS only."""
    addresses = _lookup(host, timeout)
    if _public(addresses):
        return addresses[0]
    # A development VPN can return only synthetic addresses. Never connect
    # to them, or accept a mixed public/private answer on any redirect.
    if (media_deadline is not None and os.getenv("APP_ENV") == "development"
            and os.getenv("HISPEED_LOCAL_DOH") == "true" and addresses
            and all(ipaddress.ip_address(ip) in ipaddress.ip_network("198.18.0.0/15") for ip in addresses)):
        return _resolve_doh(host, deadline=media_deadline)[0]
    raise ValueError("Destination is not public")


def _query_doh(endpoint: str, host: str) -> set[str] | None:
    import requests
    with requests.Session() as client:
        client.trust_env = False
        try:
            response = client.get(endpoint, params={'name': host, 'type': 'A'}, allow_redirects=False,
                headers={'Accept': 'application/dns-json'}, timeout=(3, 5))
            response.raise_for_status()
            values = {a['data'] for a in response.json().get('Answer', []) if a.get('type') == 1}
        except (requests.RequestException, ValueError):
            return None
        if not _public(values):
            raise ValueError('DNS returned a non-public answer')
        return values


def _resolve_doh(host, *, deadline=None):
    if deadline is not None and deadline <= time.monotonic():
        raise ValueError('Public DNS resolution timed out')
    if not _resolution_slots.acquire(blocking=False):
        raise ValueError('Public DNS resolution is busy')
    futures: list[Future[set[str] | None]] = []
    release_lock, released = Lock(), False

    def release_when_finished(_future=None):
        nonlocal released
        with release_lock:
            if not released and all(future.done() for future in futures):
                released = True
                _resolution_slots.release()

    try:
        for endpoint in _DOH_ENDPOINTS:
            futures.append(_resolver.submit(_query_doh, endpoint, host))
    except RuntimeError:
        raise ValueError('Public DNS is unavailable') from None
    finally:
        for future in futures:
            future.add_done_callback(release_when_finished)
        if not futures:
            release_when_finished()
    timeout = _DOH_DEADLINE_SECONDS if deadline is None else min(_DOH_DEADLINE_SECONDS, deadline - time.monotonic())
    _done, pending = wait(futures, timeout=max(0, timeout))
    if pending:
        raise ValueError('Public DNS resolution timed out')
    # Wait for both sources before accepting either. An explicit private answer
    # always rejects the host, even if the other resolver succeeded or timed out.
    answers = [future.result() for future in futures]
    sets = [answer for answer in answers if answer is not None]
    if not sets:
        raise ValueError('Public DNS is unavailable')
    return sorted(sets[0])


def _public(addresses):
    return bool(addresses) and all(is_public_address(x) for x in addresses)


@lru_cache(maxsize=256)
def _resolve(host, minute):
    try:
        addresses = set(_lookup(host, timeout=3))
    except socket.gaierror:
        addresses = set()
    except OSError:
        raise ValueError("Public DNS is unavailable") from None
    if _public(addresses):
        return sorted(addresses)
    if os.getenv('APP_ENV') != 'development' or os.getenv('HISPEED_LOCAL_DOH') != 'true':
        raise ValueError('Remote address is not public')
    # This Mac's VPN supplies synthetic 198.18/15 addresses. Resolve through two
    # authenticated HTTPS endpoints instead; never allow a private answer from either.
    # Geographical CDNs legitimately return different public sets. The selected
    # address is pinned while HTTPS still validates the original hostname/SNI.
    return _resolve_doh(host)


def public_addresses(host):
    if not host or host.lower() in {'localhost', 'localhost.localdomain'}:
        raise ValueError('Invalid remote host')
    return _resolve(host, int(time.monotonic() // 60))
