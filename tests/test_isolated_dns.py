"""No live DNS: exercise process cleanup, bounded work and secret isolation."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
from threading import Event, Lock
import time

import pytest

from applications.shared.isolated_dns import DNSLookupError, IsolatedDNSResolver


def test_real_permanently_sleeping_child_is_killed_and_same_resolver_recovers():
    children = []
    def launch(*args, **kwargs):
        child = subprocess.Popen(*args, **kwargs)
        children.append(child)
        return child
    resolver = IsolatedDNSResolver(maximum=1, popen=launch, program="import time;time.sleep(60)")
    started = time.monotonic()
    with pytest.raises(DNSLookupError) as error:
        resolver.resolve("fixture.test", timeout=0.05)
    assert error.value.code == "dns_timeout" and time.monotonic()-started < 2
    assert children[0].poll() is not None and resolver.stats()["active"] == 0
    resolver._program = 'print(\'["8.8.8.8"]\')'
    assert resolver.resolve("fixture.test") == ["8.8.8.8"]
    assert resolver.stats()["timed_out"] == 1 and resolver.stats()["active"] == 0


def test_concurrent_lookups_keep_four_process_limit_and_recover_all_slots():
    entered, release = Event(), Event()
    processes = []
    lock = Lock()
    class Process:
        returncode = None
        def communicate(self, timeout):
            if not release.wait(1): raise subprocess.TimeoutExpired("fixture", timeout)
            self.returncode = 0
            return b'["8.8.8.8"]', None
        def poll(self): return self.returncode
        def wait(self): return self.returncode
        def kill(self): self.returncode = -9
    def launch(*args, **kwargs):
        with lock:
            process = Process();processes.append(process)
            if len(processes) == 4: entered.set()
            return process
    resolver = IsolatedDNSResolver(maximum=4, popen=launch)
    with ThreadPoolExecutor(max_workers=4) as requests:
        jobs = [requests.submit(resolver.resolve,"fixture.test") for _ in range(4)]
        try:
            assert entered.wait(1)
            with pytest.raises(DNSLookupError) as error:resolver.resolve("fixture.test")
            assert error.value.code == "dns_busy" and len(processes)==4
            assert resolver.stats()["active"]==4
        finally: release.set()
        assert [job.result() for job in jobs]==[["8.8.8.8"]]*4
    assert resolver.stats()["active"]==0
    assert resolver.resolve("fixture.test")==["8.8.8.8"]


def test_lookup_child_cannot_inherit_application_keys_or_python_hooks(monkeypatch):
    monkeypatch.setenv("HIDATA_OPEN_IMAGE_MASTER_KEY","private-fixture-only")
    monkeypatch.setenv("PYTHONPATH","private-fixture-hooks")
    monkeypatch.setenv("HTTPS_PROXY","https://proxy-fixture.test")
    program="import os,json;print(json.dumps([os.environ.get(k,'absent') for k in ['HIDATA_OPEN_IMAGE_MASTER_KEY','PYTHONPATH','HTTPS_PROXY']]))"
    resolver=IsolatedDNSResolver(program=program)
    assert resolver.resolve("fixture.test")==["absent"]*3


@pytest.mark.parametrize("program", ["raise SystemExit(2)","print('not-json')","print('{}')","print('[]')","print('[123]')"])
def test_failed_or_malformed_child_cannot_leak_a_slot(program):
    resolver=IsolatedDNSResolver(maximum=1,program=program)
    with pytest.raises(DNSLookupError) as error:resolver.resolve("fixture.test")
    assert error.value.code=="dns_unavailable" and resolver.stats()["active"]==0
    resolver._program='print(\'["8.8.8.8"]\')'
    assert resolver.resolve("fixture.test")==["8.8.8.8"]


def test_failed_process_start_releases_reservation_without_credentials_in_error():
    def fail(*args,**kwargs):raise OSError("sensitive environment")
    resolver=IsolatedDNSResolver(maximum=1,popen=fail)
    for _ in range(2):
        with pytest.raises(DNSLookupError) as error:resolver.resolve("fixture.test")
        assert str(error.value)=="dns_unavailable" and resolver.stats()["active"]==0
