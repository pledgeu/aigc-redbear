"""Public-address resolution, with explicit local Fake-IP development support."""
import ipaddress
import os
import socket
from concurrent.futures import ThreadPoolExecutor, wait
from functools import lru_cache
from threading import BoundedSemaphore, Lock
import time


_DOH_ENDPOINTS = ('https://dns.google/resolve', 'https://cloudflare-dns.com/dns-query')
_DOH_DEADLINE_SECONDS = 10
_resolver = ThreadPoolExecutor(max_workers=4, thread_name_prefix='hispeed-doh')
# Each admitted resolution submits exactly two jobs. Timed-out callers keep
# their slot until both workers finish, so neither threads nor queues can grow.
_resolution_slots = BoundedSemaphore(2)


def _query_doh(endpoint, host):
    import requests
    with requests.Session() as client:
        client.trust_env = False
        try:
            response = client.get(endpoint, params={'name': host, 'type': 'A'},
                headers={'Accept': 'application/dns-json'}, timeout=(3, 5))
            response.raise_for_status()
            values = {a['data'] for a in response.json().get('Answer', []) if a.get('type') == 1}
        except (requests.RequestException, ValueError):
            return None
        if not _public(values):
            raise ValueError('DNS returned a non-public answer')
        return values


def _resolve_doh(host):
    if not _resolution_slots.acquire(blocking=False):
        raise ValueError('Public DNS resolution is busy')
    futures = []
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
    _done, pending = wait(futures, timeout=_DOH_DEADLINE_SECONDS)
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
    return bool(addresses) and all(ipaddress.ip_address(x).is_global for x in addresses)


@lru_cache(maxsize=256)
def _resolve(host, minute):
    try:
        addresses = {x[4][0] for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except socket.gaierror:
        addresses = set()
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
