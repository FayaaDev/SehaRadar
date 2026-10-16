"""Offline AST scope scan; a bounded check, not a security proof."""
import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ALLOWED_IMPORTS = {
    "argparse", "contextlib", "hashlib", "json", "math", "os", "pathlib", "re",
    "secrets", "sqlite3", "time", "approvals", "hermes_constants", "telegram", "telegram.ext",
}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "system", "popen", "spawn", "execv", "execve"}


def main():
    findings = []
    for name in ("__init__.py", "approvals.py", "cli.py"):
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"), filename=name)
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module]
            for module in modules:
                if module not in ALLOWED_IMPORTS:
                    findings.append(f"{name}:{node.lineno}: unexpected import {module}")
            if isinstance(node, ast.Call):
                called = getattr(node.func, "id", getattr(node.func, "attr", ""))
                if called in FORBIDDEN_CALLS:
                    findings.append(f"{name}:{node.lineno}: forbidden call {called}")
        if name == "__init__.py":
            handlers = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute) and node.func.attr == "add_handler"]
            if len(handlers) != 3:
                findings.append("expected exactly three native handlers")
            imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                       and node.module == "approvals"]
            if len(imports) != 1 or imports[0].level != 1:
                findings.append("native entrypoint must use relative store import")
    manifest = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    if any(line.split(":", 1)[0] not in {"name", "version", "description"}
           for line in manifest.splitlines() if line.strip()):
        findings.append("unexpected manifest capabilities/dependencies")
    for finding in findings:
        print(finding)
    print(f"Static scope scan: 3 runtime Python files + manifest; {len(findings)} findings")
    return bool(findings)


if __name__ == "__main__":
    raise SystemExit(main())
