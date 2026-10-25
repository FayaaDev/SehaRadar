"""Offline nginx body-limit check: uv run --no-project --offline python tests/newsletter/check_reply_image_proxy.py

Uses the cached epinews-smoke-ui:latest image, no published ports or Compose.
Only the backend address is replaced; a loopback nginx fixture acknowledges it.
This checks proxy routing/body limits, not backend validation or delivery.
"""
import base64
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid


ROOT = Path(__file__).resolve().parents[2]
TEMP = "/var/folders/2q/1rqmfh096px8z_t_bpn660dr0000gn/T/opencode"
IMAGE_PATH = "/api/telegram/fast-track/image"
SOURCE_PATH = "/api/telegram/fast-track"


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, timeout=60)


def main():
    image = docker("image", "inspect", "--format", "{{.Id}}", "epinews-smoke-ui:latest")
    if image.returncode:
        raise RuntimeError("Cached epinews-smoke-ui:latest image required; no pull attempted")
    image_id = image.stdout.decode().strip()
    config = (ROOT / "deployment/nginx.conf").read_text()
    original = "set $backend_upstream backend:8000;"
    if config.count(original) != 1:
        raise RuntimeError("Expected exactly one backend upstream assignment")
    config = config.replace(original, "set $backend_upstream 127.0.0.1:18000;")
    config += '\nserver { listen 127.0.0.1:18000; client_max_body_size 0; location / { return 200 "fixture-ok\\n"; } }\n'
    name = "reply-image-proxy-" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix="reply-image-proxy-", dir=TEMP) as directory:
        fixture = Path(directory)
        fixture.chmod(0o755)
        template = fixture / "default.conf.template"
        template.write_text(config)
        template.chmod(0o644)
        origin_script = fixture / "19-ghost-origin.envsh"
        origin_script.write_bytes((ROOT / "deployment/19-ghost-origin.envsh").read_bytes())
        origin_script.chmod(0o755)  # Match Dockerfile COPY --chmod=755.
        try:
            started = docker(
                "run", "--rm", "--detach", "--pull", "never", "--network", "none",
                "--name", name, "--env", "GHOST_PUBLIC_URL=https://fixture.invalid",
                "--mount", f"type=bind,src={fixture},dst=/fixture,readonly",
                "--mount", f"type=bind,src={template},dst=/etc/nginx/templates/default.conf.template,readonly",
                "--mount", f"type=bind,src={origin_script},dst=/docker-entrypoint.d/19-ghost-origin.envsh,readonly",
                image_id,
            )
            if started.returncode:
                raise RuntimeError("Disposable nginx container failed to start")
            for _ in range(40):
                ready = docker("exec", name, "wget", "-qO-", "http://127.0.0.1:18000/")
                if ready.returncode == 0 and ready.stdout == b"fixture-ok\n":
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Loopback nginx fixture did not become ready")
            if docker("exec", name, "nginx", "-t").returncode:
                raise RuntimeError("Rendered real nginx configuration failed nginx -t")
            print(f"PASS nginx -t ({image_id}, network=none)")

            def post(label, path, body, expected):
                body_file = fixture / "body.json"
                body_file.write_bytes(body)
                body_file.chmod(0o644)
                response = docker(
                    "exec", name, "wget", "-S", "-O", "-", "-T", "20",
                    "--header=Content-Type: application/json", "--post-file=/fixture/body.json",
                    "http://127.0.0.1:8080" + path,
                )
                statuses = re.findall(rb"HTTP/1\.[01] (\d{3})", response.stderr)
                status = int(statuses[-1]) if statuses else None
                if status != expected or (expected == 200 and (
                    response.returncode != 0 or response.stdout != b"fixture-ok\n"
                )):
                    raise AssertionError(f"{label}: expected {expected}, got {status}; client exit {response.returncode}")
                print(f"PASS {label}: {len(body)} bytes -> {status}")

            for label, character in (("ASCII", "a"), ("Arabic", "ع"), ("non-BMP", "😀")):
                # Match API.request's json.dumps(payload).encode(), including ASCII escapes.
                payload = json.dumps({
                    "bot_id": 1, "telegram_user_id": 2, "telegram_chat_id": -3,
                    "message_id": 4, "url": "https://example.org/report",
                    "source_text": character * 100000,
                }).encode()
                post(f"100000-character {label} source JSON", SOURCE_PATH + "?acquisition_version=1", payload, 200)
            # Valid JSON padded with whitespace to exercise the exact wire-byte boundary.
            boundary = payload + b" " * (2 * 1024 * 1024 - len(payload))
            post("exact source endpoint, 2 MiB", SOURCE_PATH, boundary, 200)
            post("exact source endpoint, over 2 MiB", SOURCE_PATH, boundary + b" ", 413)
            post("exact image endpoint, 200 KiB", IMAGE_PATH, b"x" * (200 * 1024), 200)
            # Valid base64 JSON for exactly 10 MiB of PNG-signature image bytes.
            png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=")
            image_bytes = png + bytes(10 * 1024 * 1024 - len(png))
            payload = json.dumps({
                "bot_id": 1, "telegram_user_id": 2, "telegram_chat_id": -3,
                "message_id": 5, "source_message_id": 4, "image_mime": "image/png",
                "image_base64": base64.b64encode(image_bytes).decode(),
            }).encode()
            post("10 MiB image base64 JSON", IMAGE_PATH, payload, 200)
            post("exact image endpoint, 14 MiB", IMAGE_PATH, b"x" * (14 * 1024 * 1024), 200)
            post("exact image endpoint, over 14 MiB", IMAGE_PATH, b"x" * (14 * 1024 * 1024 + 1), 413)
            post("unrelated API, 128 KiB", "/api/proxy-fixture", b"x" * (128 * 1024), 200)
            post("unrelated API, over 128 KiB", "/api/proxy-fixture", b"x" * (128 * 1024 + 1), 413)
            for path in ("/api/proxy-fixture", IMAGE_PATH + "/", IMAGE_PATH + "-other",
                         SOURCE_PATH + "/", SOURCE_PATH + "-other"):
                post(f"default limit {path}", path, b"x" * (200 * 1024), 413)
        finally:
            if docker("rm", "--force", name).returncode:
                raise RuntimeError("Could not remove disposable nginx container")
    print("PASS disposable container and temporary fixtures removed")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, AssertionError, OSError, subprocess.TimeoutExpired) as error:
        # Never dump nginx logs, request bodies, Docker output or environment.
        raise SystemExit(f"FAIL {error if isinstance(error, (RuntimeError, AssertionError)) else type(error).__name__}") from None
