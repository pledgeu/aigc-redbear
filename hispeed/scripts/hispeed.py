#!/usr/bin/env python3
"""HiSpeed standalone lifecycle. Standard library only until the venv is installed."""
from pathlib import Path
import argparse
import base64
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.runtime'
REGISTRY = STATE / 'processes.json'
APP = 'applications.hidata_backend.hidata_common_backend.src.config.celery_app:celery_app'
HTTP = build_opener(ProxyHandler({}))


def private_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        f.write(text)


def fresh_settings():
    values = dict(
        # Read the owner's 0600 bind-mount without ever selecting root in Docker.
        HISPEED_CONTAINER_UID=str(getattr(os, 'getuid', lambda: 10001)() or 10001),
        APP_ENV='development', API_VERSION='1', DATABASE_USER='hispeed', DATABASE_PASSWORD=secrets.token_urlsafe(24),
        DATABASE_NAME='hispeed', DATABASE_HOST='127.0.0.1', DATABASE_PORT='15480',
        REDIS_HOST='127.0.0.1', REDIS_PORT='16480', REDIS_DB='0', REDIS_USERNAME='', REDIS_PASSWORD='',
        REDIS_KEY_PREFIX='hispeed', CELERY_BROKER_URL='redis://127.0.0.1:16480/0',
        CELERY_TASK_DEFAULT_QUEUE='generation', CELERY_MAINTENANCE_QUEUE='maintenance', OPEN_PLATFORM_WEBHOOK_QUEUE='open_webhooks',
        HIDATA_AIEND_SERVICE_URL='http://127.0.0.1:18540', HIDATA_COMMON_BACKEND_SERVICE_URL='http://127.0.0.1:18541',
        HIDATA_MANAGE_BACKEND_SERVICE_URL='http://127.0.0.1:18542',
        HIDATA_COMMON_FRONTEND_SERVICE_URL='http://127.0.0.1:18573', HIDATA_MANAGE_FRONTEND_SERVICE_URL='http://127.0.0.1:18577',
        AUTH_PUBLIC_BASE_URL='http://127.0.0.1:18541', PAYMENT_PUBLIC_BASE_URL='http://127.0.0.1:18573',
        CORS_ALLOWED_ORIGINS='http://127.0.0.1:18573,http://localhost:18573,http://127.0.0.1:18577,http://localhost:18577,http://hispeed.localhost:18573,http://hispeed.localhost:18577',
        JWT_ALGORITHM='HS256', JWT_ISSUER='hidata-common', JWT_AUDIENCE='hidata_common_backend',
        JWT_AUDIENCES='hidata_common_backend,hidata_manage_backend', JWT_EXPIRE_MINUTES='15',
        JWT_LEGACY_CLAIMS_ALLOWED='false', AUTH_SESSIONS_ENABLED='true', REFRESH_TOKEN_EXPIRE_DAYS='14', REFRESH_ROTATION_GRACE_SECONDS='10',
        COOKIE_DOMAIN='', COOKIE_SECURE='false', HISPEED_STORAGE='local',
        HISPEED_ADMIN_ACCOUNT='hispeed_admin', HISPEED_ADMIN_PASSWORD=secrets.token_urlsafe(18), HISPEED_INITIAL_POINTS='0',
        HISPEED_CONSOLE_ACCOUNTS='*', ADMIN_ALLOWED_ACCOUNTS='hispeed_admin',
        INTEGRATION_MOCK_ENABLED='false', INTERNAL_MEDIA_MOCK_ENABLED='false', ADMIN_MOCK_ENABLED='false',
        PAYMENT_MOCK_ENABLED='false', PAYMENT_SANDBOX_ENABLED='false', ALIPAY_ENABLED='false', WECHAT_PAY_ENABLED='false',
        SMS_AUTH_ENABLED='false', GENERATION_QUOTE_ALGORITHM='HS256', GENERATION_QUOTE_EXPIRE_SECONDS='300',
        OPEN_PLATFORM_SUBMISSIONS_PER_MINUTE='60', OPEN_PLATFORM_APPLICATION_CONCURRENCY='2', OPEN_PLATFORM_ACCOUNT_CONCURRENCY='10',
        INTERNAL_SERVICE_ALLOWED_CALLERS='hidata_common_backend,hidata_manage_backend', INTERNAL_SERVICE_MAX_SKEW_SECONDS='300',
    )
    for key in ['JWT_SECRET','AUTH_SESSION_HASH_SECRET','GENERATION_QUOTE_SECRET','AIEND_INTERNAL_SERVICE_SECRET','INTERNAL_SERVICE_SECRET','SMS_CODE_HASH_SECRET']:
        values[key] = secrets.token_urlsafe(48)
    for key in ['HIDATA_OPEN_MEDIA_MASTER_KEY','HIDATA_OPEN_IMAGE_MASTER_KEY','HIDATA_WEBHOOK_MASTER_KEY']:
        values[key] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return values


