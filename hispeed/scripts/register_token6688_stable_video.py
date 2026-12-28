"""Register 视频稳定 locally; prefer its compatible official Seedance 2.0 routes."""
import argparse
import json

from applications.hidata_backend.shared.providers.token6688_video import STABLE_CATALOG, STABLE_MODELS, STABLE_PROVIDER
from scripts.register_token6688_video import register as register_catalog


def policy_value(value):
    """Production retains JSON-string policies from older admin versions."""
    if isinstance(value, str):
        value = json.loads(value)
    if value is None:
        return {'version': 1}
    if not isinstance(value, dict):
        raise ValueError('供应商路由配置必须是JSON对象')
    return dict(value)


def register(apply=False):
    options = dict(models=STABLE_MODELS, provider_code=STABLE_PROVIDER,
                   key_name=STABLE_CATALOG['key_name'], credential_env=STABLE_CATALOG['credential_env'])
    if not apply:
        register_catalog(False, **options)
        return
    from django.db import transaction
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import family_routes, route_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    with transaction.atomic():
        register_catalog(True, **options)
        for family in dict.fromkeys(s['preferred_family'] for s in STABLE_MODELS.values() if s.get('preferred_family')):
            row = SystemConfig.objects.filter(config_key=route_key(family), status=1).first()
            policy = policy_value(row.config_value) if row else {'version': 1}
            enabled = list(policy.get('enabled_provider_codes') or family_routes(family))
            policy.update(primary_provider_code=STABLE_PROVIDER,
                          enabled_provider_codes=list(dict.fromkeys([STABLE_PROVIDER, *enabled])),
                          strategy='priority')
            policy.setdefault('cooldown_seconds', 60)
            SystemConfig.objects.update_or_create(config_key=route_key(family), defaults={
                'config_value': policy, 'status': 1, 'is_public': False})
        transaction.on_commit(AiService.clear_catalog_cache)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply)
