"""Telegram client and multi-group / channel synchronization service using Hydrogram.

Responsibilities:
- Connect with a user session string (`TG_SESSION_STRING`) using `hydrogram.Client`
- Support both the `.env` primary chat (`TG_CHAT_ID`) and any additional groups or
  broadcast channels added via the UI and saved in SQLite (`chats` table)
- Detect whether each chat is a Forum Supergroup (`is_forum=True`) or a Channel / Non-Forum Group
- Sync topic and file message history at startup and on demand per chat
- Register live Hydrogram handlers for new, edited, and deleted messages across all managed chats
- Fetch a fresh live Hydrogram `Message` before streaming downloads via `Client.stream_media`
- Fetch and cache Telegram media thumbnails on disk (`data/thumbs/`)
- Upload staged temporary files to a specific group/channel and topic with:
  - Spaces replaced by dots (`.`)
  - Default caption = dot-normalized filename when no caption is entered
  - Backend Telegram `file_name` parameter capped at 60 characters
  - Per-task Cancel and Cancel-All support
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import inspect
import logging
import mimetypes
from pathlib import Path
import random
import shutil
import time
from typing import Any, AsyncIterator, Optional
import uuid

from backend.config import AppConfig
from backend.db import DatabaseIndex
from backend.security import (
    ChunkStreamPlan,
    default_caption_for_filename,
    normalize_filename_dots,
    truncate_telegram_filename,
)

logger = logging.getLogger("teleupload.telegram")

try:
    from hydrogram import Client, filters  # type: ignore
    from hydrogram.handlers import (  # type: ignore
        DeletedMessagesHandler,
        EditedMessageHandler,
        MessageHandler,
    )
    from hydrogram.raw import functions as raw_functions  # type: ignore
    from hydrogram.raw import types as raw_types  # type: ignore
except ImportError:  # pragma: no cover - imported lazily or mocked in unit tests
    Client = None  # type: ignore
    filters = None  # type: ignore
    MessageHandler = None  # type: ignore
    EditedMessageHandler = None  # type: ignore
    DeletedMessagesHandler = None  # type: ignore
    raw_functions = None  # type: ignore
    raw_types = None  # type: ignore


ARCHIVE_EXTENSIONS = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".zst"}
EXCEL_EXTENSIONS = {".xls", ".xlsx", ".csv", ".tsv", ".ods"}
WORD_EXTENSIONS = {".doc", ".docx", ".odt", ".rtf"}
PPT_EXTENSIONS = {".ppt", ".pptx", ".odp", ".key"}
CODE_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".json", ".yaml", ".yml", ".md", ".txt", ".sh", ".html", ".css", ".sql"}
TOPIC_ICON_COLORS = (0x6FB9F0, 0xFFD67E, 0xCB86DB, 0x8EEE98, 0xFF93B2, 0xFB6F5F)


def classify_file_kind(media_attr: str, mime_type: str, filename: str) -> str:
    """Classify a Telegram media attachment into a specific `file_kind` for logos & filtering."""
    mime_lower = (mime_type or "").lower()
    ext = Path(filename or "").suffix.lower()

    if media_attr in ("video", "video_note") or mime_lower.startswith("video/"):
        return "video"
    if media_attr in ("audio", "voice") or mime_lower.startswith("audio/"):
        return "audio"
    if media_attr == "photo" or mime_lower.startswith("image/"):
        return "image"
    if media_attr == "animation":
        return "animation"
    if mime_lower == "application/pdf" or ext == ".pdf":
        return "pdf"
    if ext in EXCEL_EXTENSIONS or any(
        k in mime_lower for k in ("spreadsheet", "excel", "csv")
    ):
        return "excel"
    if ext in WORD_EXTENSIONS or any(
        k in mime_lower for k in ("msword", "wordprocessingml", "rtf")
    ):
        return "word"
    if ext in PPT_EXTENSIONS or any(
        k in mime_lower for k in ("presentation", "powerpoint")
    ):
        return "powerpoint"
    if ext in ARCHIVE_EXTENSIONS or any(
        token in mime_lower for token in ("zip", "tar", "rar", "7z", "gzip", "compressed")
    ):
        return "archive"
    if ext in CODE_EXTENSIONS or mime_lower.startswith("text/"):
        return "code"
    return "document"


def extract_topic_id_from_message(message: Any) -> int:
    """Extract the forum topic ID (top message ID) from a Hydrogram `Message`."""
    for attr in ("message_thread_id", "topic_id", "reply_to_top_message_id"):
        val = getattr(message, attr, None)
        if isinstance(val, int) and val > 0:
            return val

    topic_obj = getattr(message, "forum_topic_created", None)
    if topic_obj is not None and isinstance(getattr(message, "id", None), int):
        return int(message.id)

    reply_header = getattr(getattr(message, "reply_to", None), "reply_to_top_id", None)
    if isinstance(reply_header, int) and reply_header > 0:
        return reply_header

    is_topic_msg = getattr(message, "is_topic_message", None)
    reply_to_msg_id = getattr(message, "reply_to_message_id", None)
    if is_topic_msg and isinstance(reply_to_msg_id, int) and reply_to_msg_id > 0:
        return reply_to_msg_id
    if isinstance(reply_to_msg_id, int) and reply_to_msg_id > 0:
        return reply_to_msg_id

    return 1


def _message_has_thumbnail(chosen_attr: str, media_obj: Any) -> bool:
    """Check whether a Telegram media object carries an embedded thumbnail or photo."""
    if chosen_attr == "photo":
        return True
    thumbs = getattr(media_obj, "thumbs", None)
    if thumbs and len(thumbs) > 0:
        return True
    if getattr(media_obj, "thumb", None) is not None:
        return True
    return False


def extract_file_metadata_from_message(message: Any) -> Optional[dict[str, Any]]:
    """Inspect a Hydrogram `Message` and extract indexable file metadata if media is present."""
    if message is None or getattr(message, "empty", False) or getattr(message, "service", False):
        return None

    message_id = getattr(message, "id", None)
    if not isinstance(message_id, int) or message_id <= 0:
        return None

    media_candidates = (
        ("document", getattr(message, "document", None)),
        ("video", getattr(message, "video", None)),
        ("audio", getattr(message, "audio", None)),
        ("photo", getattr(message, "photo", None)),
        ("animation", getattr(message, "animation", None)),
        ("voice", getattr(message, "voice", None)),
        ("video_note", getattr(message, "video_note", None)),
    )

    chosen_attr = ""
    media_obj = None
    for attr_name, candidate in media_candidates:
        if candidate is not None:
            chosen_attr = attr_name
            media_obj = candidate
            break

    if media_obj is None:
        return None

    file_id = getattr(media_obj, "file_id", None)
    if not file_id:
        return None
    file_unique_id = getattr(media_obj, "file_unique_id", "") or ""
    file_size = int(getattr(media_obj, "file_size", 0) or 0)

    raw_date = getattr(message, "date", None)
    if isinstance(raw_date, datetime):
        if raw_date.tzinfo is None:
            msg_timestamp = int(raw_date.replace(tzinfo=timezone.utc).timestamp())
        else:
            msg_timestamp = int(raw_date.timestamp())
    elif isinstance(raw_date, (int, float)):
        msg_timestamp = int(raw_date)
    else:
        msg_timestamp = int(time.time())

    mime_type = getattr(media_obj, "mime_type", None) or ""
    raw_filename = getattr(media_obj, "file_name", None) or ""

    if not raw_filename:
        ext = mimetypes.guess_extension(mime_type) if mime_type else None
        if not ext:
            default_exts = {
                "photo": ".jpg",
                "video": ".mp4",
                "audio": ".mp3",
                "voice": ".ogg",
                "animation": ".mp4",
                "video_note": ".mp4",
                "document": ".bin",
            }
            ext = default_exts.get(chosen_attr, ".bin")
        raw_filename = f"{chosen_attr}.{message_id}{ext}"

    normalized_filename = normalize_filename_dots(raw_filename)

    if not mime_type:
        guessed_mime, _ = mimetypes.guess_type(normalized_filename)
        mime_type = guessed_mime or (
            "image/jpeg" if chosen_attr == "photo" else "application/octet-stream"
        )

    file_kind = classify_file_kind(chosen_attr, mime_type, normalized_filename)
    caption = getattr(message, "caption", None) or ""
    topic_id = extract_topic_id_from_message(message)
    has_thumb = _message_has_thumbnail(chosen_attr, media_obj)

    return {
        "message_id": message_id,
        "topic_id": topic_id,
        "telegram_file_id": str(file_id),
        "telegram_file_unique_id": str(file_unique_id),
        "telegram_filename": normalized_filename,
        "size": file_size,
        "mime_type": str(mime_type),
        "file_kind": file_kind,
        "caption": str(caption),
        "has_thumb": has_thumb,
        "date": msg_timestamp,
    }


def _extract_chat_type_and_forum(chat_obj: Any) -> tuple[str, bool]:
    """Determine `chat_type` ('channel', 'supergroup', 'group') and `is_forum` boolean from a Hydrogram Chat."""
    raw_type = getattr(chat_obj, "type", None)
    type_str = str(getattr(raw_type, "value", raw_type) or "").lower()
    if "channel" in type_str:
        chat_type = "channel"
    elif "supergroup" in type_str:
        chat_type = "supergroup"
    elif "group" in type_str:
        chat_type = "group"
    else:
        chat_type = "supergroup"

    is_forum = bool(getattr(chat_obj, "is_forum", False))
    if chat_type == "channel":
        is_forum = False
    return chat_type, is_forum


@dataclass
class UploadItemTask:
    """Live progress state for a single queued or active file upload."""

    item_id: str
    batch_id: str
    queue_position: int
    chat_id: int
    topic_id: int
    original_filename: str
    custom_filename: str
    telegram_upload_filename: str
    caption: str
    total_size: int
    temp_file_path: Path
    thumb_file_path: Optional[Path] = None
    status: str = "queued"  # queued | receiving | uploading | completed | failed | cancelled
    uploaded_size: int = 0
    speed_bps: float = 0.0
    eta_seconds: Optional[int] = None
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    created_at: float = field(default_factory=time.time)
    error: Optional[str] = None
    message_id: Optional[int] = None
    cancel_requested: bool = False

    def to_dict(self) -> dict[str, Any]:
        now = time.time()
        if self.started_at is None:
            elapsed = 0.0
        elif self.finished_at is not None:
            elapsed = max(0.0, self.finished_at - self.started_at)
        else:
            elapsed = max(0.0, now - self.started_at)

        if self.status == "completed":
            progress_pct = 100.0
        elif self.total_size > 0:
            progress_pct = min(100.0, round((self.uploaded_size / self.total_size) * 100.0, 1))
        else:
            progress_pct = 0.0

        return {
            "item_id": self.item_id,
            "batch_id": self.batch_id,
            "queue_position": self.queue_position,
            "chat_id": self.chat_id,
            "topic_id": self.topic_id,
            "original_filename": self.original_filename,
            "custom_filename": self.custom_filename,
            "telegram_upload_filename": self.telegram_upload_filename,
            "display_title": self.custom_filename or self.original_filename,
            "caption": self.caption,
            "total_size": self.total_size,
            "uploaded_size": self.uploaded_size,
            "progress_percent": progress_pct,
            "speed_bps": round(self.speed_bps, 2),
            "eta_seconds": self.eta_seconds,
            "elapsed_seconds": round(elapsed, 1),
            "status": self.status,
            "error": self.error,
            "message_id": self.message_id,
            "created_at": int(self.created_at),
        }


class TelegramService:
    """Manages the Hydrogram user client, multi-group/channel CRUD, index sync, and media streaming."""

    def __init__(self, config: AppConfig, db: DatabaseIndex) -> None:
        self.config = config
        self.db = db
        self.db.set_group_id(config.tg_chat_id)
        self.client: Optional[Any] = None
        self.resolved_chat_id: Optional[int] = None
        self.managed_chat_ids: set[int] = set()
        self.chat_title: str = "Telegram Forum Supergroup"
        self.chat_username: Optional[str] = None
        self.is_connected: bool = False
        self.is_syncing: bool = False
        self.last_sync_at: Optional[int] = None
        self.sync_error: Optional[str] = None

        self.thumbs_dir = self.config.database_path.parent / "thumbs"
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)

        self._upload_tasks: dict[str, UploadItemTask] = {}
        self._upload_order: list[str] = []
        self._upload_queue_lock = asyncio.Lock()
        self._worker_task: Optional[asyncio.Task[None]] = None
        self._current_upload_Subtask: Optional[asyncio.Task[Any]] = None
        self._current_upload_item_id: Optional[str] = None

    def _resolve_target_chat_id(self, chat_id: Optional[int] = None) -> int | str:
        if chat_id is not None and int(chat_id) != 0:
            return int(chat_id)
        if self.resolved_chat_id is not None:
            return self.resolved_chat_id
        return self.config.tg_chat_id

    async def start(self) -> None:
        """Start the Hydrogram user client, register primary + saved chats from SQLite, and sync."""
        if Client is None:
            raise RuntimeError(
                "Hydrogram is not installed. Install dependencies with `pip install -r requirements.txt`."
            )

        self.client = Client(
            name="teleupload_user_session",
            api_id=self.config.tg_api_id,
            api_hash=self.config.tg_api_hash,
            session_string=self.config.tg_session_string,
            in_memory=True,
            no_updates=False,
        )

        await self.client.start()
        self.is_connected = True

        # 1. Register primary chat from .env
        chat = await self.client.get_chat(self.config.tg_chat_id)
        self.resolved_chat_id = int(chat.id)
        await self.db.RebindDefaultChatId(self.resolved_chat_id)
        self.chat_title = getattr(chat, "title", None) or str(self.config.tg_chat_id)
        self.chat_username = getattr(chat, "username", None)
        chat_type, is_forum = _extract_chat_type_and_forum(chat)

        await self.db.upsert_chat(
            chat_id=self.resolved_chat_id,
            input_identifier=str(self.config.tg_chat_id),
            title=self.chat_title,
            username=self.chat_username,
            chat_type=chat_type,
            is_forum=is_forum,
            is_primary=True,
        )
        self.managed_chat_ids.add(self.resolved_chat_id)

        # 2. Load any additional saved groups/channels from SQLite so the user never has to add them to .env
        saved_chats = await self.db.list_chats()
        for saved in saved_chats:
            cid = int(saved["chat_id"])
            self.managed_chat_ids.add(cid)

        self._register_handlers()
        await self.sync_topics_from_telegram(chat_id=self.resolved_chat_id)
        asyncio.create_task(self.sync_all_managed_chats())

    async def stop(self) -> None:
        """Stop background tasks and disconnect the Hydrogram client cleanly."""
        await self.cancel_all_uploads()
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass

        if self.client is not None and self.is_connected:
            try:
                await self.client.stop()
            finally:
                self.is_connected = False

    async def add_chat_by_identifier(self, raw_identifier: str) -> dict[str, Any]:
        """Add a new Telegram group or channel by its ID (e.g. `-1001234567890` or `@username`),
        persist it in SQLite, and trigger background history synchronization.
        """
        cleaned = (raw_identifier or "").strip()
        if not cleaned:
            raise ValueError("Group or Channel ID cannot be empty.")
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")

        target: int | str = cleaned
        try:
            target = int(cleaned)
        except ValueError:
            target = cleaned

        chat = await self.client.get_chat(target)
        cid = int(chat.id)
        title = getattr(chat, "title", None) or str(cleaned)
        username = getattr(chat, "username", None)
        chat_type, is_forum = _extract_chat_type_and_forum(chat)

        saved = await self.db.upsert_chat(
            chat_id=cid,
            input_identifier=str(cleaned),
            title=title,
            username=username,
            chat_type=chat_type,
            is_forum=is_forum,
            is_primary=(cid == self.resolved_chat_id),
        )
        self.managed_chat_ids.add(cid)
        if is_forum:
            await self.sync_topics_from_telegram(chat_id=cid)
        asyncio.create_task(self.sync_history(chat_id=cid))
        return saved

    async def remove_chat(self, chat_id: int) -> bool:
        """Remove a secondary group or channel from SQLite and stop indexing it."""
        cid = int(chat_id)
        if cid == self.resolved_chat_id:
            raise ValueError("The primary group configured in .env cannot be removed.")
        deleted = await self.db.delete_chat(cid)
        self.managed_chat_ids.discard(cid)
        return deleted

    def _register_handlers(self) -> None:
        """Register live Hydrogram handlers for new, edited, and deleted messages across all managed chats."""
        if self.client is None:
            return

        async def _on_new_or_edited_message(_client: Any, message: Any) -> None:
            try:
                msg_chat_id = getattr(getattr(message, "chat", None), "id", None)
                if msg_chat_id is None or int(msg_chat_id) not in self.managed_chat_ids:
                    return
                await self._handle_live_message(message, chat_id=int(msg_chat_id))
            except Exception as exc:
                logger.exception("Error indexing live Telegram message: %s", exc)

        async def _on_deleted_messages(_client: Any, messages: list[Any]) -> None:
            try:
                by_chat: dict[int, list[int]] = {}
                for msg in messages:
                    msg_id = getattr(msg, "id", None)
                    msg_chat = getattr(getattr(msg, "chat", None), "id", None)
                    target_cid = int(msg_chat) if msg_chat is not None else (self.resolved_chat_id or 0)
                    if target_cid not in self.managed_chat_ids:
                        continue
                    if isinstance(msg_id, int) and msg_id > 0:
                        by_chat.setdefault(target_cid, []).append(msg_id)
                for cid, deleted_ids in by_chat.items():
                    await self.db.delete_files_by_message_ids(deleted_ids, chat_id=cid)
            except Exception as exc:
                logger.exception("Error processing deleted Telegram messages: %s", exc)

        self.client.add_handler(MessageHandler(_on_new_or_edited_message))
        self.client.add_handler(EditedMessageHandler(_on_new_or_edited_message))
        self.client.add_handler(DeletedMessagesHandler(_on_deleted_messages))

    async def _handle_live_message(self, message: Any, chat_id: Optional[int] = None) -> None:
        """Index a newly received or edited Telegram message (including forum service updates)."""
        cid = int(chat_id) if chat_id is not None else (self.resolved_chat_id or 0)
        topic_created = getattr(message, "forum_topic_created", None)
        if topic_created is not None:
            topic_id = int(getattr(message, "id", 1))
            title = getattr(topic_created, "title", None) or getattr(topic_created, "name", f"Topic #{topic_id}")
            icon_color = int(getattr(topic_created, "icon_color", 0x6FB9F0) or 0x6FB9F0)
            await self.db.upsert_topic(topic_id=topic_id, title=title, icon_color=icon_color, chat_id=cid)
            return

        topic_edited = getattr(message, "forum_topic_edited", None)
        if topic_edited is not None:
            topic_id = extract_topic_id_from_message(message)
            new_title = getattr(topic_edited, "title", None) or getattr(topic_edited, "name", None)
            if new_title:
                await self.db.rename_topic(topic_id, str(new_title), chat_id=cid)
            return

        meta = extract_file_metadata_from_message(message)
        if meta is not None:
            await self.db.upsert_file(chat_id=cid, **meta)

    async def _resolve_supergroup_peer(self, chat_id: Optional[int] = None) -> Any:
        """Resolve the target supergroup/channel peer via Hydrogram's `resolve_peer`."""
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")
        target = self._resolve_target_chat_id(chat_id)
        peer = await self.client.resolve_peer(target)
        return peer

    async def _resolve_input_channel(self, chat_id: Optional[int] = None) -> Any:
        """Convert the resolved `InputPeerChannel` into an `InputChannel` for MTProto `channels.*` calls."""
        peer = await self._resolve_supergroup_peer(chat_id=chat_id)
        if raw_types is not None and hasattr(peer, "channel_id") and hasattr(peer, "access_hash"):
            return raw_types.InputChannel(
                channel_id=peer.channel_id,
                access_hash=peer.access_hash,
            )
        return peer

    async def sync_topics_from_telegram(self, chat_id: Optional[int] = None) -> list[dict[str, Any]]:
        """Synchronize a forum supergroup's topics from Telegram into SQLite."""
        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)

        if self.client is None:
            return await self.db.list_topics(chat_id=numeric_cid)

        # Skip forum topic API calls if this chat is a broadcast channel / non-forum chat
        chat_meta = await self.db.get_chat(numeric_cid)
        if chat_meta is not None and not chat_meta.get("is_forum", True):
            return await self.db.list_topics(chat_id=numeric_cid)

        if hasattr(self.client, "get_forum_topics"):
            try:
                async for topic in self.client.get_forum_topics(target):
                    topic_id = int(getattr(topic, "id", None) or getattr(topic, "top_message", 1))
                    title = getattr(topic, "title", None) or getattr(topic, "name", None) or (
                        "General" if topic_id == 1 else f"Topic #{topic_id}"
                    )
                    icon_color = int(getattr(topic, "icon_color", 0x6FB9F0) or 0x6FB9F0)
                    icon_emoji_id = getattr(topic, "icon_emoji_id", None)
                    is_closed = bool(getattr(topic, "is_closed", False) or getattr(topic, "closed", False))
                    await self.db.upsert_topic(
                        chat_id=numeric_cid,
                        topic_id=topic_id,
                        title=str(title),
                        icon_color=icon_color,
                        icon_emoji_id=str(icon_emoji_id) if icon_emoji_id else None,
                        is_general=(topic_id == 1),
                        is_closed=is_closed,
                    )
                return await self.db.list_topics(chat_id=numeric_cid)
            except Exception as exc:
                logger.debug("High-level get_forum_topics fallback to MTProto invoke: %s", exc)

        if raw_functions is not None and hasattr(raw_functions.channels, "GetForumTopics"):
            try:
                input_channel = await self._resolve_input_channel(chat_id=numeric_cid)
                result = await self.client.invoke(
                    raw_functions.channels.GetForumTopics(
                        channel=input_channel,
                        offset_date=0,
                        offset_id=0,
                        offset_topic=0,
                        limit=100,
                    )
                )
                for topic in getattr(result, "topics", []) or []:
                    topic_id = int(getattr(topic, "id", 1))
                    title = getattr(topic, "title", None) or (
                        "General" if topic_id == 1 else f"Topic #{topic_id}"
                    )
                    icon_color = int(getattr(topic, "icon_color", 0x6FB9F0) or 0x6FB9F0)
                    icon_emoji_id = getattr(topic, "icon_emoji_id", None)
                    is_closed = bool(getattr(topic, "closed", False))
                    await self.db.upsert_topic(
                        chat_id=numeric_cid,
                        topic_id=topic_id,
                        title=str(title),
                        icon_color=icon_color,
                        icon_emoji_id=str(icon_emoji_id) if icon_emoji_id else None,
                        is_general=(topic_id == 1),
                        is_closed=is_closed,
                    )
            except Exception as exc:
                logger.debug("GetForumTopics skipped or unsupported for chat %s: %s", numeric_cid, exc)

        return await self.db.list_topics(chat_id=numeric_cid)

    async def sync_all_managed_chats(self) -> None:
        """Sync history for the primary chat and all saved groups/channels in SQLite."""
        for cid in list(self.managed_chat_ids):
            await self.sync_history(chat_id=cid)

    async def sync_history(self, chat_id: Optional[int] = None) -> dict[str, Any]:
        """Scan chat history for `chat_id` to index topics and media files."""
        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)

        if self.client is None:
            return await self.db.get_global_stats(chat_id=numeric_cid)

        self.is_syncing = True
        self.sync_error = None
        indexed_files = 0
        scanned_messages = 0
        limit = self.config.sync_message_limit

        try:
            await self.sync_topics_from_telegram(chat_id=numeric_cid)
            history_kwargs: dict[str, Any] = {}
            if limit > 0:
                history_kwargs["limit"] = limit

            async for message in self.client.get_chat_history(target, **history_kwargs):
                scanned_messages += 1
                topic_created = getattr(message, "forum_topic_created", None)
                if topic_created is not None:
                    t_id = int(getattr(message, "id", 1))
                    t_title = (
                        getattr(topic_created, "title", None)
                        or getattr(topic_created, "name", None)
                        or f"Topic #{t_id}"
                    )
                    t_color = int(getattr(topic_created, "icon_color", 0x6FB9F0) or 0x6FB9F0)
                    await self.db.upsert_topic(
                        chat_id=numeric_cid,
                        topic_id=t_id,
                        title=str(t_title),
                        icon_color=t_color,
                    )
                    continue

                meta = extract_file_metadata_from_message(message)
                if meta is not None:
                    await self.db.upsert_file(chat_id=numeric_cid, **meta)
                    indexed_files += 1

            self.last_sync_at = int(time.time())
            logger.info(
                "Telegram history sync finished for chat %s: scanned %d messages, indexed %d files.",
                numeric_cid,
                scanned_messages,
                indexed_files,
            )
        except Exception as exc:
            self.sync_error = str(exc)
            logger.exception("Telegram history sync failed for chat %s: %s", numeric_cid, exc)
        finally:
            self.is_syncing = False

        return await self.db.get_global_stats(chat_id=numeric_cid)

    async def create_topic(
        self,
        title: str,
        icon_color: Optional[int] = None,
        chat_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Create a new forum topic in the specified Telegram supergroup and index it as a folder."""
        clean_title = (title or "").strip()
        if not clean_title:
            raise ValueError("Topic title cannot be empty.")
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")

        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)
        chosen_color = int(icon_color) if icon_color is not None else random.choice(TOPIC_ICON_COLORS)
        topic_id: Optional[int] = None

        if hasattr(self.client, "create_forum_topic"):
            created = await self.client.create_forum_topic(
                chat_id=target,
                title=clean_title,
                icon_color=chosen_color,
            )
            topic_id = int(getattr(created, "id", None) or getattr(created, "top_message", 0))
        elif raw_functions is not None:
            input_channel = await self._resolve_input_channel(chat_id=numeric_cid)
            updates = await self.client.invoke(
                raw_functions.channels.CreateForumTopic(
                    channel=input_channel,
                    title=clean_title,
                    random_id=random.randint(1, 2**62 - 1),
                    icon_color=chosen_color,
                )
            )
            for upd in getattr(updates, "updates", []) or []:
                msg = getattr(upd, "message", None)
                if msg is not None and isinstance(getattr(msg, "id", None), int):
                    topic_id = int(msg.id)
                    break

        if not topic_id or topic_id <= 0:
            topics = await self.sync_topics_from_telegram(chat_id=numeric_cid)
            for t in topics:
                if t["title"].lower() == clean_title.lower():
                    return t
            raise RuntimeError("Topic was created on Telegram, but its topic_id could not be determined.")

        return await self.db.upsert_topic(
            chat_id=numeric_cid,
            topic_id=topic_id,
            title=clean_title,
            icon_color=chosen_color,
            is_general=False,
        )

    async def rename_topic(
        self,
        topic_id: int,
        new_title: str,
        chat_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Rename a forum topic on Telegram and update the SQLite folder record."""
        clean_title = (new_title or "").strip()
        if not clean_title:
            raise ValueError("New topic title cannot be empty.")
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")

        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)

        if hasattr(self.client, "edit_forum_topic"):
            await self.client.edit_forum_topic(
                chat_id=target,
                topic_id=int(topic_id),
                title=clean_title,
            )
        elif raw_functions is not None:
            input_channel = await self._resolve_input_channel(chat_id=numeric_cid)
            await self.client.invoke(
                raw_functions.channels.EditForumTopic(
                    channel=input_channel,
                    topic_id=int(topic_id),
                    title=clean_title,
                )
            )

        updated = await self.db.rename_topic(int(topic_id), clean_title, chat_id=numeric_cid)
        if updated is None:
            updated = await self.db.upsert_topic(
                chat_id=numeric_cid,
                topic_id=int(topic_id),
                title=clean_title,
            )
        return updated

    async def delete_topic(self, topic_id: int, chat_id: Optional[int] = None) -> bool:
        """Delete a forum topic and its history on Telegram, then remove it from SQLite."""
        if int(topic_id) == 1:
            raise ValueError("The General topic (ID 1) cannot be deleted.")
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")

        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)

        if hasattr(self.client, "delete_forum_topic"):
            await self.client.delete_forum_topic(chat_id=target, topic_id=int(topic_id))
        elif raw_functions is not None:
            peer = await self._resolve_supergroup_peer(chat_id=numeric_cid)
            if hasattr(raw_functions.channels, "DeleteTopicHistory"):
                input_channel = await self._resolve_input_channel(chat_id=numeric_cid)
                await self.client.invoke(
                    raw_functions.channels.DeleteTopicHistory(
                        channel=input_channel,
                        top_msg_id=int(topic_id),
                    )
                )
            elif hasattr(raw_functions.messages, "DeleteTopicHistory"):
                await self.client.invoke(
                    raw_functions.messages.DeleteTopicHistory(
                        peer=peer,
                        top_msg_id=int(topic_id),
                    )
                )

        return await self.db.delete_topic(int(topic_id), chat_id=numeric_cid)

    async def delete_file_message(
        self,
        message_id: int,
        chat_id: Optional[int] = None,
    ) -> bool:
        """Delete a file's backing message in Telegram and remove it from SQLite."""
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")
        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)
        await self.client.delete_messages(chat_id=target, message_ids=[int(message_id)], revoke=True)
        removed = await self.db.delete_files_by_message_ids([int(message_id)], chat_id=numeric_cid)
        for cache_candidate in (
            self.thumbs_dir / f"{numeric_cid}_{int(message_id)}.jpg",
            self.thumbs_dir / f"{int(message_id)}.jpg",
        ):
            if cache_candidate.exists():
                try:
                    cache_candidate.unlink()
                except OSError:
                    pass
        return removed > 0

    async def get_live_message(
        self,
        message_id: int,
        chat_id: Optional[int] = None,
    ) -> Any:
        """Fetch a fresh live Hydrogram `Message` from Telegram prior to streaming media."""
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")
        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)
        live_msg = await self.client.get_messages(chat_id=target, message_ids=int(message_id))
        if live_msg is None or getattr(live_msg, "empty", False):
            return None
        meta = extract_file_metadata_from_message(live_msg)
        if meta is not None:
            await self.db.upsert_file(chat_id=numeric_cid, **meta)
        return live_msg

    async def get_message_thumbnail_bytes(
        self,
        message_id: int,
        chat_id: Optional[int] = None,
    ) -> Optional[bytes]:
        """Return cached or freshly downloaded JPEG thumbnail bytes for a Telegram message."""
        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)
        cache_file = self.thumbs_dir / f"{numeric_cid}_{int(message_id)}.jpg"
        legacy_cache_file = self.thumbs_dir / f"{int(message_id)}.jpg"

        if cache_file.is_file():
            return await asyncio.to_thread(cache_file.read_bytes)
        if legacy_cache_file.is_file():
            return await asyncio.to_thread(legacy_cache_file.read_bytes)

        if self.client is None:
            return None

        try:
            live_msg = await self.get_live_message(int(message_id), chat_id=numeric_cid)
            if live_msg is None:
                return None

            thumb_file_id: Optional[str] = None
            for attr in ("document", "video", "audio", "animation", "video_note", "photo"):
                media_obj = getattr(live_msg, attr, None)
                if media_obj is None:
                    continue
                thumbs = getattr(media_obj, "thumbs", None)
                if thumbs and len(thumbs) > 0:
                    thumb_file_id = getattr(thumbs[0], "file_id", None)
                    break
                single_thumb = getattr(media_obj, "thumb", None)
                if single_thumb is not None:
                    thumb_file_id = getattr(single_thumb, "file_id", None)
                    break
                if attr == "photo":
                    thumb_file_id = getattr(media_obj, "file_id", None)
                    break

            if not thumb_file_id:
                return None

            downloaded = await self.client.download_media(thumb_file_id, in_memory=True)
            if downloaded is None:
                return None
            raw_bytes = bytes(downloaded.getbuffer()) if hasattr(downloaded, "getbuffer") else bytes(downloaded)
            if raw_bytes:
                await asyncio.to_thread(cache_file.write_bytes, raw_bytes)
                return raw_bytes
        except Exception as exc:
            logger.debug("Could not download thumbnail for message %s: %s", message_id, exc)
        return None

    async def iter_media_byte_range(
        self,
        live_message: Any,
        plan: ChunkStreamPlan,
    ) -> AsyncIterator[bytes]:
        """Stream the exact byte slice requested by `plan` from Telegram using `Client.stream_media`."""
        if self.client is None:
            raise RuntimeError("Telegram client is not connected.")
        if plan.total_bytes_to_send <= 0 or plan.chunk_limit <= 0:
            return

        remaining = plan.total_bytes_to_send
        is_first_chunk = True

        async for chunk in self.client.stream_media(
            live_message,
            limit=plan.chunk_limit,
            offset=plan.first_chunk_index,
        ):
            if not chunk:
                break
            data = bytes(chunk) if not isinstance(chunk, bytes) else chunk
            if is_first_chunk:
                is_first_chunk = False
                if plan.first_chunk_offset > 0:
                    if plan.first_chunk_offset >= len(data):
                        continue
                    data = data[plan.first_chunk_offset :]

            if len(data) > remaining:
                data = data[:remaining]

            if data:
                remaining -= len(data)
                yield data

            if remaining <= 0:
                break

    def create_upload_task_entry(
        self,
        *,
        batch_id: str,
        queue_position: int,
        topic_id: int,
        original_filename: str,
        custom_filename: str,
        caption: str,
        total_size: int,
        temp_file_path: Path,
        thumb_file_path: Optional[Path] = None,
        chat_id: Optional[int] = None,
    ) -> UploadItemTask:
        """Register a new upload task entry with dot-normalized filename, default caption, and 60-char Telegram name."""
        item_id = uuid.uuid4().hex[:12]
        target = self._resolve_target_chat_id(chat_id)
        numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)
        dot_filename = normalize_filename_dots(custom_filename or original_filename)
        tg_60_filename = truncate_telegram_filename(dot_filename, max_chars=60)
        resolved_caption = default_caption_for_filename(caption, dot_filename)

        task = UploadItemTask(
            item_id=item_id,
            batch_id=batch_id,
            queue_position=queue_position,
            chat_id=numeric_cid,
            topic_id=int(topic_id),
            original_filename=original_filename,
            custom_filename=dot_filename,
            telegram_upload_filename=tg_60_filename,
            caption=resolved_caption,
            total_size=max(0, int(total_size)),
            temp_file_path=temp_file_path,
            thumb_file_path=thumb_file_path,
            status="queued",
        )
        self._upload_tasks[item_id] = task
        self._upload_order.append(item_id)
        if len(self._upload_order) > 100:
            oldest_id = self._upload_order.pop(0)
            self._upload_tasks.pop(oldest_id, None)
        return task

    def enqueue_staged_batch(self, tasks: list[UploadItemTask]) -> None:
        """Schedule a batch of staged temporary files to be uploaded to Telegram in order."""
        if not tasks:
            return
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._process_upload_queue())

    async def cancel_upload_task(self, item_id: str) -> bool:
        """Cancel a specific queued or currently uploading task and delete its temp files."""
        task = self._upload_tasks.get(item_id)
        if task is None:
            return False
        if task.status in ("completed", "failed", "cancelled"):
            return False

        task.cancel_requested = True
        if task.status == "queued":
            task.status = "cancelled"
            task.finished_at = time.time()
            task.error = "Cancelled by user"
            self._cleanup_task_temp_files(task)
            return True

        if self._current_upload_item_id == item_id and self._current_upload_Subtask is not None:
            self._current_upload_Subtask.cancel()
        task.status = "cancelled"
        task.finished_at = time.time()
        task.error = "Cancelled by user"
        return True

    async def cancel_all_uploads(self) -> int:
        """Cancel all queued and currently uploading tasks and clean up all staged temp files."""
        cancelled_count = 0
        for item_id, task in list(self._upload_tasks.items()):
            if task.status in ("queued", "uploading", "receiving"):
                task.cancel_requested = True
                task.status = "cancelled"
                task.finished_at = time.time()
                task.error = "Cancelled by user"
                self._cleanup_task_temp_files(task)
                cancelled_count += 1

        if self._current_upload_Subtask is not None and not self._current_upload_Subtask.done():
            self._current_upload_Subtask.cancel()

        return cancelled_count

    async def _process_upload_queue(self) -> None:
        """Sequentially upload queued staged files to Telegram in their reviewed queue order."""
        async with self._upload_queue_lock:
            while True:
                next_task: Optional[UploadItemTask] = None
                for item_id in self._upload_order:
                    candidate = self._upload_tasks.get(item_id)
                    if candidate is not None and candidate.status == "queued" and not candidate.cancel_requested:
                        next_task = candidate
                        break

                if next_task is None:
                    break

                self._current_upload_item_id = next_task.item_id
                self._current_upload_Subtask = asyncio.create_task(self._upload_single_task(next_task))
                try:
                    await self._current_upload_Subtask
                except asyncio.CancelledError:
                    next_task.status = "cancelled"
                    next_task.finished_at = time.time()
                    next_task.error = "Cancelled by user"
                    self._cleanup_task_temp_files(next_task)
                finally:
                    self._current_upload_Subtask = None
                    self._current_upload_item_id = None

    async def _upload_single_task(self, task: UploadItemTask) -> None:
        """Upload a single staged temporary file to Telegram and remove temporary files afterward."""
        if task.cancel_requested:
            task.status = "cancelled"
            task.finished_at = time.time()
            self._cleanup_task_temp_files(task)
            return

        task.status = "uploading"
        task.started_at = time.time()
        task.uploaded_size = 0
        last_tick_time = task.started_at
        last_tick_bytes = 0

        def _progress_callback(current: int, total: int) -> None:
            nonlocal last_tick_time, last_tick_bytes
            if task.cancel_requested:
                if self.client is not None and hasattr(self.client, "stop_transmission"):
                    self.client.stop_transmission()
                raise asyncio.CancelledError("Upload cancelled by user")

            now = time.time()
            task.uploaded_size = int(current)
            if total > 0:
                task.total_size = int(total)

            dt = now - last_tick_time
            if dt >= 0.25 or current == total:
                delta_bytes = max(0, current - last_tick_bytes)
                inst_speed = delta_bytes / dt if dt > 0 else 0.0
                if task.speed_bps <= 0:
                    task.speed_bps = inst_speed
                else:
                    task.speed_bps = 0.7 * inst_speed + 0.3 * task.speed_bps
                last_tick_time = now
                last_tick_bytes = current

                remaining_bytes = max(0, task.total_size - task.uploaded_size)
                if task.speed_bps > 1:
                    task.eta_seconds = int(round(remaining_bytes / task.speed_bps))
                else:
                    task.eta_seconds = None

        try:
            if self.client is None:
                raise RuntimeError("Telegram client is not connected.")

            target = self._resolve_target_chat_id(task.chat_id)
            numeric_cid = int(target) if isinstance(target, int) else (self.resolved_chat_id or 0)
            effective_custom_filename = normalize_filename_dots(
                task.custom_filename or task.original_filename
            )
            telegram_filename_60 = truncate_telegram_filename(effective_custom_filename, max_chars=60)
            resolved_caption = default_caption_for_filename(task.caption, effective_custom_filename)

            send_kwargs: dict[str, Any] = {
                "chat_id": target,
                "document": str(task.temp_file_path),
                "file_name": telegram_filename_60,
                "caption": resolved_caption,
                "progress": _progress_callback,
            }
            has_custom_thumb = False
            if task.thumb_file_path and task.thumb_file_path.is_file():
                send_kwargs["thumb"] = str(task.thumb_file_path)
                has_custom_thumb = True

            if int(task.topic_id) > 1:
                try:
                    params = inspect.signature(self.client.send_document).parameters
                except (TypeError, ValueError):
                    params = {}
                if "message_thread_id" in params:
                    send_kwargs["message_thread_id"] = int(task.topic_id)
                elif "topic_id" in params:
                    send_kwargs["topic_id"] = int(task.topic_id)
                else:
                    send_kwargs["reply_to_message_id"] = int(task.topic_id)

            sent_message = await self.client.send_document(**send_kwargs)
            if task.cancel_requested:
                task.status = "cancelled"
                task.finished_at = time.time()
                return

            task.uploaded_size = task.total_size
            task.eta_seconds = 0
            task.finished_at = time.time()
            task.status = "completed"

            if sent_message is not None:
                msg_id = int(getattr(sent_message, "id", 0) or 0)
                task.message_id = msg_id
                if has_custom_thumb and msg_id > 0 and task.thumb_file_path and task.thumb_file_path.is_file():
                    try:
                        shutil.copy2(
                            task.thumb_file_path,
                            self.thumbs_dir / f"{numeric_cid}_{msg_id}.jpg",
                        )
                    except OSError:
                        pass

                meta = extract_file_metadata_from_message(sent_message)
                if meta is not None:
                    meta["topic_id"] = int(task.topic_id)
                    meta["custom_filename"] = effective_custom_filename
                    meta["caption"] = resolved_caption
                    if has_custom_thumb:
                        meta["has_thumb"] = True
                    await self.db.upsert_file(chat_id=numeric_cid, **meta)
        except asyncio.CancelledError:
            task.finished_at = time.time()
            task.status = "cancelled"
            task.error = "Cancelled by user"
            raise
        except Exception as exc:
            if task.cancel_requested:
                task.finished_at = time.time()
                task.status = "cancelled"
                task.error = "Cancelled by user"
            else:
                task.finished_at = time.time()
                task.status = "failed"
                task.error = str(exc)
                logger.exception("Failed uploading %r to Telegram: %s", task.custom_filename, exc)
        finally:
            self._cleanup_task_temp_files(task)

    @staticmethod
    def _cleanup_task_temp_files(task: UploadItemTask) -> None:
        """Delete staged temporary upload and thumbnail files safely."""
        for path in (task.temp_file_path, task.thumb_file_path):
            if path is not None:
                try:
                    if path.exists():
                        path.unlink()
                except Exception as exc:
                    logger.warning("Failed to delete temporary file %s: %s", path, exc)

    def list_upload_tasks(self) -> list[dict[str, Any]]:
        """Return all tracked upload tasks ordered by newest batch and queue position."""
        items = [self._upload_tasks[item_id].to_dict() for item_id in self._upload_order if item_id in self._upload_tasks]
        return list(reversed(items))

    def clear_finished_upload_tasks(self) -> int:
        """Remove completed, failed, or cancelled upload entries from the activity list."""
        to_remove = [
            item_id
            for item_id, task in self._upload_tasks.items()
            if task.status in ("completed", "failed", "cancelled")
        ]
        for item_id in to_remove:
            self._upload_tasks.pop(item_id, None)
            if item_id in self._upload_order:
                self._upload_order.remove(item_id)
        return len(to_remove)
