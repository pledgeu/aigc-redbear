"""Idempotent launcher for this worktree's local suite (stdlib only)."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / '.dev' / 'suite-runtime'
CONFIG = RUNTIME / 'local-environment.json'
REGISTRY = RUNTIME / 'local-processes.json'
BACKEND = 'applications.hidata_backend.hidata_common_backend'
SERVICES = [
    ('aiend', 8300, '/health', '.', 'applications.hidata_aiend.src.main:app'),
    ('backend', 8301, '/health', '.', f'{BACKEND}.src.main:app'),
    ('manage-backend', 8302, '/', '.', 'applications.hidata_backend.hidata_manage_backend.src.main:app'),
    ('canvas-backend', 8303, '/health', '.', 'applications.hidata_backend.hidata_canvas_backend.src.main:app'),
    ('canvas-frontend', 5277, '/', 'applications/hidata_frontend/hidata_canvas_frontend', ''),
    ('frontend', 5273, '/', 'applications/hidata_frontend/hidata_common_frontend', ''),
    ('manage-frontend', 5274, '/admin/', 'applications/hidata_frontend/hidata_manage_frontend', ''),
]
HTTP = build_opener(ProxyHandler({}))


def run_output(args):
    return subprocess.run(args, capture_output=True, text=True, check=False).stdout.strip()


def process_cwd(pid):
    raw = run_output(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'])
    return next((Path(line[1:]).resolve() for line in raw.splitlines() if line.startswith('n')), None)


def process_command(pid):
    return run_output(['ps', '-p', str(pid), '-o', 'command='])


def owns_service(service, pid):
    _, _, _, directory, module = service
    if process_cwd(pid) != (ROOT / directory).resolve():
        return False
    arguments = shlex.split(process_command(pid))
    if module:
        try:
            entry = arguments.index('-m') + 1
            return (arguments[entry] == module if not service[1]
                    else arguments[entry:entry + 2] == ['uvicorn', module])
        except (ValueError, IndexError):
            return False
    return 'node_modules/vite/bin/vite.js' in arguments


def service_pid(service):
    _, port, _, _, module = service
    if port:
        pids = set(run_output(['lsof', '-nP', '-t', f'-iTCP:{port}', '-sTCP:LISTEN']).splitlines())
        if len(pids) > 1:
            raise RuntimeError(f'端口 {port} 有多个监听进程，请先检查。')
        if pids:
            pid = int(pids.pop())
            if not owns_service(service, pid):
                raise RuntimeError(f'端口 {port} 被其他工作区或程序占用；未停止该进程。')
            return pid
    else:
        for line in run_output(['ps', '-axo', 'pid=,command=']).splitlines():
            pid_text, _, command = line.strip().partition(' ')
            if module in command and owns_service(service, int(pid_text)):
                return int(pid_text)
    return None


def process_environment(pid):
    # Capture only in memory; never print ps's environment, which contains secrets.
    raw = run_output(['ps', 'eww', '-p', str(pid), '-o', 'command='])
    return dict(re.findall(r'(?:^| )([A-Za-z_][A-Za-z_0-9]*)=(.*?)(?= [A-Za-z_][A-Za-z_0-9]*=|$)', raw))


def application_keys():
    keys = {'APP_ENV', 'NO_PROXY', 'no_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
            'http_proxy', 'https_proxy', 'all_proxy'}
    for directory in ['applications/hidata_aiend', 'applications/hidata_backend']:
        for path in (ROOT / directory).rglob('*'):
            if path.suffix in {'.py', '.yaml', '.yml'}:
                keys.update(re.findall(r'\b[A-Z][A-Z0-9_]{2,}\b', path.read_text(errors='replace')))
    return keys


def filtered_environment(environment, keys):
    # Include namespace aliases, but exclude unrelated shell/tool credentials.
    def known(key):
        return key in keys or re.sub(r'^(DEV|TEST|STAGING|PROD)_', '', key) in keys
    return {key: value for key, value in environment.items() if known(key)}


def write_private_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_configuration():
    config = json.loads(CONFIG.read_text()) if CONFIG.exists() else {'root': str(ROOT), 'environments': {}}
    if config.get('root') != str(ROOT):
        raise RuntimeError('本地配置属于其他工作区，拒绝复用。')
    keys = application_keys()
    for service in SERVICES[:2]:
        pid = service_pid(service)
        if pid:
            env = process_environment(pid)
            if env.get('APP_ENV') != 'development':
                raise RuntimeError(f'{service[0]} 不是已验证的开发环境。')
            config['environments'][service[0]] = filtered_environment(env, keys)
    for name in ['aiend', 'backend']:
        if not config['environments'].get(name):
            raise RuntimeError(f'缺少 {name} 本地配置。首次运行需保留当前工作区的 AIEND 和 Backend 服务。')
        if config['environments'][name].get('APP_ENV') != 'development':
            raise RuntimeError('本启动器只使用 development 配置。')
    backend = config['environments']['backend']
    if backend.get('HIDATA_AIEND_SERVICE_URL', '').rstrip('/') != 'http://127.0.0.1:8300':
        raise RuntimeError('Backend 的 AIEND 地址与本启动器端口不一致。')
    write_private_json(CONFIG, config)
    return config


def python_executable():
    candidates = [os.environ.get('HIDATA_DEV_PYTHON', ''), ROOT / '.dev/venv/bin/python']
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    raise RuntimeError('未找到 Python 虚拟环境，请设置 HIDATA_DEV_PYTHON。')


def node_executable():
    candidate = os.environ.get('HIDATA_DEV_NODE') or str(Path.home() / '.nvm/versions/node/v24.14.0/bin/node')
    if not Path(candidate).is_file():
        candidate = shutil.which('node') or ''
    if not candidate or not run_output([candidate, '-p', 'process.versions.node']).startswith('24.'):
        raise RuntimeError('需要 Node 24，请设置 HIDATA_DEV_NODE。')
    return candidate


def service_environment(service, configuration, node):
    env = dict(os.environ)
    kind = 'aiend' if service[0] == 'aiend' else 'backend'
    env.update(configuration['environments'][kind])
    env.update(PYTHONPATH=str(ROOT), PYTHONUNBUFFERED='1', NO_PROXY='127.0.0.1,localhost', no_proxy='127.0.0.1,localhost')
    env.update(AUTH_PUBLIC_BASE_URL='http://127.0.0.1:8301', DEV_AUTH_PUBLIC_BASE_URL='http://127.0.0.1:8301',
               HIDATA_AIEND_SERVICE_URL='http://127.0.0.1:8300', DEV_HIDATA_AIEND_SERVICE_URL='http://127.0.0.1:8300')
    if not service[4]:
        # Frontends only need their runtime routing, not backend/provider secrets.
        env = dict(os.environ)
        env.update(
            VITE_API_BASE_URL='http://127.0.0.1:' + ('8303' if service[0] == 'canvas-frontend' else '8301'),
            VITE_CANVAS_API_BASE_URL='http://127.0.0.1:8303',
            VITE_CANVAS_APP_URL='http://127.0.0.1:5277', VITE_COMMON_API_BASE_URL='http://127.0.0.1:8301',
            VITE_ADMIN_API_BASE_URL='http://127.0.0.1:8302',
            VITE_MAIN_APP_URL='http://127.0.0.1:5273', VITE_COMMON_APP_URL='http://127.0.0.1:5273',
            VITE_MAIN_APP_ORIGIN='http://127.0.0.1:5273', VITE_ADMIN_APP_URL='http://127.0.0.1:5274',
            VITE_BACKEND_CONTRACT='common', VITE_PRESERVE_API_HOST='true',
            VITE_CLIENT_LOG_ENDPOINT='/api/admin/logs/client',
        )
    if kind != 'aiend' or not service[4]:
        env.pop('HISPEED_API_KEY', None)
    env['PATH'] = str(Path(node).parent) + os.pathsep + env.get('PATH', os.defpath)
    return env


# A healthy older common backend can still be missing these workspace APIs.
REQUIRED_COMMON_OPERATIONS = (
    "PATCH /api/assets/media/name",
    "GET /api/billing/points/batches",
    "POST /api/channel/{code}/allocate-batch",
    "GET /api/channel/{code}/members/{member_id}",
    "POST /api/channel/{code}/members/{member_id}/allocate",
    "POST /api/channel/{code}/members/{member_id}/approve",
    "GET /api/channel/{code}/members/{member_id}/consumption",
    "GET /api/channel/{code}/overview",
    "PATCH /api/channel/{code}/settings",
    "GET /api/contact/wechat-group",
    "GET /api/group/me",
    "POST /api/group/{code}/allocate",
    "GET /api/group/{code}/members",
    "GET /api/group/{code}/overview",
    "POST /api/referral/bind",
    "GET /api/referral/me",
    "GET /api/referral/personal/coupons",
    "GET /api/referral/personal/summary",
    "GET /api/showcase/materials",
    "POST /api/showcase/shares",
    "POST /api/support/tickets",
    "GET /api/support/tickets",
    "GET /api/upload/media-content",
    "GET /api/upload/model-content/{file_id}",
)


def verify_common_operations(port):
    with HTTP.open(f'http://127.0.0.1:{port}/openapi.json', timeout=5) as response:
        paths = json.load(response)['paths']
    missing = []
    for operation in REQUIRED_COMMON_OPERATIONS:
        method, path = operation.split()
        if method.lower() not in paths.get(path, {}):
            missing.append(operation)
    if missing:
        raise RuntimeError('公共后端缺少接口：' + ', '.join(missing))


def healthy(service):
    _, port, path, _, _ = service
    try:
        with HTTP.open(f'http://127.0.0.1:{port}{path}', timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def launch(command, directory, environment, log):
    with log.open('ab') as stream:
        return subprocess.Popen(command, cwd=directory, env=environment, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=stream, start_new_session=True)


def probe_redis(python, env, pid=None):
    code = 'from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import redis_util; redis_util.ping()'
    if pid:
        code += '''
import json, time
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
lane = settings.GENERATION_QUEUE_LANE
service = 'generation-worker' + ('-' + lane if lane in {'interactive', 'video'} else '')
pattern = redis_util._build_key('operations:heartbeat:' + service + ':*')
heartbeats = [json.loads(value) for key in redis_util.client.scan_iter(match=pattern, count=100) if (value := redis_util.client.get(key))]
assert any(row.get('pid') == ''' + str(pid) + ''' and 0 <= time.time() - row['timestamp'] < 60 for row in heartbeats)
'''
    return subprocess.run([python, '-c', code], cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=15).returncode == 0


def start_suite():
    configuration = load_configuration()
    python, node = python_executable(), node_executable()
    # Preflight all ports before starting anything or persisting process metadata.
    existing = {service[0]: service_pid(service) for service in SERVICES}
    for service in SERVICES:
        if existing[service[0]] and service[1] and not healthy(service):
            raise RuntimeError(f'{service[0]} 已在运行但健康检查失败，请查看日志。')
        if not service[4] and not (ROOT / service[3] / 'node_modules/vite/bin/vite.js').is_file():
            raise RuntimeError(f'{service[3]} 缺少 Vite 依赖。')
    dependency_service = next((service for service in SERVICES if service[0] == 'backend'), SERVICES[0])
    env = service_environment(dependency_service, configuration, node)
    created = []
    entries = []
    try:
        if not probe_redis(python, env):
            # Redis is a shared local dependency: never stop an existing listener.
            port = env.get('REDIS_PORT', '16739')
            redis = shutil.which('redis-server') or '/opt/homebrew/bin/redis-server'
            if env.get('REDIS_HOST') != '127.0.0.1' or run_output(['lsof', '-nP', '-t', f'-iTCP:{port}', '-sTCP:LISTEN']):
                raise RuntimeError('Redis 不可用，未改动现有监听进程。')
            if env.get('REDIS_PASSWORD') or env.get('REDIS_USERNAME'):
                raise RuntimeError('Redis 配置需要认证，请先启动与本地配置一致的 Redis。')
            redis_process = launch([redis, '--bind', '127.0.0.1', '--port', port, '--save', '', '--appendonly', 'no'],
                                   RUNTIME, env, RUNTIME / 'local-redis.log')
            created.append(redis_process)
            if not probe_redis(python, env):
                raise RuntimeError('本地 Redis 未通过连接检查。')
        print('[local] Redis 连接正常', flush=True)
        for service in SERVICES:
            name, port, path, directory, module = service
            pid = existing[name]
            current_env = service_environment(service, configuration, node)
            log = RUNTIME / f'local-{name}.log'
            if not pid:
                if module:
                    command = [python, '-m', 'uvicorn', module, '--host', '127.0.0.1', '--port', str(port)] if port else [python, '-m', module]
                else:
                    command = [node, 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', str(port), '--strictPort', '--mode', 'integration']
                if not port:
                    current_env['GENERATION_WORKER_NAME'] = f'local-suite-{os.getpid()}'
                process = launch(command, ROOT / directory, current_env, log)
                created.append(process)
                pid = process.pid
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(f'{name} 启动失败，日志：{log}')
                    ready = healthy(service) if port else probe_redis(python, current_env, pid)
                    if ready:
                        break
                    time.sleep(.4)
                else:
                    raise RuntimeError(f'{name} 启动超时，日志：{log}')
                state = '已启动'
            else:
                if not port:
                    worker_env = dict(current_env, **process_environment(pid))
                    for key in ['APP_ENV', 'GENERATION_OUTBOX_SCOPE', 'GENERATION_STREAM_KEY', 'GENERATION_CONSUMER_GROUP', 'HIDATA_AIEND_SERVICE_URL']:
                        if worker_env.get(key) != current_env.get(key):
                            raise RuntimeError(f'{name} 的 {key} 与当前 Backend 不一致。')
                    if not probe_redis(python, worker_env, pid):
                        raise RuntimeError(f'{name} 心跳检查失败，请查看日志。')
                state = '已复用'
            if name == 'backend':
                verify_common_operations(port)
            entries.append({'name': name, 'pid': pid, 'root': str(ROOT), 'port': port, 'url': f'http://127.0.0.1:{port}{path}' if port else '', 'log': str(log)})
            print(f'[local] {state:3s} {name:20s} PID={pid}' + (f'  http://127.0.0.1:{port}{path}' if port else '  队列心跳正常'), flush=True)
        write_private_json(REGISTRY, entries)
    except BaseException:
        for process in reversed(created):
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
        raise
    print(f'\n全部服务已就绪。日志：{RUNTIME}\n再次执行同一命令可补启缺失服务。', flush=True)


def status():
    failures = 0
    for service in SERVICES:
        pid = service_pid(service)
        ready = bool(pid) and (healthy(service) if service[1] else probe_redis(python_executable(), {**os.environ, **process_environment(pid), 'PYTHONPATH': str(ROOT)}, pid))
        failures += not ready
        print(f'{service[0]:20s} {"运行中" if ready else "未就绪"}' + (f' PID={pid}' if pid else ''))
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description='启动或检查当前工作区全部本地服务；默认后台启动且复用健康服务。')
    parser.add_argument('--status', action='store_true', help='只检查服务状态')
    args = parser.parse_args()
    if args.status:
        return status()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with (RUNTIME / 'local-launch.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('另一个启动命令正在执行，请稍后再试。')
        start_suite()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        print(f'[local] {error}', file=sys.stderr)
        sys.exit(1)
