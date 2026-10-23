"""Synthetic signing keys and send-only transport for isolated monitoring smoke."""
import json
import os
from pathlib import Path
import sys
import time

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def token(variant="owner"):
    directory = Path(os.environ["MONITORING_ACCESS_TEST_JWKS_FILE"]).parent
    now = int(time.time())
    claims = {"iss": "https://" + os.environ["MONITORING_ACCESS_TEAM_DOMAIN"],
        "aud": os.environ["MONITORING_ACCESS_AUD"], "email": os.environ["MONITORING_OWNER_EMAIL"],
        "sub": "smoke-owner", "iat": now, "nbf": now, "exp": now + 3600, "type": "app"}
    if variant == "expired":
        claims.update(iat=now - 7200, nbf=now - 7200, exp=now - 3600)
    elif variant == "other-owner":
        claims["email"] = "other@example.test"
    elif variant == "wrong-audience":
        claims["aud"] = "other-audience"
    elif variant != "owner":
        raise ValueError("Unknown token variant")
    return jwt.encode(claims, (directory / "signing.pem").read_bytes(),
        algorithm="RS256", headers={"kid": "smoke"})


def main():
    if os.environ.get("MONITORING_ENVIRONMENT") != "epinews-smoke":
        raise RuntimeError("Smoke configuration required")
    action = sys.argv[1]
    directory = Path(os.environ["MONITORING_ACCESS_TEST_JWKS_FILE"]).parent
    if action == "keys":
        directory.mkdir(parents=True, exist_ok=True)
        key_path = directory / "signing.pem"
        if not key_path.exists():
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            key_path.chmod(0o600)
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        jwk.update(kid="smoke", alg="RS256", use="sig")
        (directory / "jwks.json").write_text(json.dumps({"keys": [jwk]}))
    elif action == "token":
        print(token(sys.argv[2] if len(sys.argv) > 2 else "owner"))
    elif action == "serve":
        from http.server import ThreadingHTTPServer
        from ghost_fixture import ArabicHandler
        from fixture import Handler as Base
        class Handler(ArabicHandler):
            def do_POST(self):
                if self.path == "/v1/chat/completions":
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    assert self.headers.get("Authorization") == "Bearer smoke-model-key"
                    assert body["model"] == "synthetic-smoke"
                    return Base.reply(self, 200, {"choices": [{"message": {"content": json.dumps({
                        "headline": "خبر اصطناعي لمراقبة النظام", "body": "نص اصطناعي لا يمثل خبراً حقيقياً.\n\nفقرة ثانية لاختبار المراقبة.",
                        "column_id": 1})}}]})
                super().do_POST()
        ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
    elif action == "monitor":
        from newsletter import monitor
        import httpx
        from functools import partial
        key_file = os.environ.get("MONITORING_GHOST_KEY_FILE")
        if key_file and Path(key_file).exists():
            os.environ["GHOST_ADMIN_API_KEY"] = json.loads(Path(key_file).read_text())["key"]
        configured_probe = monitor._configured_probe
        def authenticated_probe(spec):
            if spec["component"] != "monitoring_api":
                return configured_probe(spec)
            def probe():
                with httpx.Client(timeout=4, trust_env=False) as client:
                    response = client.get(spec["url"], headers={"Cf-Access-Jwt-Assertion": token()})
                    response.raise_for_status()
                    assert "data" in response.json()
                return True
            return probe
        monitor._configured_probe = authenticated_probe
        def telegram(request):
            assert request.url.host == "api.telegram.org"
            assert request.url.path == "/botsynthetic-only/sendMessage"
            assert json.loads(request.content)["chat_id"] == "-1"
            print(json.dumps({"synthetic_send_at": time.time(),
                "text": json.loads(request.content)["text"]}), flush=True)
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
        # Exercise the real scheduler and durable send barrier, never live Telegram.
        monitor.httpx.Client = partial(httpx.Client, mounts={
            "https://api.telegram.org": httpx.MockTransport(telegram)})
        monitor.main()
    elif action == "snapshot":
        import sqlite3
        path = Path(os.environ["MONITORING_SPOOL_PATH"])
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5) as connection:
            # Events and alert barriers must describe the same committed instant.
            connection.execute("BEGIN")
            print(json.dumps({"at": time.time(),
                "events": [dict(event_id=row[0], acknowledged=row[1]) for row in connection.execute(
                    "SELECT event_id,acknowledged FROM events ORDER BY event_id")],
                "projections": [dict(kind=row[0], id=row[1], payload=json.loads(row[2])) for row in connection.execute(
                    "SELECT kind,id,payload FROM projections ORDER BY kind,id")]}))
    else:
        raise ValueError("Expected keys, token, serve, monitor or snapshot")


if __name__ == "__main__":
    main()
