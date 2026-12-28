"""Validate additive media DDL on a disposable PostgreSQL Unix-socket cluster."""
from pathlib import Path
import json
import runpy
import subprocess
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[4]


def check(socket_path):
    import django
    from django.conf import settings
    settings.configure(INSTALLED_APPS=['django.contrib.contenttypes'], USE_TZ=True, DATABASES={'default': {
        'ENGINE':'django.db.backends.postgresql','NAME':'postgres','USER':'media_test','HOST':socket_path,
        'PORT':'55440','OPTIONS':{'options':'-c search_path=hidata_common,public'}}})
    django.setup()
    from django.db import connection, connections, transaction, IntegrityError
    sql = (ROOT/'lab/postgresql/manual/20261203_open_platform_media_connections.sql').read_text()
    with connection.cursor() as cursor:
        cursor.execute('CREATE SCHEMA hidata_common')
        cursor.execute('CREATE TABLE hidata_common.open_model_publications(id BIGSERIAL PRIMARY KEY)')
        cursor.execute(sql)
        cursor.execute(sql)
        identifier=uuid4()
        cursor.execute('INSERT INTO open_media_connections(id,label,task_type,base_url,upstream_model,secret_ref) VALUES (%s,%s,%s,%s,%s,%s)',
            [identifier,'test','text_to_audio','https://supplier.example.test/api/v3','vendor/tts','HIDATA_OPEN_MEDIA_KEY_A'])
        cursor.execute('INSERT INTO open_model_publications(open_media_connection_id) VALUES (%s)',[identifier])
        try:
            with transaction.atomic():
                cursor.execute('INSERT INTO open_model_publications(open_media_connection_id) VALUES (%s)',[uuid4()])
        except IntegrityError:
            pass
        else:
            raise AssertionError('Missing connection FK protection')
        cursor.execute('SELECT COUNT(*) FROM open_model_publications')
        assert cursor.fetchone()[0]==1
        token_sql = (ROOT/'lab/postgresql/manual/20261204_hispeed_token6688_connection.sql').read_text()
        cursor.execute(token_sql)
        cursor.execute(token_sql)
        cursor.execute('INSERT INTO open_media_connections(id,label,protocol,task_type,base_url,upstream_model,lane_id,secret_ref) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
            [uuid4(),'music','token6688_v1','text_to_audio','https://supplier.example.test','sn-music','music@APM:default','HIDATA_OPEN_MEDIA_KEY_B'])
        cursor.execute('SELECT lane_id FROM open_media_connections WHERE id=%s',[identifier])
        assert cursor.fetchone()[0]==''
        try:
            with transaction.atomic():
                cursor.execute('UPDATE open_media_connections SET protocol=%s WHERE id=%s',['unsupported',identifier])
        except IntegrityError:
            pass
        else:
            raise AssertionError('Missing protocol constraint')
        # H-12: an old token migration must not narrow the protocol constraint
        # after runtime catalog rows already exist. Repeat in both sequences.
        supplier_sql = (ROOT/'lab/postgresql/manual/20261204_hispeed_supplier_catalog.sql').read_text()
        cursor.execute(supplier_sql)
        runtime_id = uuid4()
        cursor.execute('INSERT INTO open_media_connections(id,label,protocol,task_type,base_url,upstream_model,secret_ref) VALUES (%s,%s,%s,%s,%s,%s,%s)',
            [runtime_id,'runtime','token6688_runtime_v1','text_to_image','https://supplier.example.test','fixture','HIDATA_OPEN_MEDIA_KEY_C'])
        for migration in (token_sql, supplier_sql, supplier_sql, token_sql):
            cursor.execute(migration)
        cursor.execute('SELECT protocol,task_type FROM open_media_connections WHERE id=%s',[runtime_id])
        assert cursor.fetchone() == ('token6688_runtime_v1','text_to_image')
        state_sql = (ROOT/'lab/postgresql/manual/20261204_hispeed_import_state.sql').read_text()
        cursor.execute(state_sql)
        cursor.execute(state_sql)
        cursor.execute('SELECT supplier_sync_state FROM open_model_publications')
        state = cursor.fetchone()[0]
        assert (json.loads(state) if isinstance(state,str) else state) == {}
    connections.close_all()
    print('PASS: token/catalog migrations in both sequences; repeated state migration; old/runtime rows and FK/protocol constraints preserved.')


if __name__=='__main__':
    runpy.run_path(str(ROOT/'deploy/releases/20261203-open-platform-step1/run_offline_tests.py'))
    binaries=Path(subprocess.check_output(['pg_config','--bindir'],text=True).strip())
    with tempfile.TemporaryDirectory(prefix='hidata-media-',dir='/tmp') as scratch:
        data=str(Path(scratch)/'data')
        ctl=[str(binaries/'pg_ctl'),'-D',data,'-w']
        subprocess.run([str(binaries/'initdb'),'-D',data,'-U','media_test','-A','trust','--no-locale'],check=True,stdout=subprocess.DEVNULL)
        subprocess.run([*ctl,'-o',f"-h '' -k {scratch} -p 55440 -F",'-l',str(Path(scratch)/'postgres.log'),'start'],check=True,stdout=subprocess.DEVNULL)
        try: check(scratch)
        finally: subprocess.run([*ctl,'-m','fast','stop'],check=True,stdout=subprocess.DEVNULL)
