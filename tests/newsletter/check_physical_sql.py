"""Run physical-edition tests in a disposable native PostgreSQL cluster.

uv run --with-requirements backend/requirements.txt python tests/newsletter/check_physical_sql.py
Append unittest module names, e.g. test_physical test_digest test_editorial.
EPINEWS_TEST_TEMP overrides the system temporary directory.
"""

import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlencode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="*", default=["test_physical"], help="Unittest module names or dotted test IDs")
    modules = parser.parse_args().modules
    parent = Path(os.environ.get("EPINEWS_TEST_TEMP", tempfile.gettempdir()))
    if not parent.is_dir():
        raise RuntimeError(f"Temporary parent does not exist: {parent}")
    commands = {name: shutil.which(name) for name in ("initdb", "pg_ctl")}
    if not all(commands.values()):
        raise RuntimeError("Native initdb and pg_ctl must be on PATH")
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="phys-", dir=parent) as folder:
        temporary = Path(folder)
        data = temporary / "pg"
        subprocess.run([commands["initdb"], "-D", str(data), "-U", "physical_test", "-A", "trust",
                        "--encoding=UTF8", "--no-locale"], check=True, capture_output=True, text=True)
        # No TCP listener; the unique directory isolates even the socket's port namespace.
        options = f"-k {shlex.quote(folder)} -h '' -p 55439 -F"
        try:
            subprocess.run([commands["pg_ctl"], "-D", str(data), "-l", str(temporary / "postgres.log"),
                            "-o", options, "-w", "start"], check=True)
            env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(root / "backend"), str(root / "tests/newsletter"))),
                   "TEST_DATABASE_URL": "postgresql://physical_test@/postgres?" + urlencode({"host": folder, "port": 55439})}
            env.pop("PGOPTIONS", None)
            return subprocess.run([sys.executable, "-m", "unittest", "-v", *modules], cwd=root, env=env).returncode
        finally:
            if (data / "postmaster.pid").exists():
                subprocess.run([commands["pg_ctl"], "-D", str(data), "-m", "immediate", "-w", "stop"], check=True)
            if (data / "postmaster.pid").exists():
                raise RuntimeError("Temporary PostgreSQL did not stop")
            print("Temporary PostgreSQL stopped; isolated cluster removed on exit.", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
