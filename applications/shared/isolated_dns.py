"""Bound DNS work with disposable, killable stdlib-only child processes.

An OS getaddrinfo call cannot be cancelled safely in a Python thread. A child
process gives each lookup a real lifetime; only reaped children release slots.
No application credentials, Python path hooks or proxy environment are inherited.
"""
import json
import logging
import os
import subprocess
import sys
from threading import Lock

logger = logging.getLogger(__name__)
MAX_RESULT_BYTES = 16384
LOOKUP_PROGRAM = """import json,socket,sys
addresses=sorted({row[4][0] for row in socket.getaddrinfo(sys.argv[1],443,type=socket.SOCK_STREAM)})
if not addresses or len(addresses)>128: raise SystemExit(2)
print(json.dumps(addresses,separators=(',',':')))
"""


class DNSLookupError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class IsolatedDNSResolver:
    def __init__(self, maximum=4, *, popen=None, program=LOOKUP_PROGRAM):
        self.maximum = maximum
        self._popen = popen or subprocess.Popen
        self._program = program
        self._active = {}
        self._reserved = 0
        self._lock = Lock()
        self._counts = dict(started=0, succeeded=0, timed_out=0, busy=0, failed=0, cleanup_failed=0)

    def _reap(self):
        for identifier, process in list(self._active.items()):
            if process.poll() is not None:
                process.wait()
                self._active.pop(identifier, None)

    def stats(self):
        with self._lock:
            self._reap()
            return {**self._counts, "active": self._reserved + len(self._active), "maximum": self.maximum}

    def resolve(self, host, *, timeout=3):
        if not isinstance(host, str) or not host or len(host) > 253 or timeout <= 0:
            raise DNSLookupError("dns_unavailable")
        with self._lock:
            self._reap()
            if self._reserved + len(self._active) >= self.maximum:
                self._counts["busy"] += 1
                raise DNSLookupError("dns_busy")
            self._reserved += 1
        process = None
        identifier = object()
        try:
            # -I blocks PYTHONPATH/sitecustomize from application environments.
            environment = {key: os.environ[key] for key in ("SYSTEMROOT", "WINDIR") if key in os.environ}
            process = self._popen([sys.executable, "-I", "-u", "-c", self._program, host],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=environment, close_fds=True)
            with self._lock:
                self._reserved -= 1
                self._active[identifier] = process
                self._counts["started"] += 1
            try:
                output, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                with self._lock:
                    self._counts["timed_out"] += 1
                logger.warning("isolated_dns_timeout", extra={"maximum": self.maximum})
                raise DNSLookupError("dns_timeout") from None
            if process.returncode != 0 or len(output) > MAX_RESULT_BYTES:
                raise DNSLookupError("dns_unavailable")
            addresses = json.loads(output)
            if (not isinstance(addresses, list) or not 1 <= len(addresses) <= 128
                    or any(not isinstance(value, str) or len(value) > 64 for value in addresses)):
                raise DNSLookupError("dns_unavailable")
            with self._lock:
                self._counts["succeeded"] += 1
            return addresses
        except DNSLookupError:
            with self._lock:
                self._counts["failed"] += 1
            raise
        except (OSError, ValueError, TypeError):
            with self._lock:
                self._counts["failed"] += 1
            raise DNSLookupError("dns_unavailable") from None
        finally:
            if process is None:
                with self._lock:
                    self._reserved -= 1
            else:
                try:
                    if process.poll() is None:
                        process.kill()
                        process.communicate(timeout=0.25)
                    else:
                        process.wait()
                except (OSError, subprocess.TimeoutExpired):
                    # Rare OS-level cleanup failure stays counted as in-flight;
                    # never release a slot while a live child could accumulate.
                    with self._lock:
                        self._counts["cleanup_failed"] += 1
                    logger.error("isolated_dns_cleanup_failed")
                for name in ("stdin", "stdout", "stderr"):
                    stream = getattr(process, name, None)
                    if stream is not None:
                        stream.close()
                with self._lock:
                    self._reap()
