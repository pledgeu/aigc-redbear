"""Shared Redis limits and one-time, purpose-bound SMS challenges. Fail closed."""
import hashlib
import hmac
import secrets
from redis.exceptions import RedisError

from applications.hidata_backend.hidata_common_backend.src.provider.sms import SmsConfig, send_sms
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

# All limits and the cooldown are checked/reserved atomically, across purposes.
RESERVE = """
if redis.call('EXISTS', KEYS[1]) == 1 then return math.max(1, redis.call('TTL', KEYS[1])) end
for i=2,4 do
 if tonumber(redis.call('GET', KEYS[i]) or '0') >= tonumber(ARGV[i]) then return -1 end
end
redis.call('SET', KEYS[1], '1', 'EX', ARGV[1])
for i=2,4 do
 local n = redis.call('INCR', KEYS[i])
 if n == 1 then redis.call('EXPIRE', KEYS[i], i == 3 and 3600 or 86400) end
end
return 0
"""
VERIFY = """
local stored = redis.call('HGET', KEYS[1], 'digest')
if not stored then return 0 end
local attempts = redis.call('HINCRBY', KEYS[1], 'attempts', 1)
if stored == ARGV[1] then redis.call('DEL', KEYS[1]); return 1 end
if attempts >= 5 then redis.call('DEL', KEYS[1]) end
return 0
"""
VERIFY_LIMIT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], 3600) end
return n
"""


class SmsCodeService:
    def __init__(self, config=None, redis=None, sender=send_sms):
        self.config = config or SmsConfig.load()
        self.config.require_ready()
        if redis is None:
            from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import redis_util
            redis = redis_util.client
            self.prefix = redis_util.namespaced_key('auth:sms:v1:')
        else:
            self.prefix = 'auth:sms:v1:'
        self.redis, self.sender = redis, sender

    def digest(self, value):
        return hmac.new(self.config.hash_secret.encode(), value.encode(), hashlib.sha256).hexdigest()

    def challenge_key(self, phone, purpose):
        return self.prefix + 'code:' + self.digest(phone + ':' + purpose)

    def create_math_challenge(self, phone, purpose, ip):
        """Issue a short-lived challenge bound to this phone, purpose and client."""
        try:
            count = self.redis.eval(VERIFY_LIMIT, 1, self.prefix + 'math-ip:' + self.digest(ip))
            if count > 60:
                raise BusinessException('验证请求较频繁，请稍后再试', 429)
            left, right = secrets.randbelow(20) + 1, secrets.randbelow(20) + 1
            operator = '+' if secrets.randbelow(2) else '-'
            if operator == '-':
                left, right = max(left, right), min(left, right)
            answer = left + right if operator == '+' else left - right
            challenge_id = secrets.token_hex(16)
            key = self.prefix + 'math:' + challenge_id
            digest = self.digest(f'{challenge_id}:{phone}:{purpose}:{ip}:{answer}')
            with self.redis.pipeline(transaction=True) as pipeline:
                pipeline.hset(key, mapping={'digest': digest, 'attempts': 0})
                pipeline.expire(key, 180)
                pipeline.execute()
        except RedisError:
            raise BusinessException('安全验证暂时不可用，请稍后重试', 503) from None
        return {'challenge_id': challenge_id, 'left': left, 'right': right,
                'operator': operator, 'expires_in': 180}

    def send_verified(self, phone, purpose, ip, challenge_id, answer):
        # Consume atomically before reserving SMS quota or calling the provider.
        try:
            accepted = self.redis.eval(
                VERIFY, 1, self.prefix + 'math:' + challenge_id,
                self.digest(f'{challenge_id}:{phone}:{purpose}:{ip}:{answer}'),
            )
        except RedisError:
            raise BusinessException('安全验证暂时不可用，请稍后重试', 503) from None
        if not accepted:
            raise BusinessException('计算结果不正确或题目已失效，请重新验证', 400)
        return self.send(phone, purpose, ip)

    def send(self, phone, purpose, ip):
        phone_key = self.digest(phone)
        keys = [self.prefix + 'cooldown:' + phone_key, self.prefix + 'daily:' + phone_key,
                self.prefix + 'ip:' + self.digest(ip), self.prefix + 'global:daily']
        try:
            wait = self.redis.eval(RESERVE, 4, *keys, self.config.cooldown, 5, 20, self.config.daily_limit)
            if wait:
                error = BusinessException('验证码发送较频繁，请稍后再试', 429)
                if wait > 0:
                    error.retry_after = wait
                raise error
            code = f'{secrets.randbelow(1_000_000):06d}'
            # Failed/uncertain sends retain limits; never retry automatically.
            self.sender(phone, code, purpose, self.config)
            key = self.challenge_key(phone, purpose)
            with self.redis.pipeline(transaction=True) as pipeline:
                pipeline.delete(key)
                pipeline.hset(key, mapping={'digest': self.digest(phone + ':' + purpose + ':' + code), 'attempts': 0})
                pipeline.expire(key, self.config.ttl)
                pipeline.execute()
        except RedisError:
            raise BusinessException('短信验证暂时不可用，请稍后重试', 503) from None
        return {'expires_in': self.config.ttl, 'retry_after': self.config.cooldown}

    def consume(self, phone, purpose, code, ip):
        try:
            attempts = self.redis.eval(VERIFY_LIMIT, 1, self.prefix + 'verify-ip:' + self.digest(ip))
            if attempts > 60:
                raise BusinessException('验证尝试较频繁，请稍后再试', 429)
            accepted = self.redis.eval(VERIFY, 1, self.challenge_key(phone, purpose),
                                       self.digest(phone + ':' + purpose + ':' + code))
        except RedisError:
            raise BusinessException('短信验证暂时不可用，请稍后重试', 503) from None
        if not accepted:
            raise BusinessException('验证码不正确或已失效，请重新获取', 400)
