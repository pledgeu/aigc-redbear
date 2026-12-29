from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from redis import Redis
from redis.exceptions import ConnectionError
from applications.hidata_backend.hidata_common_backend.src.provider.sms import SmsConfig, send_sms
from applications.hidata_backend.hidata_common_backend.src.service.sms_code_service import SmsCodeService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

_socket_connect = socket.socket.connect


@pytest.fixture(scope='module')
def redis_server():
    executable = shutil.which('redis-server')
    if not executable:
        pytest.skip('isolated Redis server required for atomic OTP tests')
    with tempfile.TemporaryDirectory(prefix='sms-', dir='/tmp') as tmp:
        sock = str(Path(tmp) / 'redis.sock')
        process = subprocess.Popen([executable, '--port', '0', '--unixsocket', sock,
                                    '--save', '', '--appendonly', 'no', '--dir', tmp],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        redis = Redis(unix_socket_path=sock, decode_responses=True)
        try:
            for _ in range(50):
                try:
                    if redis.ping(): break
                except ConnectionError: time.sleep(.05)
            else: raise AssertionError('isolated Redis did not start')
            yield redis
        finally:
            redis.close()
            process.terminate()
            process.wait(timeout=5)


@pytest.fixture
def harness(redis_server, monkeypatch):
    socket_path = redis_server.connection_pool.connection_kwargs['path']
    def isolated_connect(sock, address):
        assert sock.family == socket.AF_UNIX and address == socket_path
        return _socket_connect(sock, address)
    monkeypatch.setattr(socket.socket, 'connect', isolated_connect)
    redis_server.flushdb()  # Dedicated ephemeral Unix socket, never the app's Redis.
    config = SmsConfig(True, 'fake-id', 'fake-key', 'fake-app', '测试签名', 'login', 'register', 'x' * 32)
    sent = []
    service = SmsCodeService(config, redis_server, lambda phone, code, purpose, cfg: sent.append((phone, code, purpose)))
    return service, sent


def test_codes_are_random_hashed_purpose_bound_and_single_use(harness):
    service, sent = harness
    assert service.send('13800000001', 'login', '127.0.0.1') == {'expires_in': 600, 'retry_after': 60}
    code = sent[0][1]
    assert len(code) == 6 and code.isdigit()
    record = service.redis.hgetall(service.challenge_key('13800000001', 'login'))
    assert code not in str(record)
    with pytest.raises(BusinessException): service.consume('13800000001', 'register', code, '127.0.0.1')
    with pytest.raises(BusinessException): service.consume('13800000002', 'login', code, '127.0.0.1')
    service.consume('13800000001', 'login', code, '127.0.0.1')
    with pytest.raises(BusinessException): service.consume('13800000001', 'login', code, '127.0.0.1')


def test_five_wrong_attempts_invalidate_challenge(harness):
    service, sent = harness
    service.send('13800000001', 'login', '127.0.0.1')
    wrong = '000000' if sent[0][1] != '000000' else '111111'
    for _ in range(5):
        with pytest.raises(BusinessException): service.consume('13800000001', 'login', wrong, '127.0.0.1')
    with pytest.raises(BusinessException): service.consume('13800000001', 'login', sent[0][1], '127.0.0.1')


def test_expired_challenge_rejected(harness):
    service, sent = harness
    service.send('13800000001', 'login', '127.0.0.1')
    service.redis.expire(service.challenge_key('13800000001', 'login'), 0)
    with pytest.raises(BusinessException): service.consume('13800000001', 'login', sent[0][1], '127.0.0.1')


def test_cooldown_shared_across_login_and_registration(harness):
    service, sent = harness
    service.send('13800000001', 'login', '127.0.0.1')
    service.redis.expire(service.prefix + 'cooldown:' + service.digest('13800000001'), 25)
    with pytest.raises(BusinessException) as exc: service.send('13800000001', 'register', '127.0.0.2')
    assert exc.value.status_code == 429 and len(sent) == 1
    assert 1 <= exc.value.retry_after <= 25


def test_daily_budget_and_ip_budget_stop_provider_calls(harness):
    service, sent = harness
    service.config = replace(service.config, daily_limit=2)
    for i in (1, 2): service.send(f'1380000000{i}', 'login', '127.0.0.1')
    with pytest.raises(BusinessException): service.send('13800000003', 'login', '127.0.0.2')
    assert len(sent) == 2
    service.config = replace(service.config, daily_limit=1000)
    service.redis.set(service.prefix + 'ip:' + service.digest('127.0.0.3'), 20, ex=3600)
    with pytest.raises(BusinessException): service.send('13800000004', 'login', '127.0.0.3')
    assert len(sent) == 2


def test_concurrent_verifications_only_succeed_once(harness):
    service, sent = harness
    service.send('13800000001', 'login', '127.0.0.1')
    def consume(_):
        try: service.consume('13800000001', 'login', sent[0][1], '127.0.0.1'); return True
        except BusinessException: return False
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(consume, range(5))) == 1


