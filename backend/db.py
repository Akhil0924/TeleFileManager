"""Asynchronous SQLite index for TeleUpload chats (groups & channels), topics, and files.

Supports:
- Multiple Telegram supergroups and broadcast channels persisted in SQLite (`chats` table)
  so new groups/channels added via the UI by ID are saved permanently without editing `.env`
- Seamless automatic schema migration from single-chat databases
- Low-memory SQLite pragmas for GCP (`e2-micro` / Cloud Run) credit efficiency
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import time
from typing import Any, Optional

from backend.security import (
    build_public_download_path,
    generate_file_bearer_token,
    generate_unique_file_id,
    normalize_filename_dots,
    normalize_group_id_segment,
)

PRAGMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA temp_store = MEMORY;
PRAGMA cache_size = -4000;
PRAGMA mmap_size = 0;
PRAGMA foreign_keys = ON;
"""

MULTI_CHAT_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS chats (
    chat_id INTEGER PRIMARY KEY,
    group_segment TEXT NOT NULL,
    input_identifier TEXT NOT NULL,
    title TEXT NOT NULL,
    username TEXT,
    chat_type TEXT NOT NULL DEFAULT 'supergroup',
    is_forum INTEGER NOT NULL DEFAULT 1,
    is_primary INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS topics (
    chat_id INTEGER NOT NULL DEFAULT 0,
    topic_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    icon_color INTEGER NOT NULL DEFAULT 7322096,
    icon_emoji_id TEXT,
    is_general INTEGER NOT NULL DEFAULT 0,
    is_closed INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    PRIMARY KEY (chat_id, topic_id)
);

CREATE TABLE IF NOT EXISTS files (
    chat_id INTEGER NOT NULL DEFAULT 0,
    message_id INTEGER NOT NULL,
    topic_id INTEGER NOT NULL DEFAULT 1,
    telegram_file_id TEXT NOT NULL,
    telegram_file_unique_id TEXT NOT NULL DEFAULT '',
    telegram_filename TEXT NOT NULL,
    custom_filename TEXT,
    size INTEGER NOT NULL DEFAULT 0,
    mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    file_kind TEXT NOT NULL DEFAULT 'document',
    caption TEXT NOT NULL DEFAULT '',
    has_thumb INTEGER NOT NULL DEFAULT 0,
    date INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_files_chat_topic_date ON files(chat_id, topic_id, date DESC);
CREATE INDEX IF NOT EXISTS idx_files_chat_date ON files(chat_id, date DESC);
CREATE INDEX IF NOT EXISTS idx_files_chat_size ON files(chat_id, size DESC);
CREATE INDEX IF NOT EXISTS idx_files_chat_kind ON files(chat_id, file_kind);
"""

SORT_COLUMNS = {
    "name": "LOWER(COALESCE(NULLIF(TRIM(custom_filename), ''), telegram_filename))",
    "date": "date",
    "size": "size",
    "type": "LOWER(file_kind), LOWER(mime_type)",
}


def _coerce_numeric_chat_id(raw_id: int | str) -> int:
    try:
        return int(str(raw_id).strip())
    except ValueError:
        return 0


class DatabaseIndex:
    """Async SQLite repository for Telegram groups/channels, forum topics, and file metadata."""

    def __init__(
        self,
        db_path: Path,
        session_secret: str,
        group_id: int | str = 0,
    ) -> None:
        self.db_path = Path(db_path)
        self.session_secret = session_secret
        self.default_chat_id: int = _coerce_numeric_chat_id(group_id)
        self.group_id = normalize_group_id_segment(group_id)
        self._lock = asyncio.Lock()
        self._conn: Optional[sqlite3.Connection] = None

    def set_group_id(self, group_id: int | str) -> None:
        """Update the primary resolved Telegram chat ID."""
        numeric = _coerce_numeric_chat_id(group_id)
        if numeric != 0:
            self.default_chat_id = numeric
        self.group_id = normalize_group_id_segment(group_id)

    def _resolve_chat_id(self, chat_id: Optional[int] = None) -> int:
        if chat_id is not None and int(chat_id) != 0:
            return int(chat_id)
        return self.default_chat_id

    async def initialize(self) -> None:
        """Create database directory, open connection, and migrate legacy single-chat tables if present."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        def _init_sync() -> sqlite3.Connection:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.executescript(PRAGMA_SQL)

            # Check if legacy `files` or `topics` tables exist without `chat_id`
            existing_tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }

            if "topics" in existing_tables:
                topic_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(topics)").fetchall()
                }
                if "chat_id" not in topic_cols:
                    conn.execute("ALTER TABLE topics RENAME TO topics_legacy_v1")

            if "files" in existing_tables:
                file_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(files)").fetchall()
                }
                if "chat_id" not in file_cols:
                    conn.execute("ALTER TABLE files RENAME TO files_legacy_v1")

            conn.executescript(MULTI_CHAT_SCHEMA_SQL)

            # Migrate legacy rows if renamed tables exist
            migrated_tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            fallback_cid = self.default_chat_id
            if "topics_legacy_v1" in migrated_tables:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO topics (
                        chat_id, topic_id, title, icon_color, icon_emoji_id,
                        is_general, is_closed, created_at, updated_at, last_seen
                    )
                    SELECT ?, topic_id, title, icon_color, icon_emoji_id,
                           is_general, is_closed, created_at, updated_at, last_seen
                    FROM topics_legacy_v1
                    """,
                    (fallback_cid,),
                )
                conn.execute("DROP TABLE topics_legacy_v1")

            if "files_legacy_v1" in migrated_tables:
                legacy_file_cols = {
                    r["name"] for r in conn.execute("PRAGMA table_info(files_legacy_v1)").fetchall()
                }
                has_thumb_expr = "has_thumb" if "has_thumb" in legacy_file_cols else "0"
                conn.execute(
                    f"""
                    INSERT OR IGNORE INTO files (
                        chat_id, message_id, topic_id, telegram_file_id, telegram_file_unique_id,
                        telegram_filename, custom_filename, size, mime_type,
                        file_kind, caption, has_thumb, date, last_seen
                    )
                    SELECT ?, message_id, topic_id, telegram_file_id, telegram_file_unique_id,
                           telegram_filename, custom_filename, size, mime_type,
                           file_kind, caption, {has_thumb_expr}, date, last_seen
                    FROM files_legacy_v1
                    """,
                    (fallback_cid,),
                )
                conn.execute("DROP TABLE files_legacy_v1")

            now = int(time.time())
            conn.execute(
                """
                INSERT INTO topics (chat_id, topic_id, title, icon_color, is_general, is_closed, created_at, updated_at, last_seen)
                VALUES (?, 1, 'General', 7322096, 1, 0, ?, ?, ?)
                ON CONFLICT(chat_id, topic_id) DO NOTHING
                """,
                (fallback_cid, now, now, now),
            )
            conn.commit()
            return conn

        async with self._lock:
            if self._conn is None:
                self._conn = await asyncio.to_thread(_init_sync)

    async def close(self) -> None:
        """Close the underlying SQLite connection cleanly."""
        async with self._lock:
            if self._conn is not None:
                conn = self._conn
                self._conn = None
                await asyncio.to_thread(conn.close)

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("DatabaseIndex has not been initialized. Call initialize() first.")
        return self._conn

    async def RebindDefaultChatId(self, resolved_chat_id: int) -> None:
        """If initial rows were stored under chat_id=0 before Telegram resolved the numeric ID, rebind them."""
        old_id = self.default_chat_id
        self.set_group_id(resolved_chat_id)
        if old_id == resolved_chat_id:
            return

        def _op() -> None:
            conn = self._require_conn()
            conn.execute(
                "UPDATE OR IGNORE topics SET chat_id = ? WHERE chat_id IN (0, ?)",
                (int(resolved_chat_id), int(old_id)),
            )
            conn.execute(
                "UPDATE OR IGNORE files SET chat_id = ? WHERE chat_id IN (0, ?)",
                (int(resolved_chat_id), int(old_id)),
            )
            conn.commit()

        async with self._lock:
            await asyncio.to_thread(_op)

    # =========================================================================
    # Chats (Groups & Channels) Management
    # =========================================================================
    async def upsert_chat(
        self,
        *,
        chat_id: int,
        input_identifier: str,
        title: str,
        username: Optional[str] = None,
        chat_type: str = "supergroup",
        is_forum: bool = True,
        is_primary: bool = False,
    ) -> dict[str, Any]:
        """Save or update a Telegram supergroup or channel in SQLite."""
        now = int(time.time())
        cid = int(chat_id)
        grp_seg = normalize_group_id_segment(cid)
        clean_title = (title or f"Chat {cid}").strip()
        norm_type = (chat_type or "supergroup").lower().strip()

        def _op() -> dict[str, Any]:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO chats (
                    chat_id, group_segment, input_identifier, title, username,
                    chat_type, is_forum, is_primary, created_at, last_seen
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    group_segment = excluded.group_segment,
                    input_identifier = COALESCE(NULLIF(excluded.input_identifier, ''), chats.input_identifier),
                    title = excluded.title,
                    username = excluded.username,
                    chat_type = excluded.chat_type,
                    is_forum = excluded.is_forum,
                    is_primary = CASE WHEN excluded.is_primary = 1 THEN 1 ELSE chats.is_primary END,
                    last_seen = excluded.last_seen
                """,
                (
                    cid,
                    grp_seg,
                    str(input_identifier or cid),
                    clean_title,
                    username,
                    norm_type,
                    1 if is_forum else 0,
                    1 if is_primary else 0,
                    now,
                    now,
                ),
            )
            # Ensure General topic #1 exists for this chat
            conn.execute(
                """
                INSERT INTO topics (chat_id, topic_id, title, icon_color, is_general, is_closed, created_at, updated_at, last_seen)
                VALUES (?, 1, 'General', 7322096, 1, 0, ?, ?, ?)
                ON CONFLICT(chat_id, topic_id) DO NOTHING
                """,
                (cid, now, now, now),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT
                    c.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size,
                    (SELECT COUNT(*) FROM topics t WHERE t.chat_id = c.chat_id) AS topic_count
                FROM chats c
                LEFT JOIN files f ON f.chat_id = c.chat_id
                WHERE c.chat_id = ?
                GROUP BY c.chat_id
                """,
                (cid,),
            ).fetchone()
            return self._serialize_chat_row(row)

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def list_chats(self) -> list[dict[str, Any]]:
        """List all saved Telegram groups and channels with their file and byte counts."""
        def _op() -> list[dict[str, Any]]:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT
                    c.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size,
                    (SELECT COUNT(*) FROM topics t WHERE t.chat_id = c.chat_id) AS topic_count
                FROM chats c
                LEFT JOIN files f ON f.chat_id = c.chat_id
                GROUP BY c.chat_id
                ORDER BY c.is_primary DESC, c.created_at ASC
                """
            ).fetchall()
            return [self._serialize_chat_row(r) for r in rows]

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def get_chat(self, chat_id: int) -> Optional[dict[str, Any]]:
        """Retrieve a saved chat record by its numeric `chat_id`."""
        def _op() -> Optional[dict[str, Any]]:
            conn = self._require_conn()
            row = conn.execute(
                """
                SELECT
                    c.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size,
                    (SELECT COUNT(*) FROM topics t WHERE t.chat_id = c.chat_id) AS topic_count
                FROM chats c
                LEFT JOIN files f ON f.chat_id = c.chat_id
                WHERE c.chat_id = ?
                GROUP BY c.chat_id
                """,
                (int(chat_id),),
            ).fetchone()
            return self._serialize_chat_row(row) if row else None

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def delete_chat(self, chat_id: int) -> bool:
        """Remove a secondary group or channel and its local index from SQLite."""
        cid = int(chat_id)

        def _op() -> bool:
            conn = self._require_conn()
            conn.execute("DELETE FROM files WHERE chat_id = ?", (cid,))
            conn.execute("DELETE FROM topics WHERE chat_id = ?", (cid,))
            cur = conn.execute("DELETE FROM chats WHERE chat_id = ? AND is_primary = 0", (cid,))
            conn.commit()
            return cur.rowcount > 0

        async with self._lock:
            return await asyncio.to_thread(_op)

    # =========================================================================
    # Topics CRUD (Scoped by chat_id)
    # =========================================================================
    async def upsert_topic(
        self,
        topic_id: int,
        title: str,
        icon_color: int = 7322096,
        icon_emoji_id: Optional[str] = None,
        is_general: bool = False,
        is_closed: bool = False,
        created_at: Optional[int] = None,
        last_seen: Optional[int] = None,
        chat_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Insert or update a Telegram forum topic record."""
        now = int(time.time())
        cid = self._resolve_chat_id(chat_id)
        ts_created = int(created_at if created_at is not None else now)
        ts_seen = int(last_seen if last_seen is not None else now)
        clean_title = (title or f"Topic #{topic_id}").strip()

        def _op() -> dict[str, Any]:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO topics (
                    chat_id, topic_id, title, icon_color, icon_emoji_id,
                    is_general, is_closed, created_at, updated_at, last_seen
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, topic_id) DO UPDATE SET
                    title = excluded.title,
                    icon_color = excluded.icon_color,
                    icon_emoji_id = excluded.icon_emoji_id,
                    is_general = excluded.is_general,
                    is_closed = excluded.is_closed,
                    updated_at = excluded.updated_at,
                    last_seen = excluded.last_seen
                """,
                (
                    cid,
                    int(topic_id),
                    clean_title,
                    int(icon_color),
                    icon_emoji_id,
                    1 if is_general or int(topic_id) == 1 else 0,
                    1 if is_closed else 0,
                    ts_created,
                    now,
                    ts_seen,
                ),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT
                    t.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size
                FROM topics t
                LEFT JOIN files f ON f.chat_id = t.chat_id AND f.topic_id = t.topic_id
                WHERE t.chat_id = ? AND t.topic_id = ?
                GROUP BY t.chat_id, t.topic_id
                """,
                (cid, int(topic_id)),
            ).fetchone()
            return self._serialize_topic_row(row)

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def rename_topic(
        self,
        topic_id: int,
        new_title: str,
        chat_id: Optional[int] = None,
    ) -> Optional[dict[str, Any]]:
        """Update a topic's title in SQLite after renaming it in Telegram."""
        now = int(time.time())
        cid = self._resolve_chat_id(chat_id)
        clean_title = new_title.strip()

        def _op() -> Optional[dict[str, Any]]:
            conn = self._require_conn()
            cur = conn.execute(
                "UPDATE topics SET title = ?, updated_at = ?, last_seen = ? WHERE chat_id = ? AND topic_id = ?",
                (clean_title, now, now, cid, int(topic_id)),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                """
                SELECT
                    t.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size
                FROM topics t
                LEFT JOIN files f ON f.chat_id = t.chat_id AND f.topic_id = t.topic_id
                WHERE t.chat_id = ? AND t.topic_id = ?
                GROUP BY t.chat_id, t.topic_id
                """,
                (cid, int(topic_id)),
            ).fetchone()
            return self._serialize_topic_row(row) if row else None

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def delete_topic(self, topic_id: int, chat_id: Optional[int] = None) -> bool:
        """Delete a topic and all files indexed under it."""
        cid = self._resolve_chat_id(chat_id)

        def _op() -> bool:
            conn = self._require_conn()
            conn.execute("DELETE FROM files WHERE chat_id = ? AND topic_id = ?", (cid, int(topic_id)))
            cur = conn.execute("DELETE FROM topics WHERE chat_id = ? AND topic_id = ?", (cid, int(topic_id)))
            conn.commit()
            return cur.rowcount > 0

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def list_topics(self, chat_id: Optional[int] = None) -> list[dict[str, Any]]:
        """Return all topics for `chat_id` ordered with General first, then by title."""
        cid = self._resolve_chat_id(chat_id)

        def _op() -> list[dict[str, Any]]:
            conn = self._require_conn()
            rows = conn.execute(
                """
                SELECT
                    t.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size
                FROM topics t
                LEFT JOIN files f ON f.chat_id = t.chat_id AND f.topic_id = t.topic_id
                WHERE t.chat_id = ?
                GROUP BY t.chat_id, t.topic_id
                ORDER BY t.is_general DESC, LOWER(t.title) ASC, t.topic_id ASC
                """,
                (cid,),
            ).fetchall()
            return [self._serialize_topic_row(r) for r in rows]

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def get_topic(self, topic_id: int, chat_id: Optional[int] = None) -> Optional[dict[str, Any]]:
        """Retrieve a single topic by topic_id and chat_id."""
        cid = self._resolve_chat_id(chat_id)

        def _op() -> Optional[dict[str, Any]]:
            conn = self._require_conn()
            row = conn.execute(
                """
                SELECT
                    t.*,
                    COUNT(f.message_id) AS file_count,
                    COALESCE(SUM(f.size), 0) AS total_size
                FROM topics t
                LEFT JOIN files f ON f.chat_id = t.chat_id AND f.topic_id = t.topic_id
                WHERE t.chat_id = ? AND t.topic_id = ?
                GROUP BY t.chat_id, t.topic_id
                """,
                (cid, int(topic_id)),
            ).fetchone()
            return self._serialize_topic_row(row) if row else None

        async with self._lock:
            return await asyncio.to_thread(_op)

    # =========================================================================
    # Files CRUD (Scoped by chat_id)
    # =========================================================================
    async def upsert_file(
        self,
        *,
        message_id: int,
        topic_id: int,
        telegram_file_id: str,
        telegram_file_unique_id: str = "",
        telegram_filename: str,
        custom_filename: Optional[str] = None,
        size: int,
        mime_type: str,
        file_kind: str,
        caption: str = "",
        has_thumb: bool = False,
        date: int,
        last_seen: Optional[int] = None,
        chat_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Insert or update an indexed Telegram file while preserving existing `custom_filename`."""
        now = int(time.time())
        cid = self._resolve_chat_id(chat_id)
        ts_seen = int(last_seen if last_seen is not None else now)
        clean_tg_name = normalize_filename_dots(telegram_filename or f"file_{message_id}")
        clean_custom_name = (
            normalize_filename_dots(custom_filename)
            if custom_filename and custom_filename.strip()
            else None
        )

        def _op() -> dict[str, Any]:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO topics (chat_id, topic_id, title, icon_color, is_general, is_closed, created_at, updated_at, last_seen)
                VALUES (?, ?, ?, 7322096, ?, 0, ?, ?, ?)
                ON CONFLICT(chat_id, topic_id) DO UPDATE SET last_seen = excluded.last_seen
                """,
                (
                    cid,
                    int(topic_id),
                    "General" if int(topic_id) == 1 else f"Topic #{int(topic_id)}",
                    1 if int(topic_id) == 1 else 0,
                    now,
                    now,
                    ts_seen,
                ),
            )
            conn.execute(
                """
                INSERT INTO files (
                    chat_id, message_id, topic_id, telegram_file_id, telegram_file_unique_id,
                    telegram_filename, custom_filename, size, mime_type,
                    file_kind, caption, has_thumb, date, last_seen
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id, message_id) DO UPDATE SET
                    topic_id = excluded.topic_id,
                    telegram_file_id = excluded.telegram_file_id,
                    telegram_file_unique_id = excluded.telegram_file_unique_id,
                    telegram_filename = excluded.telegram_filename,
                    custom_filename = COALESCE(excluded.custom_filename, files.custom_filename),
                    size = excluded.size,
                    mime_type = excluded.mime_type,
                    file_kind = excluded.file_kind,
                    caption = excluded.caption,
                    has_thumb = CASE WHEN excluded.has_thumb = 1 THEN 1 ELSE files.has_thumb END,
                    date = excluded.date,
                    last_seen = excluded.last_seen
                """,
                (
                    cid,
                    int(message_id),
                    int(topic_id),
                    telegram_file_id,
                    telegram_file_unique_id or "",
                    clean_tg_name,
                    clean_custom_name,
                    int(size),
                    mime_type or "application/octet-stream",
                    file_kind or "document",
                    caption or "",
                    1 if has_thumb else 0,
                    int(date),
                    ts_seen,
                ),
            )
            conn.commit()
            row = conn.execute(
                """
                SELECT f.*, t.title AS topic_title
                FROM files f
                LEFT JOIN topics t ON t.chat_id = f.chat_id AND t.topic_id = f.topic_id
                WHERE f.chat_id = ? AND f.message_id = ?
                """,
                (cid, int(message_id)),
            ).fetchone()
            return self._serialize_file_row(row)

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def rename_file(
        self,
        message_id: int,
        custom_filename: Optional[str],
        chat_id: Optional[int] = None,
    ) -> Optional[dict[str, Any]]:
        """Update the custom filename of a file in SQLite (normalizing spaces to dots)."""
        cid = self._resolve_chat_id(chat_id)
        cleaned = (
            normalize_filename_dots(custom_filename)
            if custom_filename and custom_filename.strip()
            else None
        )

        def _op() -> Optional[dict[str, Any]]:
            conn = self._require_conn()
            cur = conn.execute(
                "UPDATE files SET custom_filename = ?, last_seen = ? WHERE chat_id = ? AND message_id = ?",
                (cleaned, int(time.time()), cid, int(message_id)),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                """
                SELECT f.*, t.title AS topic_title
                FROM files f
                LEFT JOIN topics t ON t.chat_id = f.chat_id AND t.topic_id = f.topic_id
                WHERE f.chat_id = ? AND f.message_id = ?
                """,
                (cid, int(message_id)),
            ).fetchone()
            return self._serialize_file_row(row) if row else None

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def delete_files_by_message_ids(
        self,
        message_ids: list[int],
        chat_id: Optional[int] = None,
    ) -> int:
        """Remove one or more files from the index when messages are deleted in Telegram."""
        if not message_ids:
            return 0
        cid = self._resolve_chat_id(chat_id)
        placeholders = ",".join("?" for _ in message_ids)
        params = [cid, *[int(mid) for mid in message_ids]]

        def _op() -> int:
            conn = self._require_conn()
            cur = conn.execute(
                f"DELETE FROM files WHERE chat_id = ? AND message_id IN ({placeholders})",
                params,
            )
            conn.commit()
            return cur.rowcount

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def get_file(
        self,
        message_id: int,
        chat_id: Optional[int] = None,
        group_segment: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Retrieve a single file's metadata by `message_id` and `chat_id` (or URL `group_segment`)."""
        def _op() -> Optional[dict[str, Any]]:
            conn = self._require_conn()
            resolved_cid: Optional[int] = None
            if chat_id is not None and int(chat_id) != 0:
                resolved_cid = int(chat_id)
            elif group_segment:
                clean_seg = normalize_group_id_segment(group_segment)
                chat_row = conn.execute(
                    "SELECT chat_id FROM chats WHERE group_segment = ? LIMIT 1",
                    (clean_seg,),
                ).fetchone()
                if chat_row:
                    resolved_cid = int(chat_row["chat_id"])
                elif clean_seg.isdigit():
                    # Try -100<seg> or <seg>
                    cand_super = int(f"-100{clean_seg}")
                    row_check = conn.execute(
                        "SELECT chat_id FROM files WHERE chat_id IN (?, ?, ?) AND message_id = ? LIMIT 1",
                        (cand_super, -int(clean_seg), int(clean_seg), int(message_id)),
                    ).fetchone()
                    if row_check:
                        resolved_cid = int(row_check["chat_id"])

            if resolved_cid is not None:
                row = conn.execute(
                    """
                    SELECT f.*, t.title AS topic_title
                    FROM files f
                    LEFT JOIN topics t ON t.chat_id = f.chat_id AND t.topic_id = f.topic_id
                    WHERE f.chat_id = ? AND f.message_id = ?
                    """,
                    (resolved_cid, int(message_id)),
                ).fetchone()
                if row:
                    return self._serialize_file_row(row)

            # Fallback lookup by message_id across default or any chat
            row = conn.execute(
                """
                SELECT f.*, t.title AS topic_title
                FROM files f
                LEFT JOIN topics t ON t.chat_id = f.chat_id AND t.topic_id = f.topic_id
                WHERE f.message_id = ?
                ORDER BY CASE WHEN f.chat_id = ? THEN 0 ELSE 1 END
                LIMIT 1
                """,
                (int(message_id), self.default_chat_id),
            ).fetchone()
            return self._serialize_file_row(row) if row else None

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def list_files(
        self,
        *,
        chat_id: Optional[int] = None,
        topic_id: Optional[int] = None,
        search: str = "",
        file_kind: str = "",
        sort_by: str = "date",
        sort_dir: str = "desc",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Query indexed files with chat/topic filtering, search, sorting, and pagination."""
        cid = self._resolve_chat_id(chat_id)
        sort_key = sort_by.lower().strip() if sort_by else "date"
        if sort_key not in SORT_COLUMNS:
            sort_key = "date"
        direction = "ASC" if (sort_dir or "").lower().strip() == "asc" else "DESC"
        order_expr = SORT_COLUMNS[sort_key]
        if sort_key == "type":
            order_clause = f"LOWER(f.file_kind) {direction}, LOWER(f.mime_type) {direction}, f.message_id DESC"
        elif sort_key == "name":
            order_clause = (
                f"LOWER(COALESCE(NULLIF(TRIM(f.custom_filename), ''), f.telegram_filename)) {direction}, "
                f"f.message_id DESC"
            )
        else:
            order_clause = f"f.{order_expr} {direction}, f.message_id DESC"

        safe_limit = max(1, min(int(limit), 200))
        safe_offset = max(0, int(offset))

        where_clauses: list[str] = ["f.chat_id = ?"]
        params: list[Any] = [cid]

        if topic_id is not None:
            where_clauses.append("f.topic_id = ?")
            params.append(int(topic_id))

        if file_kind and file_kind.strip().lower() not in ("", "all"):
            where_clauses.append("LOWER(f.file_kind) = ?")
            params.append(file_kind.strip().lower())

        if search and search.strip():
            pattern = f"%{search.strip().lower()}%"
            where_clauses.append(
                "("
                "LOWER(COALESCE(f.custom_filename, '')) LIKE ? OR "
                "LOWER(f.telegram_filename) LIKE ? OR "
                "LOWER(f.caption) LIKE ? OR "
                "LOWER(f.mime_type) LIKE ?"
                ")"
            )
            params.extend([pattern, pattern, pattern, pattern])

        where_sql = f"WHERE {' AND '.join(where_clauses)}"

        def _op() -> dict[str, Any]:
            conn = self._require_conn()
            count_row = conn.execute(
                f"SELECT COUNT(*) AS cnt, COALESCE(SUM(f.size), 0) AS total_bytes FROM files f {where_sql}",
                params,
            ).fetchone()
            total_count = int(count_row["cnt"]) if count_row else 0
            total_bytes = int(count_row["total_bytes"]) if count_row else 0

            rows = conn.execute(
                f"""
                SELECT f.*, t.title AS topic_title
                FROM files f
                LEFT JOIN topics t ON t.chat_id = f.chat_id AND t.topic_id = f.topic_id
                {where_sql}
                ORDER BY {order_clause}
                LIMIT ? OFFSET ?
                """,
                [*params, safe_limit, safe_offset],
            ).fetchall()

            items = [self._serialize_file_row(r) for r in rows]
            return {
                "items": items,
                "total": total_count,
                "total_bytes": total_bytes,
                "limit": safe_limit,
                "offset": safe_offset,
                "has_more": (safe_offset + len(items)) < total_count,
                "sort_by": sort_key,
                "sort_dir": direction.lower(),
                "chat_id": cid,
            }

        async with self._lock:
            return await asyncio.to_thread(_op)

    async def get_global_stats(self, chat_id: Optional[int] = None) -> dict[str, Any]:
        """Return total number of topics, files, indexed bytes, and kind breakdown for `chat_id`."""
        cid = self._resolve_chat_id(chat_id)

        def _op() -> dict[str, Any]:
            conn = self._require_conn()
            t_row = conn.execute(
                "SELECT COUNT(*) AS c FROM topics WHERE chat_id = ?",
                (cid,),
            ).fetchone()
            f_row = conn.execute(
                "SELECT COUNT(*) AS c, COALESCE(SUM(size), 0) AS s FROM files WHERE chat_id = ?",
                (cid,),
            ).fetchone()
            kind_rows = conn.execute(
                """
                SELECT file_kind, COUNT(*) AS cnt, COALESCE(SUM(size), 0) AS bytes
                FROM files
                WHERE chat_id = ?
                GROUP BY file_kind
                """,
                (cid,),
            ).fetchall()
            kind_breakdown = {
                r["file_kind"]: {"count": int(r["cnt"]), "size": int(r["bytes"])}
                for r in kind_rows
            }
            return {
                "chat_id": cid,
                "topic_count": int(t_row["c"]) if t_row else 0,
                "file_count": int(f_row["c"]) if f_row else 0,
                "total_size": int(f_row["s"]) if f_row else 0,
                "kind_breakdown": kind_breakdown,
            }

        async with self._lock:
            return await asyncio.to_thread(_op)

    def _serialize_chat_row(self, row: sqlite3.Row) -> dict[str, Any]:
        cid = int(row["chat_id"])
        return {
            "chat_id": cid,
            "group_segment": row["group_segment"],
            "input_identifier": row["input_identifier"],
            "title": row["title"],
            "username": row["username"],
            "chat_type": row["chat_type"],
            "is_forum": bool(row["is_forum"]),
            "is_channel": row["chat_type"] == "channel" or not bool(row["is_forum"]),
            "is_primary": bool(row["is_primary"]),
            "created_at": int(row["created_at"]),
            "last_seen": int(row["last_seen"]),
            "file_count": int(row["file_count"]) if "file_count" in row.keys() else 0,
            "total_size": int(row["total_size"]) if "total_size" in row.keys() else 0,
            "topic_count": int(row["topic_count"]) if "topic_count" in row.keys() else 0,
        }

    def _serialize_topic_row(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "chat_id": int(row["chat_id"]) if "chat_id" in row.keys() else self.default_chat_id,
            "topic_id": int(row["topic_id"]),
            "title": row["title"],
            "icon_color": int(row["icon_color"]),
            "icon_emoji_id": row["icon_emoji_id"],
            "is_general": bool(row["is_general"]),
            "is_closed": bool(row["is_closed"]),
            "created_at": int(row["created_at"]),
            "updated_at": int(row["updated_at"]),
            "last_seen": int(row["last_seen"]),
            "file_count": int(row["file_count"]) if "file_count" in row.keys() else 0,
            "total_size": int(row["total_size"]) if "total_size" in row.keys() else 0,
        }

    def _serialize_file_row(self, row: sqlite3.Row) -> dict[str, Any]:
        cid = int(row["chat_id"]) if "chat_id" in row.keys() else self.default_chat_id
        grp_seg = normalize_group_id_segment(cid if cid != 0 else self.group_id)
        message_id = int(row["message_id"])
        topic_id = int(row["topic_id"])
        telegram_filename = row["telegram_filename"]
        custom_filename = row["custom_filename"]
        display_filename = (
            custom_filename.strip()
            if custom_filename and custom_filename.strip()
            else telegram_filename
        )
        unique_file_id = generate_unique_file_id(self.session_secret, message_id, topic_id)
        legacy_token = generate_file_bearer_token(self.session_secret, message_id)
        download_path = build_public_download_path(grp_seg, topic_id, unique_file_id)
        has_thumb = bool(row["has_thumb"]) if "has_thumb" in row.keys() else False

        return {
            "chat_id": cid,
            "message_id": message_id,
            "group_id": grp_seg,
            "topic_id": topic_id,
            "topic_title": row["topic_title"] if "topic_title" in row.keys() and row["topic_title"] else f"Topic #{topic_id}",
            "telegram_file_id": row["telegram_file_id"],
            "telegram_file_unique_id": row["telegram_file_unique_id"],
            "unique_file_id": unique_file_id,
            "telegram_filename": telegram_filename,
            "custom_filename": custom_filename,
            "display_filename": display_filename,
            "size": int(row["size"]),
            "mime_type": row["mime_type"],
            "file_kind": row["file_kind"],
            "caption": row["caption"] or "",
            "has_thumb": has_thumb,
            "thumb_url": f"/api/files/{message_id}/thumb?chat_id={cid}" if has_thumb else None,
            "date": int(row["date"]),
            "last_seen": int(row["last_seen"]),
            "download_token": legacy_token,
            "download_path": download_path,
        }
