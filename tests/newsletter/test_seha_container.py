"""Host-only static/protocol checks: no Docker run/up/exec, no production writes."""
import concurrent.futures
import contextlib
import hashlib
import hmac
import importlib.util
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / 'deployment/seha-bot'


def load(name):
    spec = importlib.util.spec_from_file_location(name, DIR / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


approval = load('approval_fixture')
launcher = load('start')
runner = load('runner')


def security(service):
    assert service['user'] == '10000:10000'
    assert service['read_only'] is True and service['init'] is True
    assert service['cap_drop'] == ['ALL']
    assert service['security_opt'] == ['no-new-privileges:true']
    assert service['restart'] == 'no'
    assert service['profiles'] == ['seha-bot-cutover']
    assert service['environment']['SEHA_BOT_START_APPROVED'] == 'false'
    assert service['pids_limit'] <= 256 and float(service['cpus']) <= 2
    assert int(service['mem_limit']) <= 2 * 1024 ** 3
    assert set(service['networks']) == {'seha_bot_isolated'}
    for key in ('ports', 'devices', 'cap_add', 'group_add', 'env_file', 'secrets',
                'configs', 'depends_on', 'volumes_from', 'external_links'):
        assert not service.get(key), key
    for key in ('privileged', 'pid', 'ipc', 'network_mode', 'uts'):
        assert not service.get(key), key
    assert {v['target'] for v in service['volumes']} == {'/opt/data', '/workspace'}
    assert {v['source'] for v in service['volumes']} == {'seha_bot_state', 'seha_bot_workspace'}
    assert all(v['type'] == 'volume' for v in service['volumes'])
    assert set(service['tmpfs']) == {
        '/tmp:rw,nosuid,nodev,size=256m,mode=1777',
        '/run:rw,nosuid,nodev,noexec,size=16m,uid=10000,gid=10000,mode=0700'}
    assert not set(service['environment']) & {'APP_TOKEN', 'DATABASE_URL', 'GHOST_ADMIN_API_KEY', 'SSH_AUTH_SOCK'}


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'ledger.sqlite')
        self.ledger = approval.Ledger(self.path)
        self.key = b'fixture-only-never-a-production-key' * 2
        self.e = dict(actor='fixture-operator', channel='fixture-verified-ingress',
                      request_id='a' * 32, revision='b' * 40, artifact='sha256:' + 'c' * 64,
                      target='fixture', operation='deploy', issued_at=1000, expires_at=1100, explicit=True)

    def consume(self, e=None, **kw):
        e = self.e if e is None else e
        signature = hmac.new(self.key, approval.canonical(e), hashlib.sha256).hexdigest()
        args = dict(envelope=e, signature=signature, key=self.key, operator='fixture-operator',
                    now=1001, revision=self.e['revision'], artifact=self.e['artifact'], operation='deploy')
        args.update(kw)
        return self.ledger.consume(**args)

    def test_fixture_success_persistence_and_replay(self):
        self.assertEqual(self.consume()['executed'], False)
        self.ledger = approval.Ledger(self.path)
        with self.assertRaises(approval.Denied):
            self.consume()

    def test_authentication_and_bindings_denied(self):
        cases = [dict(signature=''), dict(signature='0' * 64), dict(signature='أ' * 64), dict(operator='ordinary-member'),
                 dict(operator=''), dict(key=b''), dict(now=1100), dict(now=999),
                 dict(revision='d' * 40), dict(artifact='sha256:' + 'd' * 64), dict(operation='test')]
        for case in cases:
            with self.subTest(case=list(case)), self.assertRaises(approval.Denied):
                self.consume(**case)
        # Denials never consume the ticket.
        self.assertTrue(self.consume()['ok'])

    def test_missing_approval_wrong_actor_channel_scope_and_shell(self):
        changes = [('actor', 'group-member'), ('actor', None), ('explicit', False),
                   ('channel', 'telegram-message-text'), ('target', 'production'),
                   ('operation', 'sh -c id'), ('revision', 'main'), ('revision', '../x'),
                   ('issued_at', True), ('expires_at', 5000), ('request_id', '../../x')]
        for name, value in changes:
            e = dict(self.e, **{name: value})
            with self.subTest(name=name, value=value), self.assertRaises(approval.Denied):
                self.consume(e)
        for e in ({}, dict(self.e, shell='id')):
            with self.assertRaises(approval.Denied):
                self.consume(e)

    def test_tampered_signed_envelope_denied(self):
        sig = hmac.new(self.key, approval.canonical(self.e), hashlib.sha256).hexdigest()
        with self.assertRaises(approval.Denied):
            self.consume(dict(self.e, actor='forged'), signature=sig)

    def test_concurrent_consumption_only_once(self):
        def attempt(_):
            try:
                return self.consume()['ok']
            except approval.Denied:
                return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt, range(8))), 1)

    def test_production_entrypoint_denies_even_valid_fixture_and_shell_env(self):
        self.consume()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(runner.main(), 78)
        self.assertEqual(json.loads(output.getvalue())['error'], 'execution_disabled')
        result = subprocess.run(['python3', str(DIR / 'runner.py'), 'deploy', ';id'],
                                env={**os.environ, 'SSH_ORIGINAL_COMMAND': 'sh -c id'},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 78)
        self.assertNotIn('uid=', result.stdout)

    def test_launch_defaults_closed_before_reading_profile(self):
        for env in ({}, {'SEHA_BOT_START_APPROVED': 'false'},
                    {'SEHA_BOT_START_APPROVED': 'true', 'HERMES_HOME': '/wrong'}):
            with self.assertRaises(ValueError):
                launcher.validate(env, 10000, 10000)
        with self.assertRaises(ValueError):
            launcher.validate({'SEHA_BOT_START_APPROVED': 'true'}, 0, 0)


class ComposeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('docker'):
            raise unittest.SkipTest('Host static Compose checks require Docker CLI; no container execution is used')
        # Caller supplies approved production files, or repository paths. The
        # JSON stays only in memory; never print resolved environment/secrets.
        files = json.loads(os.environ.get('SEHA_TEST_COMPOSE_FILES', json.dumps([str(ROOT / 'docker-compose.yml')])))
        command = ['docker', 'compose', '--env-file', os.environ.get('SEHA_TEST_ENV_FILE', '/dev/null')]
        for path in files:
            command += ['-f', path]
        command += ['--profile', 'seha-bot-cutover', 'config', '--format', 'json', '--no-env-resolution']
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise AssertionError('Compose validation failed (output withheld to protect credentials)')
        cls.config = json.loads(result.stdout)
        cls.service = cls.config['services']['seha-bot']

    def test_hardening(self):
        security(self.service)
        self.assertTrue(self.config['networks']['seha_bot_isolated']['internal'])
        for name in ('seha_bot_state', 'seha_bot_workspace'):
            v = self.config['volumes'][name]
            self.assertFalse(v.get('external'))
            self.assertFalse(v.get('driver_opts'))

    def test_host_mounts_and_privilege_mutations_detected(self):
        cases = [('privileged', True), ('ports', ['8080:80']), ('network_mode', 'host'),
                 ('pid', 'host'), ('group_add', ['999']), ('cap_add', ['SYS_ADMIN']),
                 ('volumes', [{'type': 'bind', 'source': '/var/run/docker.sock', 'target': '/var/run/docker.sock'}]),
                 ('volumes', [{'type': 'bind', 'source': str(ROOT), 'target': '/workspace'}]),
                 ('env_file', ['/srv/docker/epinews/.env']), ('read_only', False), ('user', '0:0')]
        for key, value in cases:
            with self.subTest(key=key), self.assertRaises(AssertionError):
                security(dict(self.service, **{key: value}))

    def test_digest_and_native_launch(self):
        dockerfile = (DIR / 'Dockerfile').read_text()
        self.assertIn('@sha256:36099926da316742423544e055d4734777105ffe6341873af5459b957d0c2919', dockerfile)
        self.assertNotIn('latest', dockerfile.split('FROM ')[1].splitlines()[0])
        self.assertIn('USER 10000:10000', dockerfile)
        self.assertNotIn('COPY . ', dockerfile)
        self.assertIn("'--profile', 'seha-bot', 'gateway', 'run'", (DIR / 'start.py').read_text())
        self.assertEqual(Path(self.service['build']['context']).resolve(), ROOT)


if __name__ == '__main__':
    unittest.main()