def test_redis_outage_never_sends(harness):
    service, sent = harness
    class Unavailable:
        def eval(self, *args): raise ConnectionError('offline')
    service.redis = Unavailable()
    with pytest.raises(BusinessException) as exc: service.send('13800000001', 'login', '127.0.0.1')
    assert exc.value.status_code == 503 and sent == []


def math_answer(challenge):
    left, right = challenge['left'], challenge['right']
    return str(left + right if challenge['operator'] == '+' else left - right)


@pytest.mark.parametrize('operator', ['+', '-'])
def test_math_challenge_sends_only_once_after_correct_answer(harness, monkeypatch, operator):
    service, sent = harness
    values = iter([3, 8, 1 if operator == '+' else 0])
    with monkeypatch.context() as patch:
        patch.setattr('secrets.randbelow', lambda _: next(values))
        challenge = service.create_math_challenge('13800000001', 'login', '127.0.0.1')
    assert challenge['operator'] == operator
    answer = math_answer(challenge)
    assert int(answer) >= 0
    with pytest.raises(BusinessException):
        service.send_verified('13800000001', 'login', '127.0.0.1', challenge['challenge_id'], '99')
    assert sent == []
    result = service.send_verified('13800000001', 'login', '127.0.0.1', challenge['challenge_id'], answer)
    assert result['retry_after'] == 60 and len(sent) == 1
    with pytest.raises(BusinessException):
        service.send_verified('13800000001', 'login', '127.0.0.1', challenge['challenge_id'], answer)
    assert len(sent) == 1


@pytest.mark.parametrize('phone,purpose,ip,expired', [
    ('13800000002', 'login', '127.0.0.1', False),
    ('13800000001', 'register', '127.0.0.1', False),
    ('13800000001', 'login', '127.0.0.2', False),
    ('13800000001', 'login', '127.0.0.1', True),
])
def test_math_challenge_binding_and_expiry_prevent_sms(harness, phone, purpose, ip, expired):
    service, sent = harness
    challenge = service.create_math_challenge('13800000001', 'login', '127.0.0.1')
    if expired:
        service.redis.delete(service.prefix + 'math:' + challenge['challenge_id'])
    with pytest.raises(BusinessException):
        service.send_verified(phone, purpose, ip, challenge['challenge_id'], math_answer(challenge))
    assert sent == []
    assert not service.redis.exists(service.prefix + 'global:daily')


def test_sms_request_requires_math_challenge():
    from pydantic import ValidationError
    from applications.hidata_backend.hidata_common_backend.src.schema.phone_auth_schema import SendCodeRequest
    with pytest.raises(ValidationError):
        SendCodeRequest(phone='13800000001', purpose='login', agreed_to_terms=True)


def test_tencent_http_success_requires_per_number_ok(harness, monkeypatch):
    from tencentcloud.sms.v20210111.sms_client import SmsClient
    service, _ = harness
    requests = []
    def fake_send(client, request):
        requests.append(request)
        return SimpleNamespace(RequestId='test-request', SendStatusSet=[SimpleNamespace(Code='FailedOperation.InsufficientBalance')])
    monkeypatch.setattr(SmsClient, 'SendSms', fake_send)
    with pytest.raises(BusinessException) as exc: send_sms('13800000001', '123456', 'register', service.config)
    assert '余额' not in exc.value.message and exc.value.status_code == 503
    assert requests[0].PhoneNumberSet == ['+8613800000001']
    assert requests[0].TemplateId == 'register' and requests[0].TemplateParamSet == ['123456']
    monkeypatch.setattr(SmsClient, 'SendSms', lambda *_: SimpleNamespace(RequestId='ok', SendStatusSet=[SimpleNamespace(Code='Ok')]))
    send_sms('13800000001', '123456', 'login', service.config)
