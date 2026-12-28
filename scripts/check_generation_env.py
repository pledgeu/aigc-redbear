#!/usr/bin/env python3
"""Offline preflight of explicit deployment env files; never print secret values."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import dotenv_values


def check(values: dict[str, str | None], queue: str) -> list[str]:
    errors: list[str] = []
    environment = str(values.get('APP_ENV') or '').strip().lower()
    if environment != 'production':
        errors.append('APP_ENV must be production')

    def value(name: str) -> str:
        # Match runtime settings: a profiled value, even an empty one, wins.
        raw = values.get(f'PROD_{name}')
        return str((values.get(name) if raw is None else raw) or '').strip()

    def required(name: str) -> str:
        raw = value(name)
        if not raw or '<' in raw or '${' in raw:
            errors.append(f'{name} must be configured')
        return raw

    def secret(name: str):
        raw = required(name)
        if len(raw.encode('utf-8')) < 32 or any(marker in raw.lower() for marker in ('change-me', 'changeme', 'replace-me', 'example-secret')):
            errors.append(f'{name} must contain at least 32 provisioned bytes')

    def integer(name: str, minimum: int, maximum: int) -> int | None:
        try:
            raw = int(value(name))
        except (TypeError, ValueError):
            errors.append(f'{name} must be an integer')
            return None
        if not minimum <= raw <= maximum:
            errors.append(f'{name} must be {minimum}..{maximum}')
        return raw

    def boolean(name: str, expected: bool):
        accepted = {'true', '1', 'yes', 'on'} if expected else {'false', '0', 'no', 'off'}
        if value(name).lower() not in accepted:
            errors.append(f'{name} must be {str(expected).lower()}')

    for name in ('DATABASE_HOST', 'DATABASE_PORT', 'DATABASE_NAME', 'DATABASE_USER', 'DATABASE_PASSWORD', 'REDIS_HOST', 'REDIS_PORT', 'JWT_ISSUER', 'JWT_AUDIENCE', 'JWT_AUDIENCES', 'AUTH_PUBLIC_BASE_URL'):
        required(name)
    integer('DATABASE_PORT', 1, 65535)
    integer('REDIS_PORT', 1, 65535)
    integer('REDIS_DB', 0, 65535)
    secret('GENERATION_QUOTE_SECRET')
    secret('INTERNAL_SERVICE_SECRET')
    algorithm = required('JWT_ALGORITHM').upper()
    if algorithm in {'HS256', 'HS384', 'HS512'}:
        secret('JWT_SECRET')
    elif algorithm in {'RS256', 'RS384', 'RS512'}:
        for name in ('JWT_PRIVATE_KEY', 'JWT_PUBLIC_KEY', 'JWT_KEY_ID'):
            required(name)
    else:
        errors.append('JWT_ALGORITHM is not supported')
    if value('GENERATION_QUOTE_ALGORITHM') not in {'HS256', 'HS384', 'HS512'}:
        errors.append('GENERATION_QUOTE_ALGORITHM must use HMAC')
    integer('GENERATION_QUOTE_EXPIRE_SECONDS', 30, 3600)
    boolean('COOKIE_SECURE', True)
    for name in ('JWT_LEGACY_CLAIMS_ALLOWED', 'INTEGRATION_MOCK_ENABLED', 'INTERNAL_MEDIA_MOCK_ENABLED', 'PAYMENT_MOCK_ENABLED', 'PAYMENT_SANDBOX_ENABLED'):
        boolean(name, False)
    audiences = {item.strip() for item in value('JWT_AUDIENCES').split(',')}
    if value('JWT_AUDIENCE') not in audiences:
        errors.append('JWT_AUDIENCE must be included in JWT_AUDIENCES')
    if value('AUTH_SESSIONS_ENABLED').lower() in {'1', 'true', 'yes', 'on'}:
        secret('AUTH_SESSION_HASH_SECRET')
    if queue == 'celery':
        for name in ('CELERY_BROKER_URL', 'CELERY_TASK_DEFAULT_QUEUE', 'CELERY_MAINTENANCE_QUEUE'):
            required(name)
        hard = integer('CELERY_TASK_TIME_LIMIT', 1, 86400)
        soft = integer('CELERY_TASK_SOFT_TIME_LIMIT', 1, 86400)
        visibility = integer('CELERY_BROKER_VISIBILITY_TIMEOUT', 1, 604800)
        if hard is not None and soft is not None and soft >= hard:
            errors.append('CELERY_TASK_SOFT_TIME_LIMIT must be below the hard limit')
        if hard is not None and visibility is not None and visibility <= hard:
            errors.append('CELERY_BROKER_VISIBILITY_TIMEOUT must exceed the hard limit')
        integer('CELERY_DISPATCH_RECOVERY_GRACE_SECONDS', 1, 3600)
        integer('CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS', 1, 3600)
        integer('CELERY_DISPATCH_RECOVERY_BATCH_SIZE', 1, 1000)
        if value('GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS'):
            integer('GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS', 1, 3600)
    elif queue == 'redis-stream':
        # The production monolith owns stream leases/outbox. Do not require or
        # introduce Celery settings into that architecture.
        for name in ('GENERATION_STREAM_KEY', 'GENERATION_OUTBOX_SCOPE'):
            required(name)
    else:
        errors.append('queue must be celery or redis-stream')
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, action='append', required=True, help='Actual service env files, in override order')
    parser.add_argument('--queue', choices=('celery', 'redis-stream'), required=True)
    args = parser.parse_args()
    values: dict[str, str | None] = {}
    for path in args.env_file:
        if not path.is_file():
            print(json.dumps({'status': 'FAIL', 'errors': ['Environment file does not exist']}))
            return 1
        # No ambient shell/.env interpolation, imports of services or network I/O.
        values.update(dotenv_values(path, interpolate=False))
    errors = check(values, args.queue)
    print(json.dumps({'status': 'FAIL' if errors else 'PASS', 'queue': args.queue, 'errors': errors}, indent=2))
    return int(bool(errors))


if __name__ == '__main__':
    raise SystemExit(main())
