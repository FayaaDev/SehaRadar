"""Read-only, deliberately value-free profile inventory. Never print file contents."""
import json
from pathlib import Path
import re
import stat

ROOT = Path('/home/fayaalink/.hermes/profiles/seha-bot')


def main():
    files = {}
    for name in ('config.yaml', '.env', 'auth.json', 'SOUL.md', 'state.db',
                 'state.db-wal', 'state.db-shm', 'sessions', 'memories', 'cron',
                 'plugins/seha-voting/__init__.py', 'seha-voting/messages.sqlite3',
                 'seha-voting/messages.sqlite3-wal', 'seha-voting/messages.sqlite3-shm'):
        path = ROOT / name
        if path.exists():
            info = path.lstat()
            files[name] = {'uid': info.st_uid, 'gid': info.st_gid,
                           'mode': stat.S_IMODE(info.st_mode), 'symlink': path.is_symlink()}
        else:
            files[name] = {'present': False}
    # Names only, never values, including provider/backend/Telegram/Ghost keys.
    keys = sorted(set(re.findall(r'^([A-Z][A-Z0-9_]*)=', (ROOT / '.env').read_text(), re.M)))
    config = (ROOT / 'config.yaml').read_text()
    print(json.dumps({'profile': 'seha-bot', 'files': files, 'environment_key_names': keys,
                      'config_contains_host_home_path': '/home/fayaalink' in config,
                      'config_contains_live_checkout': '/srv/apps/source/SehaRadar' in config,
                      'operator_identity_verified_for_deployment': False}, indent=2))


if __name__ == '__main__':
    main()
