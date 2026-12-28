"""Bounded, read-only retrieval of provider media. No implicit network retries."""
from contextlib import contextmanager
import time
from urllib.parse import urlsplit

import certifi
import urllib3

from .public_dns import resolve_public_address


def _destination(url, upgrade_http):
    if not isinstance(url, str) or "\\" in url or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError("远程文件URL格式不正确")
    target = urlsplit(url.strip())
    # Only the standalone backend accepts legacy HTTP references. The actual
    # connection always uses HTTPS, including when following a relative redirect.
    if not (target.scheme == "https" or (upgrade_http and target.scheme == "http" and target.port is None)):
        raise ValueError("远程文件URL仅支持HTTPS")
    if (not target.hostname or "%" in target.hostname or any(c.isspace() for c in target.hostname)
            or target.username is not None or target.password is not None or target.port not in (None, 443)):
        raise ValueError("远程文件地址无效")
    host = target.hostname.encode("idna").decode("ascii")
    path = (target.path or "/") + (("?" + target.query) if target.query else "")
    return host, path


@contextmanager
def media_response(method, url, *, deadline, connect_timeout, read_timeout,
                   upgrade_http=False, retry_delays=(), transient_statuses=()):
    """Pin each attempt to a verified IP and preserve the original TLS identity.

    A caller can explicitly allow retries of safe reads before the response is
    exposed. Never retry a write, a partially consumed body or an OSS upload.
    """
    if method not in {"GET", "HEAD"}:
        raise ValueError("Expected a read-only media request")
    host, path = _destination(url, upgrade_http)
    for attempt in range(len(retry_delays) + 1):
        address = resolve_public_address(host, timeout=min(3, deadline - time.monotonic()), media_deadline=deadline)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("远程文件下载总耗时超限")
        pool = urllib3.HTTPSConnectionPool(
            address, port=443, server_hostname=host, assert_hostname=host,
            cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(),
            timeout=urllib3.Timeout(total=remaining, connect=min(remaining, connect_timeout),
                                    read=min(remaining, read_timeout)),
        )
        response = None
        try:
            try:
                response = pool.request(
                    method, path, headers={
                        "Host": f"[{host}]" if ":" in host else host,
                        "Accept": "*/*", "Accept-Encoding": "identity",
                        "User-Agent": "AIGC/RemoteFileFetcher" if method == "GET"
                                      else "AIGC/RemoteFileInspector",
                    }, redirect=False, retries=False, preload_content=False,
                )
            except urllib3.exceptions.HTTPError:
                if attempt == len(retry_delays):
                    # Never copy a signed URL from a transport exception.
                    raise OSError("远程文件下载连接失败") from None
            if response is not None and (response.status not in transient_statuses or attempt == len(retry_delays)):
                yield response
                return
        finally:
            if response is not None:
                response.close()
            pool.close()
        delay = retry_delays[attempt]
        if delay >= deadline - time.monotonic():
            raise TimeoutError("远程文件下载总耗时超限")
        time.sleep(delay)


def media_chunks(response, chunk_size):
    """Stream decoded bytes. Compare declared lengths against the wire bytes."""
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if encoding != "identity" and encoding not in urllib3.HTTPResponse.CONTENT_DECODERS:
        raise ValueError("远程文件传输编码不受支持")
    received = 0
    try:
        for chunk in response.stream(chunk_size, decode_content=True):
            received += len(chunk)
            yield chunk
    except urllib3.exceptions.HTTPError:
        raise OSError("远程文件下载中断") from None
    length = response.headers.get("Content-Length")
    if length is not None and int(length) != (received if encoding == "identity" else response.tell()):
        raise ValueError("远程文件大小与声明不符")
