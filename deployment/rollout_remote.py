#!/usr/bin/env python3
"""Private, isolated test-server backup and deploy. Never starts the worker."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

ROOT = Path('/opt/seharadar-test')
COMPOSE = str(ROOT / 'compose.sh')
WRITERS = ('worker', 'backend', 'ui', 'ghost', 'changedetection')
os.umask(0o077)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def containers():
    ids = subprocess.check_output([COMPOSE, 'ps', '-aq']).decode().split()
    return json.loads(subprocess.check_output(['docker', 'inspect', *ids]))


def held():
    rows = containers()
    assert not any(r['State']['Running'] for r in rows if r['Config']['Labels']['com.docker.compose.service'] in WRITERS), 'Writers must be stopped'
    return rows


def backup(destination):
    rows = held()
    destination.mkdir(mode=0o700)
    manifest = {'containers': [], 'other_containers': []}
    for row in rows:
        service = row['Config']['Labels']['com.docker.compose.service']
        tag = 'seharadar-test-rollback-' + service + ':' + destination.name
        run('docker', 'tag', row['Image'], tag)
        manifest['containers'].append({'service': service, 'image_id': row['Image'], 'rollback_tag': tag,
                                      'mounts': row['Mounts']})
    all_ids = subprocess.check_output(['docker', 'ps', '-aq']).decode().split()
    for row in json.loads(subprocess.check_output(['docker', 'inspect', *all_ids])):
        if (row['Config'].get('Labels', {}).get('com.docker.compose.project') != 'seharadar-test'
                and row['Name'] != '/buildx_buildkit_seharadar-test-builder0'):
            manifest['other_containers'].append({'id': row['Id'], 'started': row['State']['StartedAt']})
    with (destination / 'postgres.dump').open('wb') as out:
        run(COMPOSE, 'exec', '-T', 'database', 'pg_dump', '-U', 'newsroom', '-d', 'newsroom', '-Fc', stdout=out)
    with (destination / 'postgres-roles.sql').open('wb') as out:
        run(COMPOSE, 'exec', '-T', 'database', 'pg_dumpall', '-U', 'newsroom', '--globals-only', stdout=out)
    with (destination / 'ghost.sql').open('wb') as out:
        run(COMPOSE, 'exec', '-T', 'ghost-db', 'sh', '-c', 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root --single-transaction --routines --triggers --events --no-tablespaces --set-gtid-purged=OFF ghost', stdout=out)
    for service, target, filename in [('ghost', '/var/lib/ghost/content', 'ghost-content.tar.gz'), ('changedetection', '/datastore', 'changedetection.tar.gz')]:
        row = next(r for r in rows if r['Config']['Labels']['com.docker.compose.service'] == service)
        mount = next(m for m in row['Mounts'] if m['Destination'] == target)
        run('tar', '-czf', str(destination / filename), '-C', mount['Source'], '.')
    run('tar', '-czf', str(destination / 'source-config.tar.gz'), '--exclude=./backup', '--exclude=./docker-config', '--exclude=./buildx-download', '--exclude=./application.tar.gz', '-C', str(ROOT), '.')
    for filename in ('postgres.dump', 'ghost.sql', 'ghost-content.tar.gz', 'changedetection.tar.gz', 'source-config.tar.gz'):
        assert (destination / filename).stat().st_size > 0
    manifest['sha256'] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in destination.iterdir() if p.is_file()}
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    (destination / 'RESTORE.md').write_text('''# Rollback (authorized operator only)
Stop writers with /opt/seharadar-test/compose.sh stop worker backend ui ghost changedetection.
Restore source/config using tar -xzf source-config.tar.gz -C /opt/seharadar-test.
Set original isolated image references to retained rollback tags from manifest.json if necessary.
Keep worker stopped. Image/config rollback alone does not revert schema changes.
For complete data rollback, while writers remain stopped:
cat postgres.dump | /opt/seharadar-test/compose.sh exec -T database pg_restore -U newsroom -d newsroom --clean --if-exists --exit-on-error
cat ghost.sql | /opt/seharadar-test/compose.sh exec -T ghost-db sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -u root ghost'
Empty only the exact Ghost-content and ChangeDetection mount directories recorded in manifest.json, then extract their archives there, preserving ownership. Never delete volumes.
Start /opt/seharadar-test/compose.sh up -d --no-build --wait database ghost-db browser changedetection ghost backend ui.
Verify health/auth/origin, integration IDs and delivery markers. Resume worker only with explicit approval.
These dumps include secrets; do not print them. Original named volumes/network remain unchanged.
''')
    print(json.dumps({'backup': str(destination), **manifest}, indent=2))


def deploy(destination, archive):
    held()
    assert (destination / 'manifest.json').is_file(), 'Verified backup required'
    with tarfile.open(archive) as bundle:
        for item in bundle.getmembers():
            assert item.isfile() and not Path(item.name).is_absolute() and '..' not in Path(item.name).parts
        bundle.extractall(ROOT, filter='data')
    env = ROOT / '.env.local'
    lines = [line for line in env.read_text().splitlines() if not line.startswith('NEWSROOM_GHOST_ONLY=')]
    env.write_text('\n'.join(lines) + '\nNEWSROOM_GHOST_ONLY=true\n')
    env.chmod(0o600)
    isolated = ROOT / 'compose.isolated.yml'
    text = isolated.read_text()
    tag = destination.name
    for service in ('backend', 'ui', 'ghost'):
        text = text.replace('seharadar-test-' + service + ':20261011', 'seharadar-test-' + service + ':' + tag)
    isolated.write_text(text)
    activation = ROOT / 'compose.activation.yml'
    text = activation.read_text().replace('      GHOST_PUBLISHING_ENABLED: "true"', '      GHOST_PUBLISHING_ENABLED: "true"\n      NEWSROOM_GHOST_ONLY: "true"')
    activation.write_text(text)
    run(COMPOSE, 'config', '--quiet')
    build_env = {**os.environ, 'DOCKER_CONFIG': str(ROOT / 'docker-config')}
    try:
        for target in ('backend', 'ghost', 'ui'):
            run('docker', 'buildx', 'build', '--builder', 'seharadar-test-builder', '--load', '--target', target, '-t', 'seharadar-test-' + target + ':' + tag, str(ROOT), env=build_env)
    finally:
        run('docker', 'buildx', 'stop', 'seharadar-test-builder', env=build_env)
    run(COMPOSE, 'up', '-d', '--no-build', '--wait', 'database', 'ghost-db', 'browser', 'changedetection', 'ghost', 'backend', 'ui')
    run(COMPOSE, 'up', '--no-start', '--no-build', '--no-deps', 'worker')
    rows = containers()
    assert not next(r for r in rows if r['Config']['Labels']['com.docker.compose.service'] == 'worker')['State']['Running']
    old = json.loads((destination / 'manifest.json').read_text())
    for item in old['other_containers']:
        row = json.loads(subprocess.check_output(['docker', 'inspect', item['id']]))[0]
        if row['Name'] == '/buildx_buildkit_seharadar-test-builder0':
            continue
        assert row['State']['StartedAt'] == item['started'], 'Other project changed'
    print('DEPLOYED; worker held; other projects unchanged')
    run(COMPOSE, 'ps', '-a')


if __name__ == '__main__':
    action, path, *args = sys.argv[1:]
    destination = Path(path)
    assert destination.parent == ROOT / 'backup'
    if action == 'backup':
        backup(destination)
    elif action == 'deploy':
        deploy(destination, args[0])
    else:
        raise SystemExit('Expected backup or deploy')
