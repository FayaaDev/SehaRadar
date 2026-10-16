"""Persistent, identity-bound approval state. Uses only the Python standard library."""
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

CHAT_ID = -5042654924
FOUNDERS = {242367638: "abdullah", 7123797904: "ahmad"}
ACTIONS = {"approve_abdullah", "approve_ahmad", "change", "reject"}
MAX_PLAN_ID = 80
MAX_BODY = 50000
MAX_SCOPE = 4000
MAX_METADATA = 12000
TELEGRAM_LIMIT = 4096
STATUS_RESERVE = 256
CONSENT_FIELDS = ("plan_id", "version", "body", "scope", "metadata", "expires_at")


class ApprovalError(ValueError):
    pass


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def valid_json(value):
    if value is None or type(value) in (str, bool, int):
        return True
    if type(value) is float:
        return math.isfinite(value)
    if type(value) is list:
        return all(valid_json(element) for element in value)
    if type(value) is dict:
        return all(type(key) is str and valid_json(element) for key, element in value.items())
    return False


def finite_number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def consent_text(plan):
    """The single full representation shown before any approval buttons."""
    payload = {key: plan[key] for key in CONSENT_FIELDS}
    payload["expires_at"] = float(payload["expires_at"])
    payload["digest"] = plan["digest"]
    text = "Frozen consent; expires_at = UTC seconds since Unix epoch\n" + canonical_json(payload)
    if len(text.encode("utf-16-le")) // 2 > TELEGRAM_LIMIT - STATUS_RESERVE:
        raise ApprovalError("consent too large")
    return text


