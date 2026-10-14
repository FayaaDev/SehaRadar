#!/usr/bin/env python3
"""Create a source-only rollout archive; private configuration stays on server."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

root = Path(__file__).resolve().parents[1]
paths = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root).decode().split("\0")
allowed = {"Dockerfile", ".dockerignore", ".env.example", "docker-compose.yml", "README.md", "PRODUCT.md", "DESIGN.md", "Planv1.md"}
manifest = {}
with tarfile.open(sys.argv[1], "w:gz", format=tarfile.PAX_FORMAT) as archive:
    for name in sorted(set(paths)):
        path = root / name
        if not name or not path.is_file() or path.is_symlink():
            continue
        if name not in allowed and name.split("/")[0] not in {"backend", "frontend", "deployment", "docs", "tests"}:
            continue
        if any(part.startswith(".") or part in {"node_modules", "__pycache__"} for part in Path(name).parts):
            if name not in {".dockerignore", ".env.example"}:
                continue
        archive.add(path, arcname=name, recursive=False)
        manifest[name] = hashlib.sha256(path.read_bytes()).hexdigest()
with tarfile.open(sys.argv[1]) as archive:
    assert all(m.isfile() and m.name in manifest for m in archive.getmembers())
    assert all(hashlib.sha256(archive.extractfile(m).read()).hexdigest() == manifest[m.name] for m in archive.getmembers())
Path(sys.argv[1] + '.manifest.json').write_text(json.dumps(manifest, indent=2))
print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())
