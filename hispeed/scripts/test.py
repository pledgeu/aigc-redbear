"""Offline regression runner; never loads private supplier credentials."""
from pathlib import Path
import os,sys,subprocess
from dotenv import dotenv_values
ROOT=Path(__file__).resolve().parents[1]
env=dict(os.environ)
for key in list(env):
    if key.startswith(('DEV_','PROD_','STAGING_','TEST_')):env.pop(key)
for path in [ROOT/'env/aiend.env.example',ROOT/'env/backend.env.example',ROOT/'env/offline.env']:
    env.update({k:v for k,v in dotenv_values(path).items() if v is not None})
env.pop("OSPREY_SEEDANCE_25_API_KEY", None)
for key in env.copy():
    if any(word in key for word in ['SECRET','API_KEY','ACCESS_KEY']):env[key]='offline-test-secret-at-least-thirty-two-bytes'
env.update(APP_ENV='development',NO_PROXY='*',no_proxy='*',PYTHONPATH=str(ROOT),
    JWT_SECRET='offline-test-secret-at-least-thirty-two-bytes',JWT_ISSUER='hidata-common',
    JWT_AUDIENCE='hidata_common_backend',JWT_AUDIENCES='hidata_common_backend,hidata_manage_backend,hidata_canvas_backend',
    ALIBAILIAN_API_KEY='offline-test',HUOSHANFANGZHOU_API_KEY='offline-test',
    ALIBAILIAN_ENDPOINT='https://dashscope.aliyuncs.com/api/v1',HUOSHANFANGZHOU_ENDPOINT='https://ark.cn-beijing.volces.com/api/v3',
    DATABASE_HOST='127.0.0.1',DATABASE_PORT='1',DATABASE_NAME='offline',DATABASE_USER='offline',DATABASE_PASSWORD='offline',
    REDIS_HOST='127.0.0.1',REDIS_PORT='1',CELERY_BROKER_URL='redis://127.0.0.1:1/0',
    ALIYUN_OSS_REGION='cn-guangzhou',ALIYUN_OSS_BUCKET='offline',ALIYUN_OSS_ACCESS_KEY_ID='offline',ALIYUN_OSS_ACCESS_KEY_SECRET='offline')
if __name__ == "__main__":
    args=sys.argv[1:] or [str(ROOT/'applications/hidata_aiend/tests'),str(ROOT/'applications/hidata_backend/hidata_common_backend/tests'),str(ROOT/'applications/hidata_backend/hidata_manage_backend/tests')]
    raise SystemExit(subprocess.call([sys.executable,'-m','pytest','-c',str(ROOT/'pytest.ini'),'-q',*args],cwd=ROOT,env=env))
