"""Durable state in SQLite: events with exact payloads, evidence outbox, history and counters."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  session_id TEXT, event_id TEXT, as_of TEXT, deadline TEXT, status TEXT, probability REAL,
  payload TEXT NOT NULL, state TEXT NOT NULL, receipt TEXT, attempts INTEGER DEFAULT 0,
  outcome INTEGER, baseline REAL, PRIMARY KEY (session_id, event_id));
CREATE TABLE IF NOT EXISTS evidence (
  evidence_id TEXT, session_id TEXT, payload TEXT NOT NULL, state TEXT NOT NULL,
  receipt TEXT, attempts INTEGER DEFAULT 0, PRIMARY KEY (session_id, evidence_id));
CREATE TABLE IF NOT EXISTS history (session_id TEXT, date TEXT, bar TEXT,
  PRIMARY KEY (session_id, date));
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS latency (seconds REAL);
"""


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _all(self, sql: str, *args) -> list[dict]:
        with self._db() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def _run(self, sql: str, *args) -> None:
        with self._db() as db:
            db.execute(sql, args)

    # key/value and counters
    def get(self, key: str, default=None):
        rows = self._all("SELECT value FROM kv WHERE key=?", key)
        return json.loads(rows[0]["value"]) if rows else default

    def set(self, key: str, value) -> None:
        self._run("INSERT OR REPLACE INTO kv VALUES (?,?)", key, json.dumps(value))

    def increment(self, key: str, amount: int = 1) -> int:
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            value = (json.loads(row["value"]) if row else 0) + amount
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, json.dumps(value)))
        return value

    def observe_latency(self, seconds: float) -> None:
        self._run("INSERT INTO latency VALUES (?)", seconds)

    def latencies(self) -> list[float]:
        return [r["seconds"] for r in self._all("SELECT seconds FROM latency")]

    # events
    def event(self, session_id: str, event_id: str) -> dict | None:
        rows = self._all(
            "SELECT * FROM events WHERE session_id=? AND event_id=?", session_id, event_id
        )
        return rows[0] if rows else None

    def add_event(self, session_id, event_id, as_of, deadline, status, probability,
                  payload: str, baseline) -> None:
        """First decision wins: a second insert for the same event raises."""
        self._run(
            "INSERT INTO events (session_id,event_id,as_of,deadline,status,probability,payload,"
            "state,baseline) VALUES (?,?,?,?,?,?,?,'pending',?)",
            session_id, event_id, as_of, deadline, status, probability, payload, baseline,
        )

    def update_event(self, session_id: str, event_id: str, **changes) -> None:
        columns = ",".join(f"{name}=?" for name in changes)
        self._run(
            f"UPDATE events SET {columns} WHERE session_id=? AND event_id=?",
            *changes.values(), session_id, event_id,
        )

    def events(self, session_id: str | None = None, state: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM events WHERE 1=1", []
        if session_id is not None:
            sql, args = sql + " AND session_id=?", [*args, session_id]
        if state is not None:
            sql, args = sql + " AND state=?", [*args, state]
        return self._all(sql + " ORDER BY as_of, rowid", *args)

    def accepted_counts(self) -> dict:
        rows = self._all(
            "SELECT status, COUNT(*) n FROM events WHERE state='accepted' GROUP BY status"
        )
        return {r["status"]: r["n"] for r in rows}

    def latest_payload(self) -> str | None:
        rows = self._all(
            "SELECT payload FROM events WHERE attempts>0 ORDER BY rowid DESC LIMIT 1"
        )
        return rows[0]["payload"] if rows else None

    def last_receipt_id(self) -> str | None:
        rows = self._all(
            "SELECT receipt FROM events WHERE state='accepted' ORDER BY rowid DESC LIMIT 1"
        )
        return json.loads(rows[0]["receipt"]).get("receipt_id") if rows else None

    # evidence outbox
    def queue_evidence(self, session_id: str, evidence_id: str, payload: str) -> None:
        self._run(
            "INSERT OR IGNORE INTO evidence (session_id,evidence_id,payload,state) "
            "VALUES (?,?,?,'pending')", session_id, evidence_id, payload,
        )

    def pending_evidence(self, session_id: str, limit: int) -> list[dict]:
        return self._all(
            "SELECT * FROM evidence WHERE session_id=? AND state='pending' "
            "ORDER BY attempts, rowid LIMIT ?", session_id, limit,
        )

    def update_evidence(self, session_id: str, evidence_id: str, state: str,
                        receipt: str | None = None) -> None:
        self._run(
            "UPDATE evidence SET state=?, receipt=?, attempts=attempts+1 "
            "WHERE session_id=? AND evidence_id=?", state, receipt, session_id, evidence_id,
        )

    # history of valid bars; the latest snapshot is authoritative for the dates it covers
    def merge_history(self, session_id: str, valid: list[dict], first: str, last: str) -> None:
        with self._db() as db:
            db.execute(
                "DELETE FROM history WHERE session_id=? AND date>=? AND date<=?",
                (session_id, first, last),
            )
            db.executemany(
                "INSERT OR REPLACE INTO history VALUES (?,?,?)",
                [(session_id, b["date"], json.dumps(b)) for b in valid],
            )

    def history(self, session_id: str, until: str | None = None) -> list[dict]:
        rows = self._all(
            "SELECT bar FROM history WHERE session_id=? AND date<=? ORDER BY date",
            session_id, until or "9999-12-31",
        )
        return [json.loads(r["bar"]) for r in rows]
