import ipaddress
import json
import math
import mimetypes
import os
import re
import tempfile
import time
from collections.abc import Mapping
from contextlib import ExitStack
from weakref import finalize
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import anyio
import httpx
from anyio.from_thread import start_blocking_portal

from .errors import ApiError, GenerationError, ProtocolError, TransportError, WaitTimeout
from .webhooks import verify_webhook


API_PATH = "/api/open/v1"
ID = r"[A-Za-z0-9][A-Za-z0-9._-]*"
RETRYABLE = {429, 502, 503, 504}
TRANSPORT_FAILURES = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


def _identifier(value, limit):
    if not isinstance(value, str) or len(value) > limit or not re.fullmatch(ID, value):
        raise ValueError("Invalid resource identifier")
    return value


def _retry_after(value):
    if not value:
        return None
    if re.fullmatch(r"[0-9]{1,12}", value):
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(0., date.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError, OSError):
        return None


async def _json_object(response):
    content = bytearray()
    async for chunk in response.aiter_bytes():
        if len(content) + len(chunk) > 16 * 1024 * 1024:
            raise ProtocolError("JSON response exceeds 16 MiB")
        content.extend(chunk)
    try:
        result = json.loads(content)
    except (ValueError, UnicodeDecodeError):
        raise ProtocolError("The API returned invalid JSON") from None
    if not isinstance(result, dict):
        raise ProtocolError("Expected a response object")
    return result


async def _response_error(response):
    detail = {}
    if "json" in response.headers.get("content-type", ""):
        try:
            detail = (await _json_object(response)).get("error", {})
        except ProtocolError:
            pass
    if not isinstance(detail, dict):
        detail = {}
    return ApiError(response.status_code, detail.get("code", "http_error"),
                    detail.get("message") or f"HTTP {response.status_code}",
                    request_id=detail.get("request_id"), retry_after=_retry_after(response.headers.get("retry-after")),
                    retryable=detail.get("retryable", response.status_code in RETRYABLE))


def _generation_body(model, prompt, parameters, input_files, max_points):
    body = {"model": model, "prompt": prompt}
    for key, value in (("parameters", parameters), ("input_files", input_files), ("max_points", max_points)):
        if value is not None:
            body[key] = value
    return body


class _Task(dict):
    """Retain the server's polling hint outside the JSON fields."""
    retry_at = None


