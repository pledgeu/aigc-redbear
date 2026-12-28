"""Register Seedream 5.5 locally; preview by default, --apply writes local DB only."""
import argparse
from copy import deepcopy

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

CODE = 'doubao-seedream-5-5'
SOURCE = 'doubao-seedream-5-0-pro'


def register(apply=False):
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import RUNTIME_MODEL_PRICING_CONFIGS
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, tariff_key
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get('HOST') or '')
    if apply and host not in {'', 'localhost', '127.0.0.1', '::1'} and not host.startswith('/'):
        raise ValueError('只允许初始化本地数据库；生产目录请使用发布 SQL')
    price = deepcopy(RUNTIME_MODEL_PRICING_CONFIGS[CODE])
    print(CODE, 'text_to_image,image_edit', '1k,1.5k,2k', 'existing Ark credentials')
    if not apply:
        return
    provider = AiProvider.objects.get(code='huoshanfangzhou', status=1)
    with transaction.atomic():
        model, created = AiModel.objects.get_or_create(code=CODE, defaults={
            'provider': provider, 'name': 'Seedream 5.5', 'model_type': 'image',
            'input_types': ['text', 'image'], 'output_types': ['image'],
            'default_params': {'size': '2k', 'max_images': 1, 'output_format': 'png'},
            'pricing_config': price, 'status': 1,
        })
        if model.provider_id != provider.pk:
            raise ValueError('模型已绑定其他服务商，拒绝覆盖')
        for module in MODULES:
            source = SystemConfig.objects.filter(config_key=tariff_key(module, SOURCE), status=1).first()
            if source:
                config = deepcopy(source.config_value)
                config['cost_config'] = price
                SystemConfig.objects.get_or_create(config_key=tariff_key(module, CODE), defaults={
                    'config_value': config, 'status': 1, 'is_public': False,
                })
        source_access = SystemConfig.objects.filter(config_key=access_key(SOURCE), status=1).first()
        if source_access:
            SystemConfig.objects.get_or_create(config_key=access_key(CODE), defaults={
                'config_value': deepcopy(source_access.config_value), 'status': 1, 'is_public': False,
            })
        transaction.on_commit(AiService.clear_catalog_cache)
        print('created' if created else 'preserved existing model')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    setup_django()
    register(args.apply)
