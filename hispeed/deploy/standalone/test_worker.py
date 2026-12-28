"""Check the actual service entry point and both Compose layers without a daemon."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import hispeed


class WorkerLaunch(unittest.TestCase):
    def setUp(self):
        python = patch.object(hispeed, 'python', return_value='/app/.venv/bin/python')
        python.start()
        self.addCleanup(python.stop)

    def test_proxy_backlog_only_applies_to_container_business_api(self):
        command = hispeed.command_service('backend', docker=True)
        self.assertEqual(command[-4:], ['--port', '8001', '--backlog', '12288'])
        self.assertNotIn('--workers', command)
        for role in ('backend', 'admin', 'aiend'):
            self.assertNotIn('--backlog', hispeed.command_service(role))
        for role in ('admin', 'aiend', 'worker', 'maintenance', 'webhook', 'beat'):
            self.assertNotIn('--backlog', hispeed.command_service(role, docker=True))

    def test_only_generation_accepts_slots(self):
        for service in ('backend', 'admin', 'aiend', 'maintenance', 'webhook', 'beat', 'bootstrap'):
            with self.assertRaises(ValueError):
                hispeed.command_service(service, docker=True, concurrency=20)
        for invalid in (0, -1, True, 1.5, '20', 65):
            with self.assertRaises(ValueError):
                hispeed.command_service('worker', docker=True, concurrency=invalid)
        with self.assertRaises(ValueError):
            hispeed.command_service('worker', concurrency=20)

    def test_business_api_splits_thread_budget_once(self):
        with (TemporaryDirectory() as tmp, patch.object(hispeed, 'STATE', Path(tmp)),
              patch.object(hispeed, 'environment', side_effect=lambda *_: {'APP_ENV': 'production'}),
              patch('os.cpu_count', return_value=8), patch('os.chdir'), patch('os.execve') as launch):
            hispeed.serve('backend', docker=True)
            _, argv, env = launch.call_args.args
            self.assertEqual(argv[-5:], ['--backlog', '12288', '--workers', '4', '--no-access-log'])
            self.assertEqual(env['HISPEED_API_THREADS'], '6')
            for service, docker in [('backend', False), ('admin', True), ('aiend', True), ('worker', True)]:
                hispeed.serve(service, docker=docker)
                self.assertNotIn('--workers', launch.call_args.args[1])
                self.assertNotIn('HISPEED_API_THREADS', launch.call_args.args[2])

    def test_api_worker_budget_and_rollback(self):
        with patch('os.cpu_count', return_value=2):
            for settings, expected, per_process in [
                ({}, 2, 12), ({'HISPEED_API_THREADS': '1'}, 1, 1),
                ({'WEB_CONCURRENCY': '3', 'HISPEED_API_THREADS': '20'}, 3, 6),
                ({'HISPEED_API_WORKERS': '1', 'WEB_CONCURRENCY': '4'}, 1, 24),
            ]:
                self.assertEqual(hispeed.api_workers(settings), expected)
                self.assertEqual(settings['HISPEED_API_THREADS'], str(per_process))
        for workers, total in [('0', '24'), ('5', '24'), ('x', '24'), ('4', '3'), ('1', '41'), ('1', '0')]:
            with self.assertRaises(ValueError):
                hispeed.api_workers({'HISPEED_API_WORKERS': workers, 'HISPEED_API_THREADS': total})

    def test_legacy_launchers(self):
        for service, queue in [('worker', 'generation'), ('maintenance', 'maintenance'), ('webhook', 'open_webhooks')]:
            command = hispeed.command_service(service, docker=True)
            self.assertIn('--concurrency=2', command)
            self.assertEqual(command[-2:], ['-Q', queue])
        with patch.object(sys, 'platform', 'darwin'):
            self.assertIn('--pool=solo', hispeed.command_service('worker'))

    def test_serve_production_worker(self):
        with (TemporaryDirectory() as tmp, patch.object(hispeed, 'STATE', Path(tmp)),
              patch.object(hispeed, 'environment', side_effect=lambda *_: {'APP_ENV': 'production'}),
              patch('os.chdir'), patch('os.execve') as launch):
            hispeed.serve('worker', docker=True, concurrency=20)
            _, argv, env = launch.call_args.args
            self.assertIn('--pool=prefork', argv)
            self.assertIn('--concurrency=20', argv)
            self.assertIn('--prefetch-multiplier=1', argv)
            self.assertIn('--max-memory-per-child=393216', argv)
            self.assertEqual(argv[-2:], ['-Q', 'generation'])
            self.assertEqual(env['TMPDIR'], str(Path(tmp) / 'worker-tmp'))
            self.assertEqual(Path(env['TMPDIR']).stat().st_mode & 0o777, 0o700)
            self.assertEqual(env['OMP_NUM_THREADS'], '1')
            hispeed.serve('maintenance', docker=True)
            self.assertEqual(launch.call_args.args[-1], {'APP_ENV': 'production'})

    @unittest.skipUnless(shutil.which('docker'), 'Compose CLI required')
    def test_production_override_is_scoped(self):
        env = dict(PATH=os.environ['PATH'], DATABASE_NAME='qa', DATABASE_USER='qa',
                   DATABASE_PASSWORD='dummy', HISPEED_PG_IMAGE='db:test', HISPEED_REDIS_IMAGE='redis:test',
                   HISPEED_IMAGE='app:test', HISPEED_CONTAINER_UID='10001')
        with TemporaryDirectory() as tmp:
            for name in ('compose.yaml', 'deploy/standalone/production.yaml'):
                shutil.copy(hispeed.ROOT / name, tmp)
            def render(**overrides):
                output = subprocess.check_output([
                    'docker', 'compose', '--env-file', os.devnull, '-f', 'compose.yaml',
                    '-f', 'production.yaml', 'config', '--format', 'json',
                ], cwd=tmp, env={**env, **overrides})
                return json.loads(output)['services']
            default = render()
            self.assertEqual(default['backend']['sysctls'], {'net.core.somaxconn': '12288'})
            self.assertFalse(any('sysctls' in config for name, config in default.items() if name != 'backend'))
            custom = render(HISPEED_WORKER_IMAGE='worker:next', HISPEED_GENERATION_CONCURRENCY='6')
            worker, other = default.pop('worker'), custom.pop('worker')
            self.assertEqual(default, custom)
            self.assertEqual(worker['command'], ['worker', '--docker', '--concurrency', '20'])
            self.assertEqual(worker['image'], 'app:test')
            self.assertEqual(other['image'], 'worker:next')
            self.assertEqual(other['command'][-1], '6')
            self.assertTrue(worker['read_only'])
            self.assertEqual(worker['stop_grace_period'], '33m0s')
            self.assertIn('/app/.runtime', [v['target'] for v in worker['volumes']])
            self.assertEqual(default['maintenance']['command'], ['maintenance', '--docker'])
            self.assertEqual(default['webhook']['command'], ['webhook', '--docker'])