def configure():
    if (ROOT / '.env').exists():
        print('Existing .env retained')
        return
    values = fresh_settings()
    # Keep imported encrypted supplier connections decryptable. No credentials are printed.
    inherited = {}
    for path in [ROOT/'env/backend.env',ROOT/'env/aiend.env']:
        if path.exists():
            for line in path.read_text().splitlines():
                key,sep,value=line.partition('=')
                if sep: inherited[key]=value.strip().strip('"').strip("'")
    for key in ['HIDATA_OPEN_MEDIA_MASTER_KEY','HIDATA_OPEN_IMAGE_MASTER_KEY','HIDATA_WEBHOOK_MASTER_KEY']:
        values[key]=inherited.get(key) or values[key]
    private_write(ROOT/'.env', '# Generated private configuration. Keep this file with database backups.\n' + ''.join(f'{k}={v}\n' for k,v in values.items()))
    print('Created .env (0600); account/password are stored there, not printed')


def python():
    path=ROOT/'.venv/bin/python'
    if not path.exists(): raise RuntimeError('Run: python3 scripts/hispeed.py install')
    return str(path)


def node():
    path=os.environ.get('HISPEED_NODE') or shutil.which('node')
    if not path: raise RuntimeError('Node 24 required; set HISPEED_NODE')
    major=int(subprocess.check_output([path,'-p','process.versions.node.split(".")[0]'],text=True))
    if major < 24: raise RuntimeError('Node 24 or newer required; set HISPEED_NODE to its executable')
    return path


def install():
    if sys.version_info < (3,12): raise RuntimeError('Run install with Python 3.12 or newer')
    if not (ROOT/'.venv').exists(): subprocess.run([sys.executable,'-m','venv',str(ROOT/'.venv')],check=True)
    subprocess.run([python(),'-m','pip','install','-r','requirements.txt'],cwd=ROOT,check=True)
    n=node(); env=dict(os.environ,PATH=str(Path(n).parent)+os.pathsep+os.environ['PATH'])
    npm=Path(n).parent/'npm'
    for directory in ['frontend','admin']:
        subprocess.run([str(npm),'ci'],cwd=ROOT/directory,env=env,check=True)


def environment(service='backend',docker=False):
    from runtime import load_environment
    return load_environment(service,docker=docker)


def healthy(url):
    try:
        with HTTP.open(url,timeout=2) as r: return r.status==200
    except Exception: return False


def wait_http(url,process):
    for _ in range(90):
        if process.poll() is not None: raise RuntimeError(f'Service exited; inspect {STATE}/logs')
        if healthy(url): return
        time.sleep(.5)
    raise RuntimeError(f'Health check timed out: {url}')


def pgtool(name):
    bindir=os.environ.get('HISPEED_PG_BINDIR')
    path=str(Path(bindir)/name) if bindir else shutil.which(name)
    if not path: raise RuntimeError(f'PostgreSQL 16+ tool missing: {name}; set HISPEED_PG_BINDIR')
    return path


