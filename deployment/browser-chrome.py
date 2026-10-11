#!/usr/bin/python3
"""Run upstream Chrome as the firewall-restricted user, with no capabilities."""
import os
from pathlib import Path
import pwd
import sys


user = pwd.getpwnam("chrome")
# Sockpuppet creates each profile as the controller user, before launching us.
scratch = os.environ.get("TMPDIR")
if scratch:
    path = Path(scratch)
    if path.parent != Path("/tmp") or not path.name.startswith("chrome-puppeteer-proxy"):
        raise RuntimeError("Unexpected browser scratch directory")
    os.chown(path, user.pw_uid, user.pw_gid)
    profile = path / "profile"
    if profile.exists():
        os.chown(profile, user.pw_uid, user.pw_gid)
os.environ.update(HOME=user.pw_dir, USER=user.pw_name, LOGNAME=user.pw_name)
os.execvp("setpriv", ["setpriv", f"--reuid={user.pw_uid}", f"--regid={user.pw_gid}",
                     "--clear-groups", "--bounding-set=-all", "--no-new-privs",
                     "/usr/bin/google-chrome-stable", *sys.argv[1:]])