class Client:
    verify_webhook = staticmethod(verify_webhook)

    def __init__(self, api_key: str, base_url: str, *, timeout: float = 30., max_retries: int = 2):
        if not isinstance(api_key, str) or not api_key or not api_key.isascii() or re.search(r"\s|[\x00-\x1f\x7f]", api_key):
            raise ValueError("Invalid API key")
        if not isinstance(base_url, str) or re.search(r"[\x00-\x20\x7f%\\?#]", base_url):
            raise ValueError("Invalid base URL")
        parts = urlsplit(base_url)
        if (parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None
                or parts.password is not None or parts.path.rstrip("/") not in {"", API_PATH}):
            raise ValueError("Use the API origin or its full /api/open/v1 base URL")
        if parts.scheme == "http" and parts.hostname != "localhost":
            try:
                local = ipaddress.ip_address(parts.hostname).is_loopback
            except ValueError:
                local = False
            if not local:
                raise ValueError("Use HTTPS for the API outside localhost")
        if type(max_retries) is not int or not 0 <= max_retries <= 10 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Invalid HTTP timeout or retry count")
        self._origin = str(httpx.URL(f"{parts.scheme}://{parts.netloc}")).rstrip("/")
        self._headers = {"Authorization": "Bearer " + api_key}
        self._timeout = timeout
        self._max_retries = max_retries
        # A synchronous client with cancellable I/O. The absolute deadline also
        # covers streaming bodies that deliver bytes just often enough to avoid a socket timeout.
        with ExitStack() as stack:
            self._portal = stack.enter_context(start_blocking_portal())
            self._http = httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=timeout)
            stack.callback(self._portal.call, self._http.aclose)
            self._close = finalize(self, stack.pop_all().close)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._close()

    def _resource_path(self, url, *, output=False):
        # Inspect the original text before httpx could normalize slash or dot segments.
        if not isinstance(url, str) or not url or re.search(r"[\x00-\x20\x7f%\\?#]", url) or url.startswith("//"):
            raise ProtocolError("Invalid Resource URL")
        try:
            parts = urlsplit(url)
            if parts.scheme or parts.netloc:
                if parts.scheme not in {"https", "http"} or not parts.netloc or parts.username is not None:
                    raise ProtocolError("Invalid resource origin")
                if str(httpx.URL(f"{parts.scheme}://{parts.netloc}")).rstrip("/") != self._origin:
                    raise ProtocolError("Resource URL has another origin")
            path = parts.path
        except (ValueError, httpx.InvalidURL):
            raise ProtocolError("Invalid Resource URL") from None
        if path.startswith(API_PATH + "/"):
            path = path[len(API_PATH) + 1:]
        pattern = rf"generations/({ID})" + (r"/outputs/([1-9][0-9]{0,18})" if output else "")
        match = re.fullmatch(pattern, path)
        if not match or len(match[1]) > 64:
            raise ProtocolError("URL is outside the requested resource")
        return path

    def _check_task(self, task, hint=None):
        if not isinstance(task, Mapping):
            raise ProtocolError("Expected a generation object")
        try:
            identifier = _identifier(task.get("task_id"), 64)
        except ValueError:
            raise ProtocolError("Invalid generation identity") from None
        status_path = f"generations/{identifier}"
        if "status_url" in task and self._resource_path(task["status_url"]) != status_path:
            raise ProtocolError("Status URL points to another task")
        if task.get("status") not in ("queued", "running", "succeeded", "failed", "cancelled"):
            raise ProtocolError("Unknown generation status")
        if task["status"] == "succeeded" and "outputs" not in task:
            raise ProtocolError("Missing successful generation outputs")
        if not isinstance(task.get("outputs", []), list):
            raise ProtocolError("Invalid Output list")
        for output in task.get("outputs", []):
            if (not isinstance(output, dict) or self._resource_path(output.get("url"), output=True)
                    != f"{status_path}/outputs/{output.get('file_id')}"):
                raise ProtocolError("Output does not match its task or file")
        if hint is not None:
            task = _Task(task)
            task.retry_at = time.monotonic() + hint
        return task

    def _remaining_timeout(self, deadline):
        if deadline is None:
            return self._timeout
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WaitTimeout("operation exceeded its deadline")
        return min(self._timeout, remaining)

    @staticmethod
    def _sleep(delay, deadline):
        if deadline is not None and delay >= deadline - time.monotonic():
            raise WaitTimeout("operation exceeded its deadline")
        time.sleep(delay)

    @staticmethod
    async def _timed_call(operation, timeout):
        try:
            with anyio.fail_after(timeout):
                return await operation(timeout)
        except TimeoutError:
            raise httpx.ReadTimeout("HTTP deadline exceeded") from None

    def _retry(self, operation, *, safe=True, key=None, deadline=None):
        deadline = time.monotonic() + self._timeout if deadline is None else deadline
        for attempt in range((self._max_retries if safe else 0) + 1):
            timeout = self._remaining_timeout(deadline)
            try:
                value = self._portal.call(self._timed_call, operation, timeout)
                self._remaining_timeout(deadline)
                return value
            except ApiError as exc:
                exc.idempotency_key = key
                if exc.status_code not in RETRYABLE or not safe or attempt >= self._max_retries:
                    raise
                delay = exc.retry_after
            except TRANSPORT_FAILURES as exc:
                if not safe or attempt >= self._max_retries:
                    self._remaining_timeout(deadline)
                    raise TransportError(idempotency_key=key) from exc
                delay = None
            self._sleep(delay if delay is not None else min(0.25 * 2**attempt, 4.), deadline)

    def _json(self, method, path, *, body=None, params=None, files=None, key=None, safe=True, deadline=None):
        headers = {**self._headers, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
            headers["Content-Type"] = "application/json"
        if key is not None:
            headers["Idempotency-Key"] = key
        async def invoke(timeout):
            async with self._http.stream(method, f"{self._origin}{API_PATH}/{path}", headers=headers, params=params,
                                   files=files, content=data, timeout=timeout) as response:
                if not response.is_success:
                    raise await _response_error(response)
                return await _json_object(response), _retry_after(response.headers.get("Retry-After"))
        try:
            return self._retry(invoke, safe=safe, key=key, deadline=deadline)
        except WaitTimeout as error:
            error.idempotency_key = key
            raise

    def models(self):
        return self._json("GET", "models")[0]

    def get_model(self, model_id: str):
        return self._json("GET", "models/" + _identifier(model_id, 100))[0]

    def quote(self, model: str, prompt: str, *, parameters=None, input_files=None, max_points=None):
        return self._json("POST", "quotes", body=_generation_body(model, prompt, parameters, input_files, max_points))[0]

    def generate(self, model: str, prompt: str, *, parameters=None, input_files=None, max_points=None, idempotency_key=None):
        key = str(uuid4()) if idempotency_key is None else idempotency_key
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{7,127}", key):
            raise ValueError("Invalid Idempotency-Key")
        try:
            task, hint = self._json("POST", "generations", body=_generation_body(model, prompt, parameters, input_files, max_points), key=key)
            return self._check_task(task, hint)
        except ProtocolError as error:
            # The server may have accepted the job even if its reply is unreadable.
            error.idempotency_key = key
            raise

    def get_generation(self, task_id: str):
        task, hint = self._json("GET", "generations/" + _identifier(task_id, 64))
        task = self._check_task(task, hint)
        if task["task_id"] != task_id:
            raise ProtocolError("Unexpected generation identity")
        return task

    def list_generations(self, *, limit=20, offset=0, model=None, status=None):
        params = {"limit": limit, "offset": offset}
        params.update({k: v for k, v in (("model", model), ("status", status)) if v is not None})
        page, _ = self._json("GET", "generations", params=params)
        for task in page["items"]:
            self._check_task(task)
        return page

    def upload_file(self, path, *, mime_type=None):
        path = Path(path)
        mime_type = mime_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with path.open("rb") as stream:
            return self._json("POST", "files", files={"file": (path.name, stream, mime_type)}, safe=False)[0]

    def wait(self, task_or_id, *, timeout=300., poll_interval=2.):
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("Invalid wait timeout or polling interval")
        deadline = time.monotonic() + timeout
        task = self._check_task(task_or_id) if isinstance(task_or_id, Mapping) else None
        task_id = _identifier(task["task_id"] if task is not None else task_or_id, 64)
        path = "generations/" + task_id
        while True:
            if task is not None:
                if task.get("status") == "succeeded":
                    return task
                if task.get("status") in {"failed", "cancelled"}:
                    raise GenerationError(task)
                if task.get("status") not in {"queued", "running"}:
                    raise ProtocolError("Unknown generation status")
                retry_at = getattr(task, "retry_at", None)
                remaining = retry_at - time.monotonic() if retry_at is not None else 0.
                self._sleep(max(poll_interval, remaining), deadline)
            task, hint = self._json("GET", path, deadline=deadline)
            task = self._check_task(task, hint)
            if task["task_id"] != task_id:
                raise ProtocolError("Unexpected generation identity")

    def download_output(self, output_or_url, destination) -> Path:
        url = output_or_url.get("url") if isinstance(output_or_url, Mapping) else output_or_url
        path = self._resource_path(url, output=True)
        if isinstance(output_or_url, Mapping) and str(output_or_url.get("file_id")) != path.rsplit("/", 1)[1]:
            raise ProtocolError("Output file ID does not match its URL")
        destination = Path(destination)
        deadline = time.monotonic() + self._timeout

        async def download(timeout):
            temporary = None
            try:
                async with self._http.stream("GET", f"{self._origin}{API_PATH}/{path}", timeout=timeout,
                                       headers={**self._headers, "Accept-Encoding": "identity"}) as response:
                    if not response.is_success:
                        raise await _response_error(response)
                    if response.status_code != 200 or response.headers.get("Content-Encoding", "identity").lower() != "identity":
                        raise ProtocolError("Expected a complete media file")
                    length = response.headers.get("Content-Length")
                    if length is not None and not re.fullmatch(r"[0-9]{1,19}", length):
                        raise ProtocolError("Invalid media Content-Length")
                    expected = int(length) if length is not None else None
                    received = 0
                    with tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, delete=False) as file:
                        temporary = Path(file.name)
                        async for chunk in response.aiter_raw():
                            file.write(chunk)
                            received += len(chunk)
                        if not received or (expected is not None and received != expected):
                            raise ProtocolError("Incomplete media file")
                self._remaining_timeout(deadline)
                os.replace(temporary, destination)
                return destination
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return self._retry(download, deadline=deadline)
