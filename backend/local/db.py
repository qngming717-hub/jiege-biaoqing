"""Zone 2 (Local-First): Clean SQLite storage for L1 pure local edition."""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 1


class LocalDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None

    def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS stickers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    douyin_msg_id TEXT UNIQUE,
                    source_sha256 TEXT NOT NULL DEFAULT '',
                    source_type TEXT NOT NULL DEFAULT 'dm',
                    sender_label TEXT NOT NULL DEFAULT '',
                    is_animated INTEGER NOT NULL DEFAULT 0,
                    orig_format TEXT NOT NULL DEFAULT '',
                    orig_size_bytes INTEGER NOT NULL DEFAULT 0,
                    file_name TEXT NOT NULL DEFAULT '',
                    output_format TEXT NOT NULL DEFAULT '',
                    output_size_bytes INTEGER NOT NULL DEFAULT 0,
                    tier_used INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_msg TEXT NOT NULL DEFAULT '',
                    collected_at REAL,
                    created_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_stickers_order
                    ON stickers(created_at DESC, id DESC);
                CREATE INDEX IF NOT EXISTS idx_stickers_collected
                    ON stickers(collected_at, status, id DESC);
                CREATE INDEX IF NOT EXISTS idx_stickers_sha256
                    ON stickers(source_sha256);

                CREATE TABLE IF NOT EXISTS heartbeat (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    online INTEGER NOT NULL DEFAULT 0,
                    captured_count INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
                (SCHEMA_VERSION, time.time()),
            )
            conn.commit()
            self._conn = conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("LocalDatabase.init() must be called first")
        return self._conn

    # ── Meta key-value store ──────────────────────────────────────────────

    def get_meta(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._require_conn().execute(
                "SELECT value FROM app_meta WHERE key = ?", (key,)
            ).fetchone()
            return str(row["value"]) if row else default

    def set_meta(self, key: str, value: str) -> None:
        now = time.time()
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO app_meta (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )
            conn.commit()

    def delete_meta(self, key: str) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute("DELETE FROM app_meta WHERE key = ?", (key,))
            conn.commit()

    # ── Stickers ──────────────────────────────────────────────────────────

    def insert_sticker(
        self,
        douyin_msg_id: Optional[str],
        source_sha256: str,
        source_type: str = "dm",
        sender_label: str = "",
        dedup_recent_sha_seconds: float = 0.0,
    ) -> Tuple[int, bool]:
        now = time.time()
        with self._lock:
            conn = self._require_conn()
            if douyin_msg_id:
                existing = conn.execute(
                    "SELECT id FROM stickers WHERE douyin_msg_id = ?", (douyin_msg_id,)
                ).fetchone()
                if existing is not None:
                    return int(existing["id"]), False

            if dedup_recent_sha_seconds > 0 and source_sha256:
                dup = conn.execute(
                    """
                    SELECT id FROM stickers
                    WHERE source_sha256 = ? AND status IN ('pending', 'ready')
                      AND created_at >= ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (source_sha256, now - dedup_recent_sha_seconds),
                ).fetchone()
                if dup is not None:
                    return int(dup["id"]), False

            cur = conn.execute(
                """
                INSERT INTO stickers (
                    douyin_msg_id, source_sha256, source_type, sender_label, status, created_at
                ) VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (douyin_msg_id, source_sha256, source_type, sender_label[:120], now),
            )
            conn.commit()
            return int(cur.lastrowid), True

    def get_sticker(self, sticker_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._require_conn().execute(
                "SELECT * FROM stickers WHERE id = ?", (sticker_id,)
            ).fetchone()
            return dict(row) if row else None

    def update_sticker_ready(
        self,
        sticker_id: int,
        source_sha256: str,
        is_animated: bool,
        orig_format: str,
        orig_size_bytes: int,
        file_name: str,
        output_format: str,
        output_size_bytes: int,
        tier_used: int,
    ) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                UPDATE stickers
                SET source_sha256 = ?, is_animated = ?, orig_format = ?, orig_size_bytes = ?,
                    file_name = ?, output_format = ?, output_size_bytes = ?, tier_used = ?,
                    status = 'ready', error_msg = ''
                WHERE id = ?
                """,
                (
                    source_sha256,
                    1 if is_animated else 0,
                    orig_format,
                    orig_size_bytes,
                    file_name,
                    output_format,
                    output_size_bytes,
                    tier_used,
                    sticker_id,
                ),
            )
            conn.commit()

    def update_sticker_failed(self, sticker_id: int, error_msg: str) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                "UPDATE stickers SET status = 'failed', error_msg = ? WHERE id = ?",
                (error_msg[:500], sticker_id),
            )
            conn.commit()

    def set_collected(self, sticker_id: int, collected: bool) -> Optional[Dict[str, Any]]:
        ts = time.time() if collected else None
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                "UPDATE stickers SET collected_at = ? WHERE id = ?", (ts, sticker_id)
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM stickers WHERE id = ?", (sticker_id,)).fetchone()
            return dict(row) if row else None

    def mark_all_uncollected_as_collected(self) -> int:
        now = time.time()
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                "UPDATE stickers SET collected_at = ? WHERE status = 'ready' AND collected_at IS NULL",
                (now,),
            )
            conn.commit()
            return int(cur.rowcount)

    def delete_sticker(self, sticker_id: int) -> Optional[str]:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT file_name FROM stickers WHERE id = ?", (sticker_id,)
            ).fetchone()
            if row is None:
                return None
            conn.execute("DELETE FROM stickers WHERE id = ?", (sticker_id,))
            conn.commit()
            return str(row["file_name"] or "")

    def delete_collected_stickers(self) -> List[str]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT id, file_name FROM stickers WHERE collected_at IS NOT NULL"
            ).fetchall()
            files = [str(r["file_name"]) for r in rows if r["file_name"]]
            if rows:
                conn.execute("DELETE FROM stickers WHERE collected_at IS NOT NULL")
                conn.commit()
            return files

    def list_stickers(
        self,
        *,
        collected: str = "all",
        kind: str = "all",
        q: str = "",
        ready_only: bool = False,
        limit: int = 36,
        before_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        clauses: List[str] = []
        params: List[Any] = []

        if ready_only:
            clauses.append("status = 'ready' AND file_name != ''")
        if collected == "uncollected":
            clauses.append("collected_at IS NULL")
        elif collected == "collected":
            clauses.append("collected_at IS NOT NULL")

        if kind == "animated":
            clauses.append("is_animated = 1")
        elif kind == "static":
            clauses.append("is_animated = 0")

        if q:
            clauses.append("instr(lower(sender_label), lower(?)) > 0")
            params.append(q)

        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM stickers {where} ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._require_conn().execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def get_stats(self) -> Dict[str, int]:
        with self._lock:
            row = self._require_conn().execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COUNT(*) FILTER (WHERE status = 'ready' AND file_name != '') AS ready,
                    COUNT(*) FILTER (WHERE status = 'ready' AND file_name != '' AND collected_at IS NULL) AS uncollected,
                    COUNT(*) FILTER (WHERE status = 'ready' AND file_name != '' AND collected_at IS NOT NULL) AS collected,
                    COUNT(*) FILTER (WHERE status = 'ready' AND is_animated = 1) AS animated,
                    COUNT(*) FILTER (WHERE status = 'ready' AND is_animated = 0) AS static_count,
                    COUNT(*) FILTER (WHERE status = 'failed') AS failed
                FROM stickers
                """
            ).fetchone()
            return dict(row) if row else {
                "total": 0,
                "ready": 0,
                "uncollected": 0,
                "collected": 0,
                "animated": 0,
                "static_count": 0,
                "failed": 0,
            }

    def expire_old_stickers(self, older_than_ts: float) -> List[str]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT id, file_name FROM stickers WHERE created_at < ? AND file_name != ''",
                (older_than_ts,),
            ).fetchall()
            files = [str(r["file_name"]) for r in rows if r["file_name"]]
            if rows:
                ids = [(r["id"],) for r in rows]
                conn.executemany(
                    "UPDATE stickers SET file_name = '', status = 'expired' WHERE id = ?",
                    ids,
                )
                conn.commit()
            return files

    def set_sticker_created_at_for_test(self, sticker_id: int, created_at: float) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                "UPDATE stickers SET created_at = ? WHERE id = ?", (created_at, sticker_id)
            )
            conn.commit()

    # ── Heartbeat ─────────────────────────────────────────────────────────

    def upsert_heartbeat(
        self, online: bool, captured_count: int, detail: str = ""
    ) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO heartbeat (id, online, captured_count, detail, updated_at)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    online = excluded.online,
                    captured_count = excluded.captured_count,
                    detail = excluded.detail,
                    updated_at = excluded.updated_at
                """,
                (1 if online else 0, captured_count, detail[:500], now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM heartbeat WHERE id = 1").fetchone()
            return dict(row)

    def get_heartbeat(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._require_conn().execute(
                "SELECT * FROM heartbeat WHERE id = 1"
            ).fetchone()
            return dict(row) if row else None
