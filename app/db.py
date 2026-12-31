"""SQLite persistence layer for captured calls, stock watchlist, and voice briefings."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db(db_path: Path, default_watchlist: list[str]) -> None:
    """Create tables if missing and seed default stock watchlist on first run."""
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                provider_call_sid TEXT,
                caller_number TEXT NOT NULL DEFAULT '',
                caller_name TEXT NOT NULL DEFAULT '',
                callback_number TEXT NOT NULL DEFAULT '',
                intent TEXT NOT NULL DEFAULT 'general',
                urgency TEXT NOT NULL DEFAULT 'normal',
                summary TEXT NOT NULL DEFAULT '',
                action_items TEXT NOT NULL DEFAULT '[]',
                transcript TEXT NOT NULL DEFAULT '',
                recording_url TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'captured',
                duration_seconds INTEGER,
                raw_payload TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS watchlist (
                symbol TEXT PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                added_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS briefings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                script_text TEXT NOT NULL,
                spoken_text TEXT NOT NULL,
                audio_filename TEXT,
                tts_engine TEXT,
                calls_count INTEGER NOT NULL DEFAULT 0,
                stocks_count INTEGER NOT NULL DEFAULT 0,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );
            """
        )

        existing = conn.execute("SELECT COUNT(*) AS cnt FROM watchlist").fetchone()["cnt"]
        if existing == 0 and default_watchlist:
            now = utc_now_iso()
            conn.executemany(
                "INSERT OR IGNORE INTO watchlist (symbol, label, added_at) VALUES (?, ?, ?)",
                [(sym.upper(), sym.upper(), now) for sym in default_watchlist],
            )
        conn.commit()


def _row_to_call(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    try:
        data["action_items"] = json.loads(data.get("action_items") or "[]")
    except json.JSONDecodeError:
        data["action_items"] = []
    try:
        data["raw_payload"] = json.loads(data.get("raw_payload") or "{}")
    except json.JSONDecodeError:
        data["raw_payload"] = {}
    return data


def save_call(db_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    now = payload.get("created_at") or utc_now_iso()
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO calls (
                provider, provider_call_sid, caller_number, caller_name, callback_number,
                intent, urgency, summary, action_items, transcript, recording_url,
                status, duration_seconds, raw_payload, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.get("provider", "manual"),
                payload.get("provider_call_sid"),
                payload.get("caller_number", ""),
                payload.get("caller_name", ""),
                payload.get("callback_number", ""),
                payload.get("intent", "general"),
                payload.get("urgency", "normal"),
                payload.get("summary", ""),
                json.dumps(payload.get("action_items", []), ensure_ascii=False),
                payload.get("transcript", ""),
                payload.get("recording_url", ""),
                payload.get("status", "captured"),
                payload.get("duration_seconds"),
                json.dumps(payload.get("raw_payload", {}), ensure_ascii=False),
                now,
            ),
        )
        call_id = cur.lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
    return _row_to_call(row)


def update_call_status_by_sid(
    db_path: Path,
    provider_call_sid: str,
    status: str,
    duration_seconds: int | None = None,
    recording_url: str | None = None,
) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM calls WHERE provider_call_sid = ? ORDER BY id DESC LIMIT 1",
            (provider_call_sid,),
        ).fetchone()
        if not row:
            return None
        new_duration = duration_seconds if duration_seconds is not None else row["duration_seconds"]
        new_recording = recording_url if recording_url else row["recording_url"]
        conn.execute(
            "UPDATE calls SET status = ?, duration_seconds = ?, recording_url = ? WHERE id = ?",
            (status, new_duration, new_recording, row["id"]),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM calls WHERE id = ?", (row["id"],)).fetchone()
    return _row_to_call(updated)


def list_calls(
    db_path: Path,
    limit: int = 50,
    urgency: str | None = None,
    since_iso: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if urgency:
        clauses.append("urgency = ?")
        params.append(urgency)
    if since_iso:
        clauses.append("created_at >= ?")
        params.append(since_iso)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(limit, 500)))
    with _connect(db_path) as conn:
        rows = conn.execute(
            f"SELECT * FROM calls {where} ORDER BY id DESC LIMIT ?",
            params,
        ).fetchall()
    return [_row_to_call(r) for r in rows]


def delete_call(db_path: Path, call_id: int) -> bool:
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM calls WHERE id = ?", (call_id,))
        conn.commit()
        return cur.rowcount > 0


def list_watchlist(db_path: Path) -> list[dict[str, Any]]:
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT symbol, label, added_at FROM watchlist ORDER BY symbol ASC").fetchall()
    return [dict(r) for r in rows]


def add_watchlist_symbol(db_path: Path, symbol: str, label: str | None = None) -> dict[str, Any]:
    clean_symbol = symbol.strip().upper()
    clean_label = (label or clean_symbol).strip()
    now = utc_now_iso()
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO watchlist (symbol, label, added_at) VALUES (?, ?, ?)",
            (clean_symbol, clean_label, now),
        )
        conn.commit()
        row = conn.execute(
            "SELECT symbol, label, added_at FROM watchlist WHERE symbol = ?",
            (clean_symbol,),
        ).fetchone()
    return dict(row)


def remove_watchlist_symbol(db_path: Path, symbol: str) -> bool:
    with _connect(db_path) as conn:
        cur = conn.execute("DELETE FROM watchlist WHERE symbol = ?", (symbol.strip().upper(),))
        conn.commit()
        return cur.rowcount > 0


def save_briefing(db_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    now = payload.get("created_at") or utc_now_iso()
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO briefings (
                script_text, spoken_text, audio_filename, tts_engine,
                calls_count, stocks_count, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload["script_text"],
                payload["spoken_text"],
                payload.get("audio_filename"),
                payload.get("tts_engine"),
                int(payload.get("calls_count", 0)),
                int(payload.get("stocks_count", 0)),
                json.dumps(payload.get("metadata", {}), ensure_ascii=False),
                now,
            ),
        )
        briefing_id = cur.lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM briefings WHERE id = ?", (briefing_id,)).fetchone()
    return _row_to_briefing(row)


def get_briefing(db_path: Path, briefing_id: int) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM briefings WHERE id = ?", (briefing_id,)).fetchone()
    return _row_to_briefing(row) if row else None


def get_latest_briefing(db_path: Path) -> dict[str, Any] | None:
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM briefings ORDER BY id DESC LIMIT 1").fetchone()
    return _row_to_briefing(row) if row else None


def list_briefings(db_path: Path, limit: int = 20) -> list[dict[str, Any]]:
    safe_limit = max(1, min(limit, 100))
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM briefings ORDER BY id DESC LIMIT ?",
            (safe_limit,),
        ).fetchall()
    return [_row_to_briefing(r) for r in rows]


def _row_to_briefing(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    try:
        data["metadata"] = json.loads(data.get("metadata_json") or "{}")
    except json.JSONDecodeError:
        data["metadata"] = {}
    data.pop("metadata_json", None)
    return data
