#!/usr/bin/env python3
"""Renew configured production lineages and load changed certificates safely.

Only public certificate metadata reaches stdout. Certbot diagnostics stay in a
0600 host log; credentials and private keys are never read by this program.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import re
import socket
import ssl
import subprocess

NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,150}\Z')


def validate_config(config):
    mode = config.get('mode', 'docker')
    if mode not in {'host', 'docker'}:
        raise ValueError('Invalid deployment mode')
    if mode == 'docker':
        for field in ['gateway_container', 'certbot_container']:
            if not NAME.fullmatch(config[field]):
                raise ValueError('Invalid container name')
    if not config['certificates']:
        raise ValueError('No certificate lineages configured')
    hosts = set()
    for name, domains in config['certificates'].items():
        if not NAME.fullmatch(name) or not domains:
            raise ValueError('Invalid certificate lineage')
        for domain in domains:
            if not NAME.fullmatch(domain) or domain in hosts:
                raise ValueError('Invalid or duplicate public host')
            hosts.add(domain)
    return config


def tls_info(host, port=443, *, context=None):
    context = context or ssl.create_default_context()
    with socket.create_connection((host, port), timeout=15) as sock:
        with context.wrap_socket(sock, server_hostname=host) as connection:
            cert = connection.getpeercert()
            expires = ssl.cert_time_to_seconds(cert['notAfter'])
            return {'host': host, 'not_after': cert['notAfter'],
                    'remaining_days': (expires-datetime.now(timezone.utc).timestamp())/86400,
                    'sha256': hashlib.sha256(connection.getpeercert(binary_form=True)).hexdigest()}


def maintain(config, execute, inspect_tls=tls_info):
    validate_config(config)
    native = config.get('mode') == 'host'
    certbot = [] if native else ['docker', 'exec', config['certbot_container']]
    gateway = [] if native else ['docker', 'exec', config['gateway_container']]
    webroot = '/var/www/app-acme' if native else '/var/www/certbot'
    errors, disk, public = [], {}, []
    for name in config['certificates']:
        try:
            execute([*certbot, 'certbot', 'renew',
                     '--cert-name', name, '--non-interactive', '--no-random-sleep-on-renew',
                     '--webroot', '-w', webroot])
        except subprocess.SubprocessError:
            errors.append('renewal_failed:'+name)
        try:
            output = execute([*gateway, 'openssl', 'x509',
                              '-in', '/etc/letsencrypt/live/'+name+'/fullchain.pem',
                              '-noout', '-fingerprint', '-sha256'])
            digest = output.strip().split('=')[-1].replace(':', '').lower()
            if not re.fullmatch(r'[0-9a-f]{64}', digest):
                raise ValueError('Invalid public certificate digest')
            disk[name] = digest
        except (subprocess.SubprocessError, ValueError):
            errors.append('certificate_unreadable:'+name)
    reload_needed = False
    for name, hosts in config['certificates'].items():
        for host in hosts:
            try:
                reload_needed |= inspect_tls(host)['sha256'] != disk.get(name)
            except (OSError, ValueError):
                reload_needed = True
    reloaded = False
    if reload_needed and len(disk) == len(config['certificates']):
        try:
            execute([*gateway, 'nginx', '-t'])
            execute([*gateway, 'nginx', '-s', 'reload'])
            reloaded = True
        except subprocess.SubprocessError:
            errors.append('gateway_validation_or_reload_failed')
    for name, hosts in config['certificates'].items():
        for host in hosts:
            try:
                result = inspect_tls(host)
                if result['remaining_days'] < config.get('minimum_remaining_days', 7):
                    errors.append('certificate_expiring:'+host)
                if result['sha256'] != disk.get(name):
                    errors.append('served_certificate_differs:'+host)
                public.append(result)
            except (OSError, ValueError):
                errors.append('tls_verification_failed:'+host)
    return {'passed': not errors, 'reloaded': reloaded, 'certificates': public, 'errors': errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    args = parser.parse_args()
    config = validate_config(json.loads(args.config.read_text()))
    lock_path = Path(config.get('deployment_lock', '/opt/app/deploy.lock'))
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({'skipped': 'deployment_in_progress'}))
            return 0
        log_path = Path(config.get('private_log', '/opt/app/ops/tls/renewal.private.log'))
        log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with log_path.open('a') as log:
            log_path.chmod(0o600)
            def execute(command):
                result = subprocess.run(command, capture_output=True, text=True, timeout=300)
                log.write(datetime.now(timezone.utc).isoformat()+' '+repr(command)+'\n')
                log.write(result.stdout+result.stderr);log.flush()
                result.check_returncode()
                return result.stdout
            result = maintain(config, execute)
        print(json.dumps(result))
        return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
