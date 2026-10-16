"""Small authenticated project board. No machine, shell or editorial endpoints."""
import hmac
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import EXPENSE_FIELDS, FOUNDERS, TASK_FIELDS, OpsError

STATIC = Path(__file__).with_name('static')
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


def validate_tokens(tokens):
    if not isinstance(tokens, dict) or set(tokens) != set(FOUNDERS):
        raise OpsError('Configure separate bearer secrets for both founders')
    values = list(tokens.values())
    if any(not isinstance(t, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', t) or len(set(t)) < 16 for t in values) or values[0] == values[1]:
        raise OpsError('Use two distinct cryptographically random secrets of at least 32 bytes (URL-safe encoded)')
    return dict(tokens)


def tokens_from_env(environ=None):
    env = os.environ if environ is None else environ
    return validate_tokens({7123797904: env.get('SEHA_OPS_FAYAA_BEARER'),
                            242367638: env.get('SEHA_OPS_DAB_BEARER')})


def make_server(store, tokens, host='127.0.0.1', port=0):
    tokens = validate_tokens(tokens)
    if host != '127.0.0.1':
        raise OpsError('Only loopback binding is supported; remote access requires separately reviewed TLS routing')

    class Handler(BaseHTTPRequestHandler):
        server_version = 'SehaOperations'
        sys_version = ''

        def log_message(self, format, *args):
            # Never log Authorization, query strings or request payloads.
            pass

        def _reply(self, status, value, content_type='application/json; charset=utf-8'):
            body = json.dumps(value, ensure_ascii=False).encode() if isinstance(value, (dict, list)) else value
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', CSP)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
            if status == 401:
                self.send_header('WWW-Authenticate', 'Bearer')
            self.end_headers()
            self.wfile.write(body)

        def _actor(self):
            auth = self.headers.get('Authorization', '')
            if not auth.startswith('Bearer '):
                return None
            candidate = auth[7:]
            if not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', candidate):
                return None
            result = None
            for founder, secret in tokens.items():
                if hmac.compare_digest(candidate, secret):
                    result = founder
            return result

        def _boundary(self):
            expected_host = '%s:%s' % self.server.server_address
            if self.headers.get('Host') != expected_host or self.headers.get('Origin', 'http://' + expected_host) != 'http://' + expected_host or self.headers.get('Sec-Fetch-Site', 'same-origin') not in ('same-origin', 'none'):
                self._reply(403, {'error': 'Same-origin requests only'})
                return False
            if '?' in self.path or '#' in self.path:
                self._reply(400, {'error': 'Query strings are not accepted; never put credentials in URLs'})
                return False
            return True

        def do_GET(self):
            if not self._boundary():
                return
            if self.path == '/':
                self._reply(200, (STATIC / 'index.html').read_bytes(), 'text/html; charset=utf-8')
                return
            if self.path in ('/static/app.js', '/static/style.css'):
                name = self.path.rsplit('/', 1)[1]
                self._reply(200, (STATIC / name).read_bytes(), 'text/javascript; charset=utf-8' if name.endswith('.js') else 'text/css; charset=utf-8')
                return
            actor_id = self._actor()
            if actor_id is None:
                self._reply(401, {'error': 'Founder authentication required'})
                return
            if self.path == '/api/state':
                self._reply(200, {'actor_id': actor_id, **store.read_state()})
            else:
                self._reply(404, {'error': 'Not found'})

        def _json(self):
            if self.headers.get_content_type() != 'application/json':
                self._reply(415, {'error': 'application/json required'})
                return None
            lengths = self.headers.get_all('Content-Length', [])
            if len(lengths) != 1 or self.headers.get('Transfer-Encoding') or not re.fullmatch(r'[0-9]+', lengths[0]):
                raise OpsError('One Content-Length required; no transfer encoding')
            length = int(lengths[0])
            if length < 1 or length > 65536:
                raise OpsError('JSON body must be 1..65536 bytes')

            def pairs(items):
                result = {}
                for key, value in items:
                    if key in result:
                        raise OpsError('Duplicate JSON keys')
                    result[key] = value
                return result
            try:
                value = json.loads(self.rfile.read(length), object_pairs_hook=pairs,
                                   parse_constant=lambda _v: (_ for _ in ()).throw(OpsError('Non-finite JSON number')))
            except (ValueError, UnicodeError):
                raise OpsError('Invalid JSON') from None
            if not isinstance(value, dict):
                raise OpsError('JSON object required')
            return value

        def _write(self):
            if not self._boundary():
                return
            actor_id = self._actor()
            if actor_id is None:
                self._reply(401, {'error': 'Founder authentication required'})
                return
            try:
                fields = self._json()
                if fields is None:
                    return
                if 'actor_id' in fields:
                    raise OpsError('Actor comes only from authenticated bearer')
                if self.command == 'POST' and self.path == '/api/tasks':
                    store._allowed(fields, TASK_FIELDS)
                    if 'title' not in fields:
                        raise OpsError('title required')
                    self._reply(201, store.create_task(actor_id, **fields))
                elif self.command == 'PATCH' and re.fullmatch(r'/api/tasks/[a-f0-9]{32}', self.path):
                    if set(fields) != {'changes', 'expected_revision'}:
                        raise OpsError('changes and expected_revision required')
                    self._reply(200, store.update_task(actor_id, self.path.rsplit('/', 1)[1], **fields))
                elif self.command == 'POST' and (self.path in ('/api/expenses', '/api/reimbursements') or re.fullmatch(r'/api/expenses/[a-f0-9]{32}/confirm', self.path)):
                    if fields.pop('confirm_write', None) is not True:
                        raise OpsError('Explicit confirm_write=true required for ledger writes; no real payment is executed')
                    if self.path == '/api/expenses':
                        store._allowed(fields, EXPENSE_FIELDS)
                        self._reply(201, store.add_expense(actor_id, **fields))
                    elif self.path == '/api/reimbursements':
                        store._allowed(fields, {'from_founder', 'to_founder', 'amount', 'currency', 'paid_on', 'evidence', 'reference'})
                        self._reply(201, store.add_reimbursement(actor_id, **fields))
                    else:
                        store._allowed(fields, {'payer', 'paid_on', 'evidence', 'payment_confirmed'})
                        self._reply(200, store.confirm_expense(actor_id, self.path.split('/')[3], **fields))
                else:
                    self._reply(404, {'error': 'Not found'})
            except OpsError as exc:
                self._reply(409 if 'conflict' in str(exc).lower() or 'Duplicate' in str(exc) or 'already confirmed' in str(exc) else 400, {'error': str(exc)})

        do_POST = _write
        do_PATCH = _write

        def do_OPTIONS(self):
            self._reply(405, {'error': 'Method not allowed'})

        do_DELETE = do_OPTIONS
        do_PUT = do_OPTIONS

        def setup(self):
            super().setup()
            self.connection.settimeout(10)

    return ThreadingHTTPServer((host, port), Handler)


def main():
    import argparse
    from .store import Store
    parser = argparse.ArgumentParser(description='Loopback-only SehaRadar project operations board')
    parser.add_argument('--database', required=True, help='Dedicated operations SQLite in a private project state directory')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    tokens = tokens_from_env()  # Fail closed before touching project state or opening a listener.
    server = make_server(Store(args.database), tokens, port=args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