class ApprovalStore:
    def __init__(self, home, clock=time.time):
        self.home = Path(home).resolve()
        self.clock = clock
        self.directory = self.home / "state" / "approvals"
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)
        except OSError:
            pass
        self.database = self.directory / "approvals.sqlite3"
        fd = os.open(self.database, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        try:
            os.chmod(self.database, 0o600)
        except OSError:
            pass
        self._schema()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            yield db
        finally:
            db.close()

    def _schema(self):
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS plans (
              plan_id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, scope TEXT NOT NULL,
              metadata TEXT NOT NULL, digest TEXT NOT NULL, expires_at REAL NOT NULL, created_at REAL NOT NULL,
              PRIMARY KEY(plan_id, version), UNIQUE(plan_id, version, digest));
            CREATE TABLE IF NOT EXISTS cards (
              nonce TEXT PRIMARY KEY, plan_id TEXT NOT NULL, version INTEGER NOT NULL, digest TEXT NOT NULL,
              chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, bot_id INTEGER NOT NULL, issued_at REAL NOT NULL,
              UNIQUE(chat_id, message_id, bot_id));
            CREATE TABLE IF NOT EXISTS votes (
              plan_id TEXT NOT NULL, version INTEGER NOT NULL, founder_id INTEGER NOT NULL, action TEXT NOT NULL,
              callback_id TEXT NOT NULL, recorded_at REAL NOT NULL, PRIMARY KEY(plan_id, version, founder_id));
            CREATE TABLE IF NOT EXISTS callback_intents (
              callback_id TEXT PRIMARY KEY, nonce TEXT NOT NULL, action TEXT NOT NULL, founder_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS handoffs (
              plan_id TEXT NOT NULL, version INTEGER NOT NULL, digest TEXT NOT NULL, created_at REAL NOT NULL,
              revoked_at REAL, revocation_reason TEXT,
              PRIMARY KEY(plan_id, version));
            CREATE TABLE IF NOT EXISTS audit (
              id INTEGER PRIMARY KEY, event TEXT NOT NULL, plan_id TEXT, version INTEGER, founder_id INTEGER,
              detail TEXT NOT NULL, recorded_at REAL NOT NULL);
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(handoffs)")}
            for name, kind in (("revoked_at", "REAL"), ("revocation_reason", "TEXT")):
                if name not in columns:
                    db.execute(f"ALTER TABLE handoffs ADD COLUMN {name} {kind}")

    @staticmethod
    def _digest(item):
        payload = {key: item[key] for key in CONSENT_FIELDS}
        payload["expires_at"] = float(payload["expires_at"])
        frozen = canonical_json(payload)
        return hashlib.sha256(frozen.encode()).hexdigest()

    @staticmethod
    def _validate_plan(item):
        required = {"plan_id", "version", "body", "scope", "metadata", "expires_at"}
        if not isinstance(item, dict) or set(item) != required:
            raise ApprovalError("invalid plan")
        plan_id = item["plan_id"]
        if not isinstance(plan_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", plan_id):
            raise ApprovalError("invalid plan")
        if type(item["version"]) is not int or not 1 <= item["version"] <= 1000000:
            raise ApprovalError("invalid plan")
        if not isinstance(item["body"], str) or not 1 <= len(item["body"]) <= MAX_BODY:
            raise ApprovalError("invalid plan")
        if not isinstance(item["scope"], str) or len(item["scope"]) > MAX_SCOPE:
            raise ApprovalError("invalid plan")
        try:
            if not valid_json(item["metadata"]):
                raise ValueError
            metadata = canonical_json(item["metadata"])
        except (TypeError, ValueError, RecursionError):
            raise ApprovalError("invalid plan") from None
        if len(metadata) > MAX_METADATA:
            raise ApprovalError("invalid plan")

    def _unexpired(self, expiry):
        now = self.clock()
        return finite_number(expiry) and finite_number(now) and expiry > now

    def import_plan(self, item):
        self._validate_plan(item)
        if not self._unexpired(item["expires_at"]):
            raise ApprovalError("invalid expiry")
        try:
            digest = self._digest(item)
        except (ValueError, UnicodeError):
            raise ApprovalError("invalid plan") from None
        try:
            consent_text({**item, "digest": digest})
        except (UnicodeError, ValueError) as exc:
            if isinstance(exc, ApprovalError):
                raise
            raise ApprovalError("invalid plan") from None
        now = self.clock()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT digest FROM plans WHERE plan_id=? AND version=?",
                                  (item["plan_id"], item["version"])).fetchone()
            highest = db.execute("SELECT MAX(version) AS v FROM plans WHERE plan_id=?", (item["plan_id"],)).fetchone()["v"]
            if existing and existing["digest"] != digest:
                db.rollback()
                raise ApprovalError("immutable version")
            if not existing and highest is not None and item["version"] <= highest:
                db.rollback()
                raise ApprovalError("version must increase")
            if not existing:
                self._revoke(db, item["plan_id"], None, "superseded")
                db.execute("INSERT INTO plans VALUES (?,?,?,?,?,?,?,?)", (item["plan_id"], item["version"], item["body"],
                           item["scope"], canonical_json(item["metadata"]), digest,
                           float(item["expires_at"]), now))
                self._audit(db, "plan_imported", item["plan_id"], item["version"], None, digest)
            db.commit()
        return self.get_plan(item["plan_id"], item["version"])

    def _audit(self, db, event, plan_id, version, founder_id, detail):
        db.execute("INSERT INTO audit(event,plan_id,version,founder_id,detail,recorded_at) VALUES (?,?,?,?,?,?)",
                   (event, plan_id, version, founder_id, detail, self.clock()))

    def get_plan(self, plan_id, version=None):
        with self._db() as db:
            if version is None:
                row = db.execute("SELECT * FROM plans WHERE plan_id=? ORDER BY version DESC LIMIT 1", (plan_id,)).fetchone()
            else:
                row = db.execute("SELECT * FROM plans WHERE plan_id=? AND version=?", (plan_id, version)).fetchone()
            if not row:
                return None
            result = dict(row)
            result["metadata"] = json.loads(result["metadata"])
            result["status"] = self._status(db, result)
            votes = dict(db.execute("SELECT founder_id, action FROM votes WHERE plan_id=? AND version=?",
                                    (plan_id, result["version"])))
            result["decisions"] = {
                name: {"approve_" + name: "approved", "reject": "rejected",
                       "change": "changes-requested"}.get(votes.get(founder), "pending")
                for founder, name in FOUNDERS.items()}
            return result

    def list_plans(self):
        with self._db() as db:
            rows = db.execute("SELECT p.* FROM plans p JOIN (SELECT plan_id, MAX(version) version FROM plans GROUP BY plan_id) c ON p.plan_id=c.plan_id AND p.version=c.version ORDER BY p.plan_id").fetchall()
            return [{**dict(row), "metadata": json.loads(row["metadata"]), "status": self._status(db, row)} for row in rows]

    def _status(self, db, plan):
        if not self._unexpired(plan["expires_at"]):
            return "expired"
        votes = db.execute("SELECT founder_id, action FROM votes WHERE plan_id=? AND version=?", (plan["plan_id"], plan["version"])).fetchall()
        actions = {row["action"] for row in votes}
        if actions & {"change", "reject"}:
            return "blocked"
        valid = {(founder, "approve_" + name) for founder, name in FOUNDERS.items()}
        return "approved" if {(row["founder_id"], row["action"]) for row in votes} == valid else "pending"

    def issue_card(self, plan_id, version, nonce, chat_id, message_id, bot_id):
        if not re.fullmatch(r"[0-9a-f]{12,32}", nonce) or (chat_id, message_id, bot_id) != (CHAT_ID, message_id, bot_id) or message_id <= 0 or bot_id <= 0:
            raise ApprovalError("invalid card")
        plan = self.get_plan(plan_id, version)
        if not plan or not self._unexpired(plan["expires_at"]):
            raise ApprovalError("unavailable plan")
        with self._db() as db:
            db.execute("INSERT INTO cards VALUES (?,?,?,?,?,?,?,?)", (nonce, plan_id, version, plan["digest"], chat_id,
                       message_id, bot_id, self.clock()))
        return plan

    def new_nonce(self):
        return secrets.token_hex(12)

    def vote(self, nonce, action, actor_id, callback_id, chat_id, message_id, bot_id, digest_prefix):
        if (action not in ACTIONS or actor_id not in FOUNDERS or not isinstance(callback_id, str)
                or not 1 <= len(callback_id) <= 128 or not re.fullmatch(r"[0-9a-f]{8}", digest_prefix)):
            raise ApprovalError("invalid callback")
        required = "approve_" + FOUNDERS[actor_id]
        if action.startswith("approve_") and action != required:
            raise ApprovalError("wrong founder action")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            card = db.execute("SELECT * FROM cards WHERE nonce=? AND chat_id=? AND message_id=? AND bot_id=?",
                              (nonce, chat_id, message_id, bot_id)).fetchone()
            if not card:
                db.rollback()
                raise ApprovalError("unknown card")
            if not card["digest"].startswith(digest_prefix):
                db.rollback()
                raise ApprovalError("content mismatch")
            prior = db.execute("SELECT * FROM callback_intents WHERE callback_id=?", (callback_id,)).fetchone()
            if prior and (prior["nonce"], prior["action"], prior["founder_id"]) != (nonce, action, actor_id):
                db.rollback()
                raise ApprovalError("callback replay mismatch")
            plan = db.execute("SELECT * FROM plans WHERE plan_id=? AND version=? AND digest=?",
                              (card["plan_id"], card["version"], card["digest"])).fetchone()
            latest = db.execute("SELECT MAX(version) AS v FROM plans WHERE plan_id=?", (card["plan_id"],)).fetchone()["v"]
            if not plan or latest != card["version"] or not self._unexpired(plan["expires_at"]):
                db.rollback()
                raise ApprovalError("stale card")
            if not prior:
                db.execute("INSERT INTO callback_intents VALUES (?,?,?,?)", (callback_id, nonce, action, actor_id))
            if action in ("change", "reject"):
                self._revoke(db, card["plan_id"], card["version"], action)
                db.execute("DELETE FROM votes WHERE plan_id=? AND version=?", (card["plan_id"], card["version"]))
                db.execute("INSERT OR REPLACE INTO votes VALUES (?,?,?,?,?,?)", (card["plan_id"], card["version"], actor_id, action, callback_id, self.clock()))
            elif not prior:
                db.execute("INSERT OR IGNORE INTO votes VALUES (?,?,?,?,?,?)", (card["plan_id"], card["version"], actor_id, action, callback_id, self.clock()))
            status = self._status(db, plan)
            if status == "approved":
                db.execute("INSERT OR IGNORE INTO handoffs(plan_id,version,digest,created_at) VALUES (?,?,?,?)", (card["plan_id"], card["version"], card["digest"], self.clock()))
            self._audit(db, "callback_saved", card["plan_id"], card["version"], actor_id, action)
            db.commit()
        return self.result(card["plan_id"], card["version"])

    def result(self, plan_id, version):
        plan = self.get_plan(plan_id, version)
        with self._db() as db:
            approvers = [row[0] for row in db.execute("SELECT founder_id FROM votes WHERE plan_id=? AND version=? AND action LIKE 'approve_%' ORDER BY founder_id", (plan_id, version))]
        return {"status": plan["status"], "approvers": approvers, "plan_id": plan_id, "version": version}

    def handoff_count(self):
        """Historical count only; never use this as execution authority."""
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM handoffs").fetchone()[0]

    def _revoke(self, db, plan_id, version, reason):
        rows = db.execute("SELECT version FROM handoffs WHERE plan_id=? AND (? IS NULL OR version=?) AND revoked_at IS NULL",
                          (plan_id, version, version)).fetchall()
        for row in rows:
            db.execute("UPDATE handoffs SET revoked_at=?,revocation_reason=? WHERE plan_id=? AND version=?",
                       (self.clock(), reason, plan_id, row["version"]))
            self._audit(db, "handoff_revoked", plan_id, row["version"], None, reason)

    def authorize_handoff(self, plan_id, version, digest):
        """Current authority at this transaction only, never a permanent execution token.

        Consumers must query immediately before acting. No work is executed here.
        Historical rows and counts are not authorization.
        """
        if (type(version) is not int or not isinstance(plan_id, str) or not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            return None
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            handoff = db.execute("SELECT * FROM handoffs WHERE plan_id=? AND version=? AND digest=?",
                                 (plan_id, version, digest)).fetchone()
            if not handoff or handoff["revoked_at"] is not None:
                db.commit()
                return None
            plan = db.execute("SELECT * FROM plans WHERE plan_id=? AND version=? AND digest=?",
                              (plan_id, version, digest)).fetchone()
            latest = db.execute("SELECT MAX(version) FROM plans WHERE plan_id=?", (plan_id,)).fetchone()[0]
            reason = None
            if not plan or latest != version:
                reason = "superseded"
            elif not self._unexpired(plan["expires_at"]):
                reason = "expired"
            else:
                try:
                    frozen = dict(plan)
                    frozen["metadata"] = json.loads(frozen["metadata"])
                    self._validate_plan({key: frozen[key] for key in CONSENT_FIELDS})
                    if self._digest(frozen) != digest:
                        reason = "content mismatch"
                    consent_text(frozen)
                except (ValueError, TypeError, UnicodeError, OverflowError):
                    reason = "invalid content"
                if reason is None and self._status(db, plan) != "approved":
                    reason = "invalid votes"
            if reason:
                self._revoke(db, plan_id, version, reason)
                db.commit()
                return None
            result = {"plan_id": plan_id, "version": version, "digest": digest,
                      "expires_at": plan["expires_at"], "created_at": handoff["created_at"]}
            db.commit()
            return result

    def audit(self):
        with self._db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM audit ORDER BY id")]