def command_service(service, docker=False, *, concurrency=None):
    if concurrency is not None:
        if service != 'worker' or not docker:
            raise ValueError('--concurrency is only for the Docker generation worker')
        if type(concurrency) is not int or not 1 <= concurrency <= 64:
            raise ValueError('Expected 1–64 generation slots per worker container')
    if service=='bootstrap': return [python(),'-m','scripts.bootstrap']
    modules={'backend':'backend:app','aiend':'applications.hidata_aiend.src.main:app','admin':'applications.hidata_backend.hidata_manage_backend.src.main:app'}
    if service in modules:
        port = (8000 if docker else 18540) + {'aiend': 0, 'backend': 1, 'admin': 2}[service]
        command = [python(), '-m', 'uvicorn', modules[service], '--host', '0.0.0.0' if docker else '127.0.0.1',
                   '--port', str(port)]
        if docker and service == 'backend':
            # Absorb bursts of connections from the proxy before ASGI admission.
            # Keep in sync with the backend's namespaced somaxconn in compose.yaml.
            command.extend(['--backlog', '12288'])
        return command
    if service=='beat': return [python(),'-m','celery','-A',APP,'beat','--loglevel=INFO','--schedule',str(STATE/'celerybeat')]
    queues={'worker':'generation','maintenance':'maintenance','webhook':'open_webhooks'}
    if concurrency is not None:
        # Prefork keeps soft/hard timeouts. Recycle large children between tasks
        # (384 MiB RSS in KiB), never interrupt an in-progress delivery.
        pool = ['--pool=prefork', f'--concurrency={concurrency}', '--prefetch-multiplier=1',
                '--max-memory-per-child=393216']
    else:
        pool = ['--concurrency=2'] if docker or sys.platform != 'darwin' else ['--pool=solo', '--concurrency=1']
    return [python(),'-m','celery','-A',APP,'worker','--loglevel=INFO',*pool,'--hostname',service+'@%h','-Q',queues[service]]


