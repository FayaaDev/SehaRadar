"""Run: docker compose exec -T browser python3 - < tests/newsletter/check_browser_kernel.py."""
import os
from pathlib import Path
import pwd
import socket
import subprocess
import tempfile
import time


def status(pid):
    return dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())


# The live service, not docker exec (which receives the startup capabilities).
assert not int(status(1)["CapBnd"], 16) & ((1 << 12) | (1 << 13)), "Controller retained network capabilities"
user = pwd.getpwnam("chrome")
# Prove the kernel, independently of Chrome flags, blocks an otherwise reachable
# loopback service for Chromium's UID.
with socket.create_connection(("127.0.0.1", 8080), timeout=3):
    pass
probe = subprocess.run(
    ["python3", "-c", "import socket; socket.create_connection(('127.0.0.1', 8080), timeout=3).close()"],
    user=user.pw_uid, group=user.pw_gid, extra_groups=[], capture_output=True, text=True,
)
assert probe.returncode == 1 and "ConnectionRefusedError" in probe.stderr, "Private socket was not rejected by the kernel"
with tempfile.TemporaryDirectory(prefix="chrome-puppeteer-proxy") as scratch:
    profile = Path(scratch) / "profile"
    profile.mkdir()
    chrome = subprocess.Popen(
        ["/usr/local/bin/newsroom-chrome", "--headless", "--no-sandbox",
         "--disable-dev-shm-usage", "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank"],
        env=dict(os.environ, TMPDIR=scratch), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            assert chrome.poll() is None, "Chrome exited before verification"
            process = status(chrome.pid)
            if process["Name"].strip() == "chrome":
                assert set(process["Uid"].split()) == {str(user.pw_uid)}
                assert all(int(process[key], 16) == 0 for key in ("CapEff", "CapPrm", "CapBnd"))
                assert process["NoNewPrivs"].strip() == "1"
                break
            time.sleep(0.1)
        else:
            raise AssertionError("Chrome process did not start")
    finally:
        chrome.terminate()
        chrome.wait(timeout=15)
print("PASS: kernel blocks private sockets; controller network capabilities removed; Chromium unprivileged, capability-free and no-new-privileges")
