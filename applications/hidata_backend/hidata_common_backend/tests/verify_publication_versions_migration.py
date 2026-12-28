"""Exercise version backfill, integrity and immutability on temporary PostgreSQL."""
from pathlib import Path
import json
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[4]


def check(socket_path):
    import django
    from django.conf import settings
    settings.configure(INSTALLED_APPS=['django.contrib.contenttypes'], USE_TZ=True, DATABASES={'default': {
        'ENGINE': 'django.db.backends.postgresql', 'NAME': 'postgres', 'USER': 'publication_test',
        'HOST': socket_path, 'PORT': '55442', 'OPTIONS': {'options': '-c search_path=hidata_common,public'}}})
    django.setup()
    from django.db import connection, connections, transaction, DatabaseError
    sql = (ROOT/'lab/postgresql/manual/20261204_hispeed_publication_versions.sql').read_text()
    with connection.cursor() as cursor:
        cursor.execute('CREATE SCHEMA hidata_common')
        cursor.execute('CREATE TABLE ai_models(id BIGSERIAL PRIMARY KEY, code TEXT, pricing_config JSONB)')
        cursor.execute('CREATE TABLE open_image_connections(id UUID PRIMARY KEY)')
        cursor.execute('CREATE TABLE open_media_connections(id UUID PRIMARY KEY)')
        cursor.execute("""CREATE TABLE open_model_publications(
            id BIGSERIAL PRIMARY KEY, model_id BIGINT REFERENCES ai_models(id), task_type TEXT,
            open_image_connection_id UUID, open_media_connection_id UUID, display_name TEXT, description TEXT,
            defaults JSONB, parameters JSONB, updated_at TIMESTAMPTZ DEFAULT NOW())""")
        cursor.execute("""INSERT INTO ai_models(code,pricing_config) VALUES ('old-model', '{"quote_rule":{"strategy":"fixed","price":"0.03"}}')""")
        cursor.execute("""INSERT INTO open_model_publications(model_id,task_type,display_name,description,defaults,parameters)
                          VALUES (1,'text_to_audio','Original','old description','{}','{}')""")
        cursor.execute(sql)
        cursor.execute(sql)
        cursor.execute('SELECT active_version,input_schema FROM open_model_publications WHERE id=1')
        current, schema = cursor.fetchone()
        assert current == 1 and (json.loads(schema) if isinstance(schema, str) else schema) == {}
        cursor.execute('SELECT version,snapshot FROM open_model_publication_versions WHERE publication_id=1')
        rows = cursor.fetchall()
        assert len(rows) == 1 and rows[0][0] == 1
        snapshot = json.loads(rows[0][1]) if isinstance(rows[0][1], str) else rows[0][1]
        assert snapshot['model_code'] == 'old-model'
        assert snapshot['pricing_config']['quote_rule']['price'] == '0.03'
        for statement in ('UPDATE open_model_publication_versions SET snapshot=\'{}\' WHERE id=1',
                          'DELETE FROM open_model_publication_versions WHERE id=1'):
            try:
                with transaction.atomic():
                    cursor.execute(statement)
            except DatabaseError as error:
                assert 'immutable' in str(error)
            else:
                raise AssertionError('Revision mutation was accepted')
        cursor.execute("""INSERT INTO open_model_publication_versions(publication_id,model_id,version,snapshot)
                          SELECT publication_id,model_id,2,snapshot FROM open_model_publication_versions WHERE id=1""")
        cursor.execute('UPDATE open_model_publications SET active_version=2 WHERE id=1')
        cursor.execute('SELECT COUNT(*) FROM open_model_publication_versions')
        assert cursor.fetchone()[0] == 2
    connections.close_all()
    print('PASS: migration twice, legacy v1 backfill, frozen tariff, immutable history and version activation')


if __name__ == '__main__':
    binaries = Path(subprocess.check_output(['pg_config', '--bindir'], text=True).strip())
    with tempfile.TemporaryDirectory(prefix='hispeed-versions-', dir='/tmp') as scratch:
        data = str(Path(scratch)/'data')
        ctl = [str(binaries/'pg_ctl'), '-D', data, '-w']
        subprocess.run([str(binaries/'initdb'), '-D', data, '-U', 'publication_test', '-A', 'trust', '--no-locale'],
                       check=True, stdout=subprocess.DEVNULL)
        subprocess.run([*ctl, '-o', f"-h '' -k {scratch} -p 55442 -F", '-l', str(Path(scratch)/'postgres.log'), 'start'],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            check(scratch)
        finally:
            subprocess.run([*ctl, '-m', 'fast', 'stop'], check=True, stdout=subprocess.DEVNULL)
