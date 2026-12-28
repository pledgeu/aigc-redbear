"""Preview or apply the two Canvas-only Nano Banana 3 variants locally."""
import argparse
import importlib.util
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    from applications.hidata_backend.shared.providers import nano_banana_3 as nano
    if not args.apply:
        print(json.dumps({'name':nano.NAME,'models':nano.CODES,'module':'canvas','sale':nano.SALE,
                          'pricing':{code:nano.pricing(code) for code in nano.CODES}},ensure_ascii=False,indent=2))
        return
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
    if connection.settings_dict['HOST'] not in {'localhost','127.0.0.1','::1'}:raise ValueError('Use the guarded production release for remote databases')
    path=Path(__file__).resolve().parents[1]/'deploy/releases/20261209-wavespeed-nano-banana-3/catalog.py'
    spec=importlib.util.spec_from_file_location('nano_catalog',path);catalog=importlib.util.module_from_spec(spec);spec.loader.exec_module(catalog)
    command={'expected_database':connection.settings_dict['NAME']}
    with transaction.atomic():
        if not AiModel.objects.filter(code__in=nano.CODES,status=1).exists():catalog.operation({**command,'action':'prepare'})
        result=catalog.operation({**command,'action':'activate'})
    print(json.dumps({'models':[{'id':m['id'],'code':m['code'],'status':m['status']} for m in result['models']]}))


if __name__=='__main__':main()
