"""OFFLINE protocol fixture, not a production identity/transport adapter.

Only an independently trusted ingress may attest a platform actor. HMAC proves
that ingress, NOT Telegram membership or human intent. No ingress/key is shipped
or installed, and runner.py cannot invoke this module. No shell is executed.
"""
import hashlib
from contextlib import closing
import hmac
import json
import re
import sqlite3


class Denied(ValueError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def verify(envelope, signature, key, operator, now):
    fields = {'actor', 'channel', 'request_id', 'revision', 'artifact', 'target',
              'operation', 'issued_at', 'expires_at', 'explicit'}
    if not key or len(key) < 32 or not operator:
        raise Denied('identity policy missing')
    if not isinstance(envelope, dict) or set(envelope) != fields:
        raise Denied('invalid envelope')
    expected = hmac.new(key, canonical(envelope), hashlib.sha256).hexdigest()
    if (not isinstance(signature, str) or not re.fullmatch(r'[0-9a-f]{64}', signature)
            or not hmac.compare_digest(signature, expected)):
        raise Denied('unauthenticated ingress')
    if envelope['actor'] != operator or envelope['channel'] != 'fixture-verified-ingress':
        raise Denied('wrong identity/channel')
    if envelope['explicit'] is not True:
        raise Denied('explicit request missing')
    if (envelope['target'] != 'fixture' or envelope['operation'] not in ('deploy', 'test')):
        raise Denied('target/operation disabled')
    for name, pattern in [('revision', r'[0-9a-f]{40}'), ('artifact', r'sha256:[0-9a-f]{64}'),
                          ('request_id', r'[0-9a-f]{32}')]:
        if not isinstance(envelope[name], str) or not re.fullmatch(pattern, envelope[name]):
            raise Denied('invalid binding')
    issued, expires = envelope['issued_at'], envelope['expires_at']
    if (type(issued) is not int or type(expires) is not int
            or not issued <= now < expires or not 0 < expires - issued <= 300):
        raise Denied('expired/future/overlong authorization')
    return envelope


class Ledger:
    """One-use consumption plus audit in one SQLite transaction; fixtures only.

    Consumed means attempted, not successfully deployed. Uncertain results must
    never make a ticket reusable. Database is private to the trusted fixture host.
    """
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS consumed (request_id TEXT PRIMARY KEY, record TEXT NOT NULL)')

    def consume(self, envelope, signature, key, operator, now, revision, artifact, operation):
        e = verify(envelope, signature, key, operator, now)
        if (revision, artifact, operation) != (e['revision'], e['artifact'], e['operation']):
            raise Denied('wrong revision/artifact/operation')
        try:
            with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT INTO consumed VALUES (?, ?)', (e['request_id'], canonical(e).decode()))
        except sqlite3.IntegrityError as exc:
            raise Denied('replayed authorization') from exc
        return {'ok': True, 'executed': False, 'target': 'fixture', 'revision': revision}
