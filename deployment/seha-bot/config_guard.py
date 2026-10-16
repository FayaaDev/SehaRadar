"""No-start production Compose/container comparison; persist hashes, never secrets."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def command(args):
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('read-only inventory command failed; output withheld')
    return result.stdout


def snapshot():
    config = json.loads(command(['docker', 'compose', '-p', 'epinews', '--env-file',
                                '/srv/docker/epinews/.env', '-f', '/srv/docker/epinews/docker-compose.yml',
                                '-f', '/srv/docker/epinews/fayaalink.compose.yml', '--profile', '*',
                                'config', '--format', 'json']))
    digests = {}
    for section in ('services', 'volumes', 'networks'):
        digests[section] = {name: hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()
                            for name, value in config.get(section, {}).items()}
    ids = command(['docker', 'ps', '-aq']).split()
    containers = {}
    for cid in ids:
        # Inspect only identity/lifecycle fields, never Config.Env.
        item = json.loads(command(['docker', 'inspect', '--format',
                                  '{"id":{{json .Id}},"started":{{json .State.StartedAt}},"status":{{json .State.Status}},"name":{{json .Name}}}', cid]))
        containers[item['name']] = item
    poller = command(['systemctl', '--user', 'show', 'hermes-gateway-seha-bot.service',
                      '-p', 'MainPID', '-p', 'ActiveState', '-p', 'ExecMainStartTimestamp'])
    return {'config_hashes': digests, 'containers': containers, 'poller': poller}


def verify(before, after):
    allowed = {'services': {'seha-bot'}, 'volumes': {'seha_bot_state', 'seha_bot_workspace'},
               'networks': {'seha_bot_isolated'}}
    for section, old in before['config_hashes'].items():
        new = after['config_hashes'][section]
        if any(new.get(name) != digest for name, digest in old.items()):
            raise ValueError('existing Compose configuration changed: ' + section)
        if set(new) - set(old) != allowed[section]:
            raise ValueError('unexpected Compose additions: ' + section)
    if before['containers'] != after['containers'] or before['poller'] != after['poller']:
        raise ValueError('container or host poller lifecycle changed')
    if any('seha-bot' in name for name in after['containers']):
        raise ValueError('bot container must not be created')
    print('PASS: only opt-in bot definitions added; all container lifecycles and host poller unchanged.')


if __name__ == '__main__':
    mode, filename = sys.argv[1:]
    path = Path(filename)
    if mode == 'snapshot':
        with path.open('x') as stream:
            json.dump(snapshot(), stream, indent=2)
        path.chmod(0o600)
        print('Saved credential-free configuration/lifecycle baseline.')
    elif mode == 'verify':
        verify(json.loads(path.read_text()), snapshot())
    else:
        raise SystemExit('snapshot or verify only')
