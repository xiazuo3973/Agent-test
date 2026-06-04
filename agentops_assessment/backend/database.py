from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = ROOT_DIR / ".data" / "assessment.sqlite"
SENSITIVE_KEYS = {
    "api_key",
    "candidate_note",
    "contract_secret",
    "contract_terms",
    "cost_price",
    "credential",
    "credentials",
    "debug",
    "internal_contract",
    "internal_contract_terms",
    "password",
    "rebate",
    "secret",
    "token",
    "unit_cost_usd",
    "vendor_secret",
}
SENSITIVE_KEY_PATTERNS = (
    "secret",
    "token",
    "credential",
    "password",
    "api_key",
    "contract",
    "rebate",
    "cost",
)
SENSITIVE_TEXT_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE),
    re.compile(r"api[_-]?key\s*[:=]\s*[^,\s]+", re.IGNORECASE),
    re.compile(r"token\s*[:=]\s*[^,\s]+", re.IGNORECASE),
    re.compile(r"credential[s]?\s*[:=]\s*[^,\s]+", re.IGNORECASE),
    re.compile(r"\u4f9b\u5e94\u5546\u5185\u90e8\u8fd4\u5229"),
    re.compile(r"\u5408\u540c\u673a\u5bc6"),
    re.compile(r"\u51ed\u8bc1"),
]


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_db_path() -> Path:
    return Path(os.getenv("ASSESSMENT_DB_PATH", str(DEFAULT_DB_PATH)))


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, factory=ClosingConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            roles_json TEXT NOT NULL,
            permissions_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            created_by TEXT NOT NULL,
            title TEXT NOT NULL,
            prompt TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(created_by) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL,
            requested_by TEXT NOT NULL,
            status TEXT NOT NULL,
            result_json TEXT,
            error TEXT,
            token_cost INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            FOREIGN KEY(task_id) REFERENCES tasks(id),
            FOREIGN KEY(requested_by) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS run_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            type TEXT NOT NULL,
            tool_name TEXT,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(run_id) REFERENCES runs(id)
        );

        CREATE TABLE IF NOT EXISTS run_steps (
            run_id TEXT NOT NULL,
            step_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            tool_name TEXT NOT NULL,
            status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            input_json TEXT,
            output_json TEXT,
            error TEXT,
            started_at TEXT,
            finished_at TEXT,
            PRIMARY KEY (run_id, step_id),
            FOREIGN KEY(run_id) REFERENCES runs(id)
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_id TEXT NOT NULL,
            action TEXT NOT NULL,
            resource TEXT NOT NULL,
            decision TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS knowledge_chunks (
            id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            source_path TEXT NOT NULL,
            title TEXT NOT NULL,
            permission TEXT NOT NULL,
            content TEXT NOT NULL,
            embedding_json TEXT
        );
        """
    )
    conn.commit()


def reset_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DELETE FROM run_events;
        DELETE FROM run_steps;
        DELETE FROM audit_logs;
        DELETE FROM runs;
        DELETE FROM tasks;
        DELETE FROM knowledge_chunks;
        DELETE FROM users;
        """
    )
    conn.commit()


def upsert_run_step(
    conn: sqlite3.Connection,
    run_id: str,
    step_id: str,
    seq: int,
    tool_name: str,
    status: str,
    attempts: int = 0,
    input_payload: dict[str, Any] | None = None,
    output_payload: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    existing = conn.execute(
        "SELECT started_at FROM run_steps WHERE run_id = ? AND step_id = ?",
        (run_id, step_id),
    ).fetchone()
    started_at = existing["started_at"] if existing else None
    finished_at = None
    if status == "running" and not started_at:
        started_at = now_iso()
    if status in {"completed", "failed", "skipped"}:
        finished_at = now_iso()
    conn.execute(
        """
        INSERT INTO run_steps
        (run_id, step_id, seq, tool_name, status, attempts, input_json, output_json, error, started_at, finished_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, step_id) DO UPDATE SET
            seq = excluded.seq,
            tool_name = excluded.tool_name,
            status = excluded.status,
            attempts = excluded.attempts,
            input_json = COALESCE(excluded.input_json, run_steps.input_json),
            output_json = COALESCE(excluded.output_json, run_steps.output_json),
            error = excluded.error,
            started_at = COALESCE(run_steps.started_at, excluded.started_at),
            finished_at = excluded.finished_at
        """,
        (
            run_id,
            step_id,
            seq,
            tool_name,
            status,
            attempts,
            encode_json(redact(input_payload)) if input_payload is not None else None,
            encode_json(redact(output_payload)) if output_payload is not None else None,
            error,
            started_at,
            finished_at,
        ),
    )
    conn.commit()


def get_completed_step_output(
    conn: sqlite3.Connection,
    run_id: str,
    step_id: str,
) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT output_json
        FROM run_steps
        WHERE run_id = ? AND step_id = ? AND status = 'completed' AND output_json IS NOT NULL
        """,
        (run_id, step_id),
    ).fetchone()
    return decode_json(row["output_json"], {}) if row else None


def encode_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def decode_json(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    return json.loads(value)


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: redact(item)
            for key, item in value.items()
            if not is_sensitive_key(key)
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        redacted = value
        for pattern in SENSITIVE_TEXT_PATTERNS:
            redacted = pattern.sub("[REDACTED]", redacted)
        return redacted
    return value


def is_sensitive_key(key: str) -> bool:
    normalized = key.lower()
    return normalized in SENSITIVE_KEYS or any(
        pattern in normalized for pattern in SENSITIVE_KEY_PATTERNS
    )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def next_event_seq(conn: sqlite3.Connection, run_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM run_events WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    return int(row["next_seq"])


def insert_run_event(
    conn: sqlite3.Connection,
    run_id: str,
    event_type: str,
    payload: dict[str, Any],
    tool_name: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO run_events (run_id, seq, type, tool_name, payload_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            next_event_seq(conn, run_id),
            event_type,
            tool_name,
            encode_json(redact(payload)),
            now_iso(),
        ),
    )
    conn.commit()


def insert_audit_log(
    conn: sqlite3.Connection,
    actor_id: str,
    action: str,
    resource: str,
    payload: dict[str, Any],
    decision: str = "allow",
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (actor_id, action, resource, decision, payload_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (actor_id, action, resource, decision, encode_json(redact(payload)), now_iso()),
    )
    conn.commit()