def api_workers(env):
    # A single container-wide budget for synchronous Django work. Each
    # Uvicorn child owns an independent AnyIO limiter and connection pool.
    threads = int(env.get('HISPEED_API_THREADS', '24'))
    if not 1 <= threads <= 40:
        raise ValueError('HISPEED_API_THREADS must be between 1 and 40')
    default = min(4, os.cpu_count() or 1, threads)
    workers = int(env.get('HISPEED_API_WORKERS', env.get('WEB_CONCURRENCY', str(default))))
    if not 1 <= workers <= min(4, threads):
        raise ValueError('HISPEED_API_WORKERS must be 1–4 and not exceed HISPEED_API_THREADS')
    env['HISPEED_API_THREADS'] = str(threads // workers)
    if workers > 1:
        # Shared only by children in this container's private tmpfs.
        env['HISPEED_BASE64_LOCK'] = '/tmp/hispeed-base64.lock'
    return workers


def serve(service, docker=False, *, concurrency=None):
    command = command_service(service, docker, concurrency=concurrency)
    STATE.mkdir(exist_ok=True)
    env=environment('aiend' if service=='aiend' else 'backend',docker)
    if service == 'backend' and docker:
        command.extend(['--workers', str(api_workers(env))])
    if concurrency is not None:
        # /tmp is tmpfs. Spill large media to the existing disk-backed runtime
        # volume and avoid starting a full BLAS/OpenMP thread pool per child.
        scratch = STATE / 'worker-tmp'
        scratch.mkdir(mode=0o700, exist_ok=True)
        env.update(TMPDIR=str(scratch), OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
                   MKL_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1')
    if service in {'backend', 'admin', 'aiend'} and env.get('APP_ENV') == 'production':
        command.append('--no-access-log')
        if service != 'aiend' and env.get('HISPEED_PROXY_IP'):
            import ipaddress
            command += ['--forwarded-allow-ips', str(ipaddress.ip_address(env['HISPEED_PROXY_IP']))]
    os.chdir(ROOT);os.execve(command[0],command,env)


def save(registry):
    REGISTRY.write_text(json.dumps(registry,indent=2)+'\n');REGISTRY.chmod(0o600)


def _drain_services(registry, entries, *, workers=False):
    stopped = []
    for entry in entries:
        try:
            # A PID may have been recycled. Never signal its new owner.
            started = subprocess.check_output(['ps', '-p', str(entry['pid']), '-o', 'lstart='], text=True).strip()
            if entry.get('started') and started != entry['started']:
                continue
            args=subprocess.check_output(['ps','-p',str(entry['pid']),'-o','command='],text=True).strip()
            if entry['marker'] not in args:
                raise RuntimeError(f"Cannot verify recorded process {entry['name']}; registry retained")
            if not entry.get('draining'):
                # SIGTERM on Celery's parent starts warm shutdown. Signalling
                # the whole process group would also interrupt active children.
                signal_process = os.kill if workers else os.killpg
                signal_process(entry['pid'],signal.SIGTERM)
                entry['draining'] = True
                save(registry)
            stopped.append(entry['pid'])
        except (ProcessLookupError,subprocess.CalledProcessError): pass
    for _ in range(100):
        remaining = []
        for pid in stopped:
            result = subprocess.run(['ps', '-p', str(pid), '-o', 'stat='], capture_output=True, text=True)
            if result.returncode == 0 and not result.stdout.strip().startswith('Z'):
                remaining.append(pid)
        if not remaining:
            break
        time.sleep(.1)
    else:
        raise RuntimeError('Services are still shutting down; registry retained. Run down again later.')


def stop():
    if not REGISTRY.exists(): print('No recorded HiSpeed processes');return
    registry=json.loads(REGISTRY.read_text())
    processes = list(reversed(registry.get('processes', [])))
    # Stop producers first. Keep AIEND, Redis and PostgreSQL available until
    # every worker has finished or the operator retries a timed-out drain.
    producers = {'backend', 'admin', 'frontend-web', 'admin-web', 'beat'}
    consumers = {'worker', 'maintenance', 'webhook'}
    _drain_services(registry, [p for p in processes if p['name'] in producers])
    _drain_services(registry, [p for p in processes if p['name'] in consumers], workers=True)
    _drain_services(registry, [p for p in processes if p['name'] not in producers | consumers])
    if registry.get('postgres'):
        subprocess.run([pgtool('pg_ctl'),'-D',str(STATE/'postgres'),'-m','fast','-w','stop'],stdout=subprocess.DEVNULL,check=False)
    REGISTRY.unlink(missing_ok=True)
    print('Stopped package services; database and media retained')


def start():
    if REGISTRY.exists(): raise RuntimeError('Already has a process registry; use status or down before up')
    env=environment();n=node();pg=pgtool('initdb');redis=shutil.which('redis-server')
    if not redis: raise RuntimeError('redis-server required')
    for port in [int(env['DATABASE_PORT']),int(env['REDIS_PORT']),18540,18541,18542,18573,18577]:
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:s.bind(('127.0.0.1',port))
            except OSError:raise RuntimeError(f'Port {port} is occupied; no existing service was stopped')
    for directory in ['frontend','admin']:
        if not (ROOT/directory/'node_modules/vite/bin/vite.js').exists():raise RuntimeError('Frontend dependencies missing; run install')
    (STATE/'logs').mkdir(parents=True,exist_ok=True)
    processes: list[dict[str, object]] = []
    registry={'root':str(ROOT),'postgres':False,'processes':processes};save(registry)
    children = []
    def launch(name,command,service_env=env,cwd=ROOT):
        with (STATE/'logs'/f'{name}.log').open('ab') as out:
            p=subprocess.Popen(command,cwd=cwd,env=service_env,stdin=subprocess.DEVNULL,stdout=out,stderr=out,start_new_session=True)
        children.append(p)
        marker = 'redis-server 127.0.0.1:' + env['REDIS_PORT'] if name == 'redis' else ' '.join(command[1:])
        started = subprocess.check_output(['ps', '-p', str(p.pid), '-o', 'lstart='], text=True).strip()
        processes.append({'name':name,'pid':p.pid,'marker':marker,'started':started});save(registry)
        return p
    try:
        if not (STATE/'postgres/PG_VERSION').exists():
            pw=STATE/'pg-password';private_write(pw,env['DATABASE_PASSWORD']+'\n')
            try:subprocess.run([pg,'-D',str(STATE/'postgres'),'-U',env['DATABASE_USER'],'--auth-host=scram-sha-256','--auth-local=trust','--pwfile',str(pw),'--no-locale','--encoding=UTF8'],stdout=subprocess.DEVNULL,check=True)
            finally:pw.unlink(missing_ok=True)
        subprocess.run([pgtool('pg_ctl'),'-D',str(STATE/'postgres'),'-l',str(STATE/'logs/postgres.log'),'-o',f"-h 127.0.0.1 -p {env['DATABASE_PORT']} -k ''",'-w','start'],check=True,stdout=subprocess.DEVNULL)
        registry['postgres']=True;save(registry)
        # Dedicated cluster only. Never connect to env/source database targets.
        import psycopg
        with psycopg.connect(host='127.0.0.1',port=env['DATABASE_PORT'],user=env['DATABASE_USER'],password=env['DATABASE_PASSWORD'],dbname='postgres',autocommit=True) as db:
            if not db.execute('SELECT 1 FROM pg_database WHERE datname=%s',(env['DATABASE_NAME'],)).fetchone():
                from psycopg import sql
                db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(env['DATABASE_NAME'])))
        launch('redis',[redis,'--bind','127.0.0.1','--port',env['REDIS_PORT'],'--dir',str(STATE),'--appendonly','yes','--save','60','1'])
        subprocess.run(command_service('bootstrap'),cwd=ROOT,env=env,check=True)
        for name,port in [('aiend',18540),('backend',18541),('admin',18542)]:
            p=launch(name,command_service(name),environment('aiend' if name=='aiend' else 'backend'))
            wait_http(f'http://127.0.0.1:{port}/health' if name!='admin' else f'http://127.0.0.1:{port}/',p)
            print(name+' ready',flush=True)
        for name in ['worker','maintenance','webhook','beat']:launch(name,command_service(name))
        for directory,port in [('frontend',18573),('admin',18577)]:
            frontenv=dict(PATH=str(Path(n).parent)+os.pathsep+os.environ['PATH'],HOME=os.environ['HOME'],VITE_API_BASE_URL='http://127.0.0.1:18541',VITE_ADMIN_API_BASE_URL='http://127.0.0.1:18542',VITE_MAIN_APP_URL='http://127.0.0.1:18573',VITE_COMMON_APP_URL='http://127.0.0.1:18573',VITE_ADMIN_APP_URL='http://127.0.0.1:18577')
            p=launch(directory+'-web',[n,str(ROOT/directory/'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port',str(port)],frontenv,ROOT/directory)
            wait_http(f'http://127.0.0.1:{port}/',p)
        time.sleep(2)
        if any(process.poll() is not None for process in children):
            raise RuntimeError('A service exited during startup; inspect .runtime/logs')
        check = '''from applications.hidata_backend.hidata_common_backend.src.config.celery_app import celery_app
replies = celery_app.control.ping(timeout=5)
names = {name.split('@')[0] for reply in replies for name in reply}
assert {'worker', 'maintenance', 'webhook'} <= names, 'Not all queue workers responded'
'''
        subprocess.run([python(), '-c', check], cwd=ROOT, env=env, check=True, timeout=20)
        print('HiSpeed: http://127.0.0.1:18573/hispeed/   Admin: http://127.0.0.1:18577/')
        print('Credentials: .env (HISPEED_ADMIN_ACCOUNT / HISPEED_ADMIN_PASSWORD)')
    except BaseException:
        stop();raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['configure','install','up','down','status','serve'])
    parser.add_argument('service',nargs='?',choices=['backend','aiend','admin','worker','maintenance','webhook','beat','bootstrap'])
    parser.add_argument('--docker',action='store_true')
    parser.add_argument('--concurrency', type=int, help='Prefork slots for serve worker --docker (1–64)')
    args=parser.parse_args()
    if args.concurrency is not None and (args.command, args.service, args.docker) != ('serve', 'worker', True):
        parser.error('--concurrency requires serve worker --docker')
    if args.command=='configure':configure()
    elif args.command=='install':install()
    else:
        # Re-exec inside the package venv, keeping the CLI independent of shell activation.
        target=python()
        if Path(sys.prefix).resolve() != (ROOT/'.venv').resolve():os.execv(target,[target,str(Path(__file__).resolve()),*sys.argv[1:]])
        if args.command=='up':start()
        elif args.command=='down':stop()
        elif args.command=='status':
            for name,port,path in [('backend',18541,'/health'),('aiend',18540,'/health'),('admin',18542,'/'),('frontend',18573,'/'),('admin-web',18577,'/')]:print(name,'ready' if healthy(f'http://127.0.0.1:{port}{path}') else 'not ready')
        elif args.command=='serve':
            if not args.service:parser.error('serve requires a service')
            serve(args.service, args.docker, concurrency=args.concurrency)

if __name__=='__main__':main()
