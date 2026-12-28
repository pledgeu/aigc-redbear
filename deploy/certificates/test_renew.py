"""Local TLS handshakes and renewal orchestration regressions; no external services."""
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

spec = importlib.util.spec_from_file_location('tls_renew', Path(__file__).with_name('renew.py'))
renew = importlib.util.module_from_spec(spec);spec.loader.exec_module(renew)


class TLSVerification(unittest.TestCase):
    def handshake(self, expired):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);now = datetime.now(timezone.utc)
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
            cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                    .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(days=2))
                    .not_valid_after(now+timedelta(days=-1 if expired else 30))
                    .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), critical=False)
                    .sign(key, hashes.SHA256()))
            cert_path=root/'cert.pem';key_path=root/'key.pem'
            cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
            server_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_context.load_cert_chain(cert_path,key_path)
            client_context=ssl.create_default_context(cafile=str(cert_path))
            with socket.socket() as server:
                server.bind(('127.0.0.1',0));server.listen(1);server.settimeout(3)
                def accept():
                    try:
                        connection,_=server.accept()
                        with connection:
                            with server_context.wrap_socket(connection,server_side=True):pass
                    except ssl.SSLError:pass
                thread=threading.Thread(target=accept,daemon=True);thread.start()
                try:
                    result=renew.tls_info('localhost',server.getsockname()[1],context=client_context)
                    self.assertEqual(result['sha256'],hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest())
                    self.assertGreater(result['remaining_days'],29)
                finally:thread.join(timeout=4)

    def test_expired_certificate_is_rejected(self):
        with self.assertRaises(ssl.SSLCertVerificationError):self.handshake(True)

    def test_valid_certificate_passes_full_verification(self):
        self.handshake(False)


class RenewalOrchestration(unittest.TestCase):
    def setUp(self):
        self.config={'gateway_container':'gateway','certbot_container':'certbot',
            'certificates':{'primary':['example.test'],'admin':['admin.example.test']}}
        self.commands=[];self.loaded=False;self.fail_renewal=False;self.fail_syntax=False

    def execute(self, command):
        self.commands.append(command)
        if 'renew' in command and self.fail_renewal and command[command.index('--cert-name')+1]=='admin':
            raise subprocess.CalledProcessError(1, command)
        if 'x509' in command:return 'sha256 Fingerprint='+':'.join(['aa']*32)
        if command[-2:]==['nginx','-t'] and self.fail_syntax:
            raise subprocess.CalledProcessError(1,command)
        if command[-3:]==['nginx','-s','reload']:self.loaded=True
        return ''

    def inspect(self, host):
        return {'host':host,'sha256':('aa' if self.loaded else 'bb')*32,'remaining_days':89}

    def test_host_example_only_renews_this_site(self):
        config = json.loads(Path(__file__).with_name("production.example.json").read_text())
        result = renew.maintain(config, self.execute, self.inspect)
        self.assertTrue(result["passed"])
        self.assertEqual([c[0] for c in self.commands], ["certbot", "openssl", "nginx", "nginx"])
        self.assertEqual(self.commands[0][1:4], ["renew", "--cert-name", "example.com"])
        self.assertEqual(self.commands[0][-2:], ["-w", "/var/www/app-acme"])
        self.assertIn("/etc/letsencrypt/live/example.com/fullchain.pem", self.commands[1])

    def test_successful_renewal_loads_new_certificate(self):
        result=renew.maintain(self.config,self.execute,self.inspect)
        self.assertTrue(result['passed']);self.assertTrue(result['reloaded'])
        requests=[c[c.index('--cert-name')+1] for c in self.commands if 'renew' in c]
        self.assertEqual(requests,['primary','admin'])
        self.assertTrue(all('--allow-subset-of-names' not in c for c in self.commands))

    def test_one_lineage_failure_does_not_block_loading_another(self):
        self.fail_renewal=True
        result=renew.maintain(self.config,self.execute,self.inspect)
        self.assertFalse(result['passed']);self.assertTrue(result['reloaded'])
        self.assertIn('renewal_failed:admin',result['errors'])

    def test_invalid_nginx_configuration_is_never_reloaded(self):
        self.fail_syntax=True
        result=renew.maintain(self.config,self.execute,self.inspect)
        self.assertFalse(result['passed']);self.assertFalse(self.loaded)
        self.assertFalse(any(c[-3:]==['nginx','-s','reload'] for c in self.commands))

    def test_matching_served_certificate_avoids_unnecessary_reload(self):
        self.loaded=True
        result=renew.maintain(self.config,self.execute,self.inspect)
        self.assertTrue(result['passed']);self.assertFalse(result['reloaded'])

    def test_expired_served_certificate_is_a_failed_check(self):
        def expired(host):raise ssl.SSLCertVerificationError('certificate has expired')
        result=renew.maintain(self.config,self.execute,expired)
        self.assertFalse(result['passed'])
        self.assertIn('tls_verification_failed:example.test',result['errors'])


if __name__=='__main__':unittest.main()
