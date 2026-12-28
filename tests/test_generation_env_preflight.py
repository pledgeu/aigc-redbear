from scripts.check_generation_env import check


def environment():
    return {
        'APP_ENV': 'production', 'DATABASE_HOST': 'db', 'DATABASE_PORT': '5432',
        'DATABASE_NAME': 'hidata', 'DATABASE_USER': 'backend', 'DATABASE_PASSWORD': 'test-only',
        'REDIS_HOST': 'redis', 'REDIS_PORT': '6379', 'REDIS_DB': '0',
        'GENERATION_QUOTE_SECRET': 'q' * 32, 'INTERNAL_SERVICE_SECRET': 'i' * 32,
        'JWT_SECRET': 'j' * 32, 'JWT_ALGORITHM': 'HS256', 'JWT_ISSUER': 'hidata',
        'JWT_AUDIENCE': 'backend', 'JWT_AUDIENCES': 'backend,canvas',
        'GENERATION_QUOTE_ALGORITHM': 'HS256', 'GENERATION_QUOTE_EXPIRE_SECONDS': '300',
        'AUTH_PUBLIC_BASE_URL': 'https://example.invalid', 'COOKIE_SECURE': 'true',
        'JWT_LEGACY_CLAIMS_ALLOWED': 'false', 'INTEGRATION_MOCK_ENABLED': 'false',
        'INTERNAL_MEDIA_MOCK_ENABLED': 'false', 'PAYMENT_MOCK_ENABLED': 'false',
        'PAYMENT_SANDBOX_ENABLED': 'false', 'CELERY_BROKER_URL': 'redis://redis/1',
        'CELERY_TASK_DEFAULT_QUEUE': 'generation', 'CELERY_MAINTENANCE_QUEUE': 'maintenance',
        'CELERY_TASK_TIME_LIMIT': '1860', 'CELERY_TASK_SOFT_TIME_LIMIT': '1800',
        'CELERY_BROKER_VISIBILITY_TIMEOUT': '7200', 'CELERY_DISPATCH_RECOVERY_GRACE_SECONDS': '30',
        'CELERY_DISPATCH_RECOVERY_INTERVAL_SECONDS': '60', 'CELERY_DISPATCH_RECOVERY_BATCH_SIZE': '100',
    }


def test_valid_generation_env_preserves_existing_optional_grace():
    assert check(environment(), 'celery') == []


def test_missing_or_short_quote_secret_is_rejected_without_printing_values():
    values = environment()
    values['GENERATION_QUOTE_SECRET'] = 'never-print-this'
    errors = check(values, 'celery')
    assert any('GENERATION_QUOTE_SECRET' in error for error in errors)
    assert all(values['GENERATION_QUOTE_SECRET'] not in error for error in errors)


def test_profiled_empty_secret_wins_over_plain_value():
    values = environment()
    values['PROD_GENERATION_QUOTE_SECRET'] = ''
    assert any('GENERATION_QUOTE_SECRET' in error for error in check(values, 'celery'))


def test_redis_stream_production_does_not_require_celery():
    values = {key: value for key, value in environment().items() if not key.startswith('CELERY_')}
    values.update(GENERATION_STREAM_KEY='generation:tasks', GENERATION_OUTBOX_SCOPE='production')
    assert check(values, 'redis-stream') == []
    assert check(values, 'celery')


def test_conflicting_worker_limits_and_placeholder_credentials_are_rejected():
    values = environment()
    values.update(CELERY_TASK_SOFT_TIME_LIMIT='2000', CELERY_BROKER_VISIBILITY_TIMEOUT='900', JWT_SECRET='<production-secret>')
    errors = check(values, 'celery')
    assert any('hard limit' in error for error in errors)
    assert any('JWT_SECRET' in error for error in errors)


def test_rsa_auth_does_not_require_hmac_jwt_secret():
    values = environment()
    values.update(JWT_ALGORITHM='RS256', JWT_SECRET='', JWT_PRIVATE_KEY='test-key', JWT_PUBLIC_KEY='test-public', JWT_KEY_ID='test')
    assert check(values, 'celery') == []
