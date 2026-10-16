"""Native single-profile launcher. No state migration, credentials, or fallback."""
import os
from pathlib import Path
import stat
import sys

PROFILE = Path('/opt/data/profiles/seha-bot')


def validate(env, uid, gid, profile=PROFILE):
    if env.get('SEHA_BOT_START_APPROVED') != 'true':
        raise ValueError('cutover not enabled by operator')
    if (uid, gid) != (10000, 10000) or os.getgroups() not in ([], [10000]):
        raise ValueError('dedicated non-root identity required')
    if env.get('HERMES_HOME') != str(PROFILE):
        raise ValueError('native profile home mismatch')
    if profile.is_symlink() or not profile.is_dir():
        raise ValueError('pre-provisioned native profile required')
    for name in ('SOUL.md', 'config.yaml', '.env', 'state.db',
                 'seha-voting/messages.sqlite3', 'plugins/seha-voting/__init__.py',
                 'plugins/seha-voting/plugin.yaml'):
        path = profile / name
        if not path.resolve().is_relative_to(profile.resolve()):
            raise ValueError('profile path escapes state volume')
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid:
            raise ValueError('profile file ownership/type mismatch')
        if name in ('.env', 'state.db', 'seha-voting/messages.sqlite3') and info.st_mode & 0o077:
            raise ValueError('private state permissions required')
    # Never overwrite a migrated plugin silently: require the packaged reviewed code.
    for name in ('__init__.py', 'plugin.yaml'):
        if (profile / 'plugins/seha-voting' / name).read_bytes() != (Path('/opt/seha-voting') / name).read_bytes():
            raise ValueError('migrated plugin differs from packaged version')


def main():
    try:
        validate(os.environ, os.getuid(), os.getgid())
        os.umask(0o077)
        Path(os.environ['XDG_RUNTIME_DIR']).mkdir(mode=0o700, parents=True, exist_ok=True)
        # Native --profile selection retains ctx.profile_name; setting only a
        # container name or HERMES_HOME is insufficient for the voting plugin.
        os.execv('/opt/hermes/.venv/bin/hermes',
                 ['hermes', '--profile', 'seha-bot', 'gateway', 'run'])
    except (OSError, ValueError):
        print('seha-bot startup denied: cutover, identity or state preflight failed.', file=sys.stderr)
        return 78


if __name__ == '__main__':
    sys.exit(main())
