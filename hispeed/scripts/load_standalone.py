"""Bounded local HiSpeed fixture probe. Never target production or pass live keys."""
import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass, field
import errno
import json
from math import ceil
import os
from pathlib import Path
import re
import resource
import stat
import subprocess
import sys
from time import perf_counter, process_time

import aiohttp


BASE = "/api/open/v1"
MARKER = "hispeed-isolated-load-v1"
MAX_BYTES = 512 * 1024
SIZES = (10, 100, 500, 1000, 10000)


def require(condition, code):
    if not condition:
        raise ValueError(code)


def fixture(path):
    """Pin both the file descriptor and loopback address. Never follow redirects."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and (info.st_mode & 0o077) == 0 and info.st_size <= 8192, "fixture_permissions")
        data = json.loads(stream.read(8193))
    require(isinstance(data, dict) and data.get("marker") == MARKER
            and set(data) <= {"secret", "model", "marker", "task_id", "port", "chat", "image_sha256"}, "fixture_marker")
    require(type(data.get("port")) is int and 1024 <= data["port"] <= 65535, "port")
    require(re.fullmatch(r"hd_live_[a-zA-Z0-9_-]{43}", data["secret"]), "fixture_key")
    for item in (data, data.get("chat", data)):
        require(re.fullmatch(r"offline-[a-z0-9._-]{1,92}", item["model"]), "fixture_model")
        require(re.fullmatch(r"GT[A-Za-z0-9._:-]{1,62}", item["task_id"]), "fixture_task")
    if "chat" in data:
        chat = data["chat"]
        require(re.fullmatch(r"offline-[A-Za-z0-9._:-]{1,120}", chat["idempotency_key"])
                and chat["content"] == 350 and type(chat["content"]) is int, "fixture_chat")
    return data


def capacities():
    soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    result = {"client_file_limit": soft}
    if sys.platform == "darwin":
        values = subprocess.check_output(["sysctl", "-n", "net.inet.ip.portrange.first",
                                          "net.inet.ip.portrange.last", "kern.maxfilesperproc",
                                          "kern.maxfiles", "kern.num_files"], text=True).split()
        start, end, per_process, total, used = map(int, values)
        result.update(ephemeral_ports=end - start + 1, client_file_limit=min(soft, per_process) if soft > 0 else per_process,
                      system_free_files=total - used)
    elif sys.platform == "linux" and Path("/proc/sys/net/ipv4/ip_local_port_range").exists():
        start, end = map(int, Path("/proc/sys/net/ipv4/ip_local_port_range").read_text().split())
        result["ephemeral_ports"] = end - start + 1
    return result


def percentile(values):
    if not values:
        return None
    ordered = sorted(values)
    return {f"p{p}": round(ordered[ceil(len(ordered) * p / 100) - 1], 2) for p in (50, 95, 99, 100)}


def check_task(obj, expected):
    require(obj["task_id"] == expected["task_id"] and obj["model"] == expected["model"]
            and obj["status"] == "succeeded", "wrong_task")


def check_document(body, route, config):
    doc = json.loads(body)
    if route == "models":
        require(config["model"] in {item["id"] for item in doc["items"]}, "missing_model")
    elif route == "history":
        check_task(doc["items"][0], config)
    elif route == "chat_detail":
        check_task(doc, config["chat"])
        final = json.loads(doc["text_outputs"][0]["content"])
        require(final["choices"][0]["message"]["content"] == "x" * config["chat"]["content"],
                "chat_text")
    else:
        check_task(doc, config)


async def read_chat(response, chat, start):
    require(response.content_type == "text/event-stream"
            and response.headers.get("X-HiSpeed-Task-ID") == chat["task_id"]
            and response.headers.get("Idempotency-Key") == chat["idempotency_key"], "wrong_stream")
    first = finish = done = None
    length = size = 0
    async for line in response.content:
        size += len(line)
        require(size <= MAX_BYTES, "response_too_large")
        if not line.strip() or line.startswith(b":"):
            continue
        require(line.startswith(b"data: ") and not done, "bad_event")
        if line.rstrip() == b"data: [DONE]":
            done = True
            continue
        event = json.loads(line[6:])
        require("error" not in event and event["model"] == chat["model"]
                and event["id"] == "chatcmpl-" + chat["task_id"], "wrong_event")
        choice = event["choices"][0]
        delta = choice["delta"].get("content")
        if delta:
            require(delta == "x" and not finish, "wrong_delta")
            length += 1
            if first is None:
                first = (perf_counter() - start) * 1000
        if choice.get("finish_reason"):
            require(not finish, "duplicate_finish")
            finish = choice["finish_reason"]
    require(done and finish == "stop" and length == chat["content"] and first is not None,
            "incomplete_stream")
    return first


async def bounded_body(response):
    data = bytearray()
    async for chunk in response.content.iter_chunked(16384):
        data.extend(chunk)
        require(len(data) <= MAX_BYTES, "response_too_large")
    return data


def request(route, data):
    if route == "models":
        return "GET", BASE + "/models", {}
    if route == "history":
        return "GET", BASE + "/generations", {"params": {"task_id": data["task_id"], "limit": 1}}
    if route == "chat":
        chat = data["chat"]
        return "POST", BASE + "/chat/completions", {
            "headers": {"Idempotency-Key": chat["idempotency_key"]},
            "json": {"model": chat["model"], "messages": [{"role": "user", "content": "offline load"}],
                     "stream": True},
        }
    obj = data["chat"] if route == "chat_detail" else data
    return "GET", BASE + "/generations/" + obj["task_id"], {}


def mix(i, workload):
    if workload == "replay" or (workload == "mixed" and i % 20 == 0):
        return "chat"
    if i % 10 in (1, 6):
        return "models"
    return "history" if i % 10 == 8 else "detail"


@dataclass
class Gauge:
    active: int = 0
    peak: int = 0
    sent: int = 0
    peak_sent: int = 0
    connection_attempts: int = 0
    connected: int = 0
    loop_lag: list[float] = field(default_factory=list)
    waiting_for: int = 0
    barrier: asyncio.Event = field(default_factory=asyncio.Event)

    def arrive(self):
        if self.waiting_for:
            self.waiting_for -= 1
            if not self.waiting_for:
                self.barrier.set()

    def trace(self):
        config = aiohttp.TraceConfig()

        async def connect(_session, _ctx, _params):
            self.connection_attempts += 1

        async def connected(_session, _ctx, _params):
            self.connected += 1
            _ctx.trace_request_ctx["connected"] = perf_counter()

        async def headers(_session, ctx, _params):
            state = ctx.trace_request_ctx
            if "sent" not in state:
                if self.waiting_for:
                    state["barrier"] = perf_counter()
                    self.arrive()
                    await self.barrier.wait()
                self.sent += 1
                self.peak_sent = max(self.sent, self.peak_sent)
                state["sent"] = perf_counter()

        config.on_connection_create_start.append(connect)
        config.on_connection_create_end.append(connected)
        config.on_request_headers_sent.append(headers)
        return config

    async def watch(self):
        while True:
            now = perf_counter()
            await asyncio.sleep(0.05)
            self.loop_lag.append(max(0, (perf_counter() - now - 0.05) * 1000))


def classify(exc, state):
    if isinstance(exc, TimeoutError):
        if "barrier" in state and "sent" not in state:
            return "preconnect_timeout"
        return "response_timeout" if "sent" in state else "connect_timeout"
    if isinstance(exc, aiohttp.ClientConnectorError):
        exc = exc.os_error
    if isinstance(exc, OSError):
        if exc.errno in (errno.EADDRNOTAVAIL, errno.EADDRINUSE):
            return "local_address_or_ports_exhausted"
        if exc.errno in (errno.EMFILE, errno.ENFILE):
            return "file_limit"
        if exc.errno == errno.ENOBUFS:
            return "socket_buffers"
        if exc.errno == errno.ECONNREFUSED:
            return "connection_refused"
        if exc.errno == errno.ECONNRESET:
            return "connection_reset"
        if exc.errno:
            return "os_" + errno.errorcode.get(exc.errno, str(exc.errno))
    if isinstance(exc, aiohttp.ClientError):
        return type(exc).__name__
    if isinstance(exc, OSError):
        return "socket_error"
    return "invalid_payload"


async def one(client, route, data, gauge, delay=0.0):
    if delay > 0:
        await asyncio.sleep(delay)
    method, path, options = request(route, data)
    state: dict[str, float] = {}
    code, error, first = 0, None, None
    gauge.active += 1
    gauge.peak = max(gauge.peak, gauge.active)
    start = perf_counter()
    try:
        async with client.request(method, path, allow_redirects=False, trace_request_ctx=state, **options) as response:
            code = response.status
            if code != 200:
                error = f"http_{code}"
            elif route == "chat":
                first = await read_chat(response, data["chat"], start)
            else:
                check_document(await bounded_body(response), route, data)
    except (aiohttp.ClientError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        error = classify(exc, state)
    finally:
        gauge.active -= 1
        if "barrier" not in state and gauge.waiting_for:
            # A refused connection must not strand all other clients.
            gauge.arrive()
        if "sent" in state:
            gauge.sent -= 1
    end = perf_counter()
    return {"route": route, "code": code, "error": error, "elapsed": (end - start) * 1000,
            "first": first, "send": (state["sent"] - start) * 1000 if "sent" in state else None,
            "connect": (state["connected"] - start) * 1000 if "connected" in state else None,
            "response": (end - state["sent"]) * 1000 if "sent" in state else None}


def summarize(rows, gauge, seconds, clients, args):
    valid = [x for x in rows if x["error"] is None]
    counters = Counter(x["code"] for x in rows)
    return {
        "clients": clients, "rounds": len(rows) // clients, "planned_rounds": args.rounds,
        "workload": args.workload,
        "preconnect": args.preconnect,
        "target_ramp_seconds": args.ramp_seconds, "timeout_seconds": args.timeout,
        "attempts": len(rows), "ok": len(valid), "failed": len(rows) - len(valid),
        "seconds": round(seconds, 4), "ok_per_second": round(len(valid) / seconds, 3),
        "peak_client_requests": gauge.peak, "peak_after_headers_sent": gauge.peak_sent,
        "connections_started": gauge.connection_attempts, "connections_created": gauge.connected,
        "status": dict(sorted(counters.items())), "http_5xx": sum(n for k, n in counters.items() if k >= 500),
        "errors": dict(Counter(x["error"] for x in rows if x["error"])),
        "all_ms": percentile([x["elapsed"] for x in rows]),
        "ok_ms": percentile([x["elapsed"] for x in valid]),
        "send_headers_ms": percentile([x["send"] for x in rows if x["send"] is not None]),
        "connect_ms": percentile([x["connect"] for x in rows if x["connect"] is not None]),
        "ok_after_send_ms": percentile([x["response"] for x in valid if x["response"] is not None]),
        "client_loop_lag_ms": percentile(gauge.loop_lag),
        "first_content_ms": percentile([x["first"] for x in valid if x["first"] is not None]),
        "routes": {r: {"count": n, "ok": sum(1 for x in valid if x["route"] == r),
                       "ok_ms": percentile([x["elapsed"] for x in valid if x["route"] == r])}
                   for r, n in Counter(x["route"] for x in rows).items()},
    }


async def run(data, args, clients):
    gauge = Gauge()
    timeout = aiohttp.ClientTimeout(total=args.timeout, sock_connect=min(30, args.timeout))
    connector = aiohttp.TCPConnector(limit=clients, force_close=True)
    async with aiohttp.ClientSession(base_url=f"http://127.0.0.1:{data['port']}",
                                     connector=connector, timeout=timeout, trust_env=False,
                                     cookie_jar=aiohttp.DummyCookieJar(), trace_configs=[gauge.trace()]) as client:
        async with client.get(BASE + "/models", allow_redirects=False, trace_request_ctx={}) as auth:
            require(auth.status == 401 and auth.headers.get("WWW-Authenticate") == "Bearer"
                    and json.loads(await bounded_body(auth))["error"]["code"] == "invalid_api_key",
                    "anonymous_access")
        client.headers["Authorization"] = "Bearer " + data["secret"]
        checks = ["models", "detail", "history"]
        if args.workload != "read":
            # A matching completed result is required before replaying a synthetic request.
            checks += ["chat_detail", "chat"]
        for route in checks:
            result = await one(client, route, data, gauge)
            if result["error"]:
                raise RuntimeError(f"preflight_{route}_{result['error']}")
        gauge.active = gauge.sent = gauge.peak = gauge.peak_sent = 0
        gauge.connection_attempts = gauge.connected = 0
        monitor = asyncio.create_task(gauge.watch())
        start = perf_counter()
        cpu_start = process_time()
        rows = []
        try:
            for _ in range(args.rounds):
                if args.preconnect:
                    gauge.waiting_for = clients
                    gauge.barrier.clear()
                wave = await asyncio.gather(*(one(client, mix(i, args.workload), data, gauge,
                                                 args.ramp_seconds * i / clients) for i in range(clients)))
                rows.extend(wave)
                if any(x["error"] for x in wave):
                    break
        finally:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
    result = summarize(rows, gauge, perf_counter() - start, clients, args)
    result["client_cpu_seconds"] = round(process_time() - cpu_start, 3)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["client_peak_rss_mib"] = round(rss / (1024 ** 2 if sys.platform == "darwin" else 1024), 1)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True, help="Private synthetic load.json, mode 0600")
    parser.add_argument("--clients", type=int, nargs="+", choices=SIZES, default=[100])
    parser.add_argument("--rounds", type=int, choices=range(1, 7), default=1)
    parser.add_argument("--workload", choices=("read", "mixed", "replay"), default="read")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--ramp-seconds", type=float, default=0)
    parser.add_argument("--preconnect", action="store_true", help="Send the HTTP wave after TCP connections settle")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 180 or not 0 <= args.ramp_seconds <= 30:
        parser.error("Invalid timeout or ramp duration")
    if sum(args.clients) * args.rounds > 15000:
        parser.error("At most 15,000 local attempts per run")
    try:
        data = fixture(args.fixture)
        capacity = capacities()
        print(json.dumps({"capacity": capacity}), flush=True)
        for clients in args.clients:
            for key, limit in capacity.items():
                if 0 < limit < clients + 128:
                    raise RuntimeError(f"insufficient_{key}")
            record = asyncio.run(run(data, args, clients))
            print(json.dumps(record), flush=True)
            if record["failed"]:
                return 1
    except RuntimeError as exc:
        print(json.dumps({"stopped": str(exc)[:128]}))
        return 2
    except (KeyError, TypeError, ValueError, OSError, aiohttp.ClientError, subprocess.SubprocessError) as exc:
        print(json.dumps({"stopped": type(exc).__name__}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
