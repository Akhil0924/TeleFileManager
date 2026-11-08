"""HTTP routes and streaming handlers for TeleUpload (`aiohttp`).

Implements:
- Session authentication (`/api/auth/login`, `/api/auth/logout`, `/api/auth/session`)
- Multi-group & channel management (`/api/chats`, `POST /api/chats`, `DELETE /api/chats/{chat_id}`)
- Forum topic folder CRUD (`/api/topics`, `/api/topics/{topic_id}`) scoped by `chat_id`
- File indexing, search, sorting, pagination, renaming, deletion (`/api/files`, `/api/files/{message_id}`)
- Cached Telegram media thumbnails (`/api/files/{message_id}/thumb`)
- Rich file preview endpoints (`/api/files/{message_id}/preview`, `/api/files/{message_id}/media-tracks`, `/api/files/{message_id}/stream-track`)
- Streaming multipart file upload to temporary disk files (`/api/uploads`) with per-task & cancel-all routes
- Public, no-cookie bearer URL downloads with HTTP byte-range and `?inline=1` preview streaming support:
  - `/d/{group_id}/{topic_id}/{unique_file_id}`
  - `/d/{group_id}/{topic_id}/{unique_file_id}/{filename}`
  - Legacy `/d/{message_id}/{token}`
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
import shutil
from typing import Any, Optional
import uuid

from aiohttp import MultipartReader, hdrs, web

from backend.config import AppConfig
from backend.db import DatabaseIndex
from backend.preview import build_structured_file_preview, probe_video_audio_tracks
from backend.security import (
    COOKIE_NAME,
    RangeNotSatisfiableError,
    compute_chunk_stream_plan,
    create_session_cookie_value,
    default_caption_for_filename,
    format_content_disposition,
    normalize_filename_dots,
    parse_and_verify_unique_file_id,
    parse_http_byte_range,
    verify_app_password,
    verify_file_bearer_token,
    verify_session_cookie_value,
)
from backend.telegram_service import TelegramService, UploadItemTask

logger = logging.getLogger("teleupload.routes")

MULTIPART_READ_CHUNK_SIZE = 64 * 1024  # 64 KiB bounded memory buffer per multipart read
TELEGRAM_CHUNK_SIZE = 1024 * 1024  # 1 MiB Hydrogram media chunk size
MAX_PREVIEW_DOWNLOAD_BYTES = 25 * 1024 * 1024  # 25 MiB cap for structured Office/Text preview


def _parse_optional_chat_id(request: web.Request, body: Optional[dict[str, Any]] = None) -> Optional[int]:
    raw = request.query.get("chat_id", "").strip()
    if not raw and body and "chat_id" in body and body["chat_id"] is not None:
        raw = str(body["chat_id"]).strip()
    if not raw or raw.lower() in ("null", "undefined", ""):
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _is_https_request(request: web.Request, config: AppConfig) -> bool:
    if config.cookie_secure is not None:
        return config.cookie_secure
    if request.secure:
        return True
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "")
    if forwarded_proto.split(",")[0].strip().lower() == "https":
        return True
    if config.public_base_url.lower().startswith("https://"):
        return True
    return False


def _resolve_base_url(request: web.Request, config: AppConfig) -> str:
    if config.public_base_url:
        return config.public_base_url.rstrip("/")
    proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip() or request.scheme
    host = request.headers.get("X-Forwarded-Host", "").split(",")[0].strip() or request.host
    return f"{proto}://{host}".rstrip("/")


def _enrich_file_urls(file_dict: dict[str, Any], base_url: str) -> dict[str, Any]:
    enriched = dict(file_dict)
    enriched["download_url"] = f"{base_url}{file_dict['download_path']}"
    return enriched


def _is_authenticated(request: web.Request, config: AppConfig) -> bool:
    token = request.cookies.get(COOKIE_NAME, "")
    return verify_session_cookie_value(token, config.session_secret)


@web.middleware
async def auth_middleware(request: web.Request, handler: Any) -> web.StreamResponse:
    path = request.path
    if path.startswith("/api/") and not path.startswith("/api/auth/") and path != "/api/health":
        config: AppConfig = request.app["config"]
        if not _is_authenticated(request, config):
            return web.json_response(
                {"error": "Authentication required. Please log in with your APP_PASSWORD."},
                status=401,
            )
    return await handler(request)


async def handle_health(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    return web.json_response(
        {
            "status": "ok",
            "telegram_connected": tg.is_connected,
            "is_syncing": tg.is_syncing,
        }
    )


async def handle_auth_session(request: web.Request) -> web.Response:
    config: AppConfig = request.app["config"]
    tg: TelegramService = request.app["telegram"]
    authenticated = _is_authenticated(request, config)
    payload: dict[str, Any] = {"authenticated": authenticated}
    if authenticated:
        payload.update(
            {
                "chat_title": tg.chat_title,
                "chat_username": tg.chat_username,
                "primary_chat_id": tg.resolved_chat_id or db_default_chat_id(request),
                "telegram_connected": tg.is_connected,
                "is_syncing": tg.is_syncing,
                "last_sync_at": tg.last_sync_at,
            }
        )
    return web.json_response(payload)


def db_default_chat_id(request: web.Request) -> int:
    db: DatabaseIndex = request.app["db"]
    return db.default_chat_id


async def handle_auth_login(request: web.Request) -> web.Response:
    config: AppConfig = request.app["config"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON request body."}, status=400)

    password = str(body.get("password", ""))
    if not verify_app_password(password, config.app_password):
        await asyncio.sleep(0.25)
        return web.json_response({"error": "Invalid password."}, status=401)

    cookie_val = create_session_cookie_value(
        session_secret=config.session_secret,
        ttl_seconds=config.session_ttl_seconds,
    )
    resp = web.json_response({"authenticated": True})
    resp.set_cookie(
        COOKIE_NAME,
        cookie_val,
        max_age=config.session_ttl_seconds,
        httponly=True,
        secure=_is_https_request(request, config),
        samesite="Lax",
        path="/",
    )
    return resp


async def handle_auth_logout(request: web.Request) -> web.Response:
    resp = web.json_response({"authenticated": False})
    resp.del_cookie(COOKIE_NAME, path="/")
    return resp


# =============================================================================
# Multi-Group & Channel Endpoints (`/api/chats`)
# =============================================================================
async def handle_list_chats(request: web.Request) -> web.Response:
    db: DatabaseIndex = request.app["db"]
    tg: TelegramService = request.app["telegram"]
    chats = await db.list_chats()
    if not chats and tg.resolved_chat_id:
        primary = await db.upsert_chat(
            chat_id=tg.resolved_chat_id,
            input_identifier=str(tg.config.tg_chat_id),
            title=tg.chat_title,
            username=tg.chat_username,
            chat_type="supergroup",
            is_forum=True,
            is_primary=True,
        )
        chats = [primary]
    return web.json_response(
        {
            "chats": chats,
            "primary_chat_id": tg.resolved_chat_id or db.default_chat_id,
        }
    )


async def handle_add_chat(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body."}, status=400)

    chat_identifier = str(body.get("chat_id", "") or body.get("identifier", "")).strip()
    if not chat_identifier:
        return web.json_response(
            {"error": "Please provide a Telegram group/channel ID (e.g. -1001234567890) or @username."},
            status=400,
        )

    try:
        chat_record = await tg.add_chat_by_identifier(chat_identifier)
        chats = await request.app["db"].list_chats()
        return web.json_response({"chat": chat_record, "chats": chats}, status=201)
    except Exception as exc:
        logger.exception("Failed adding Telegram chat %r: %s", chat_identifier, exc)
        return web.json_response(
            {"error": f"Could not access Telegram chat {chat_identifier!r}: {exc}"},
            status=400,
        )


async def handle_delete_chat(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        chat_id = int(request.match_info["chat_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid chat_id."}, status=400)

    try:
        deleted = await tg.remove_chat(chat_id)
        chats = await request.app["db"].list_chats()
        return web.json_response({"deleted": deleted, "chat_id": chat_id, "chats": chats})
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    except Exception as exc:
        logger.exception("Failed to remove chat %s: %s", chat_id, exc)
        return web.json_response({"error": str(exc)}, status=500)


async def handle_status(request: web.Request) -> web.Response:
    db: DatabaseIndex = request.app["db"]
    tg: TelegramService = request.app["telegram"]
    chat_id = _parse_optional_chat_id(request)
    stats = await db.get_global_stats(chat_id=chat_id)
    return web.json_response(
        {
            "chat_title": tg.chat_title,
            "chat_username": tg.chat_username,
            "telegram_connected": tg.is_connected,
            "is_syncing": tg.is_syncing,
            "last_sync_at": tg.last_sync_at,
            "sync_error": tg.sync_error,
            "stats": stats,
        }
    )


async def handle_trigger_sync(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    body: Optional[dict[str, Any]] = None
    try:
        if request.can_read_body:
            body = await request.json()
    except Exception:
        body = None
    chat_id = _parse_optional_chat_id(request, body)
    if not tg.is_syncing:
        asyncio.create_task(tg.sync_history(chat_id=chat_id))
    return web.json_response(
        {
            "status": "sync_started",
            "is_syncing": True,
        }
    )


async def handle_list_topics(request: web.Request) -> web.Response:
    db: DatabaseIndex = request.app["db"]
    tg: TelegramService = request.app["telegram"]
    chat_id = _parse_optional_chat_id(request)
    topics = await db.list_topics(chat_id=chat_id)
    stats = await db.get_global_stats(chat_id=chat_id)
    chat_meta = await db.get_chat(chat_id or db.default_chat_id)
    return web.json_response(
        {
            "topics": topics,
            "stats": stats,
            "chat": chat_meta,
            "is_syncing": tg.is_syncing,
            "chat_title": chat_meta["title"] if chat_meta else tg.chat_title,
        }
    )


async def handle_create_topic(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body."}, status=400)

    chat_id = _parse_optional_chat_id(request, body)
    title = str(body.get("title", "")).strip()
    if not title:
        return web.json_response({"error": "Folder name is required."}, status=400)
    if len(title) > 128:
        return web.json_response({"error": "Folder name must be 128 characters or fewer."}, status=400)

    icon_color = body.get("icon_color")
    try:
        topic = await tg.create_topic(title=title, icon_color=icon_color, chat_id=chat_id)
        return web.json_response({"topic": topic}, status=201)
    except Exception as exc:
        logger.exception("Failed to create Telegram forum topic: %s", exc)
        return web.json_response({"error": f"Failed to create folder on Telegram: {exc}"}, status=500)


async def handle_rename_topic(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        topic_id = int(request.match_info["topic_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid topic_id."}, status=400)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body."}, status=400)

    chat_id = _parse_optional_chat_id(request, body)
    title = str(body.get("title", "")).strip()
    if not title:
        return web.json_response({"error": "New folder name is required."}, status=400)
    if len(title) > 128:
        return web.json_response({"error": "Folder name must be 128 characters or fewer."}, status=400)

    try:
        topic = await tg.rename_topic(topic_id=topic_id, new_title=title, chat_id=chat_id)
        return web.json_response({"topic": topic})
    except Exception as exc:
        logger.exception("Failed to rename Telegram forum topic %s: %s", topic_id, exc)
        return web.json_response({"error": f"Failed to rename folder on Telegram: {exc}"}, status=500)


async def handle_delete_topic(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        topic_id = int(request.match_info["topic_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid topic_id."}, status=400)

    if topic_id == 1:
        return web.json_response({"error": "The General folder (topic #1) cannot be deleted."}, status=400)

    chat_id = _parse_optional_chat_id(request)
    try:
        deleted = await tg.delete_topic(topic_id=topic_id, chat_id=chat_id)
        return web.json_response({"deleted": deleted, "topic_id": topic_id})
    except Exception as exc:
        logger.exception("Failed to delete Telegram forum topic %s: %s", topic_id, exc)
        return web.json_response({"error": f"Failed to delete folder on Telegram: {exc}"}, status=500)


async def handle_list_files(request: web.Request) -> web.Response:
    config: AppConfig = request.app["config"]
    db: DatabaseIndex = request.app["db"]

    chat_id = _parse_optional_chat_id(request)
    raw_topic = request.query.get("topic_id", "").strip()
    topic_id: Optional[int] = None
    if raw_topic and raw_topic.lower() not in ("all", "null", "undefined"):
        try:
            topic_id = int(raw_topic)
        except ValueError:
            return web.json_response({"error": "Invalid topic_id query parameter."}, status=400)

    search = request.query.get("search", "").strip()
    file_kind = request.query.get("file_kind", "").strip()
    sort_by = request.query.get("sort_by", "date").strip()
    sort_dir = request.query.get("sort_dir", "desc").strip()

    try:
        limit = int(request.query.get("limit", "40"))
        offset = int(request.query.get("offset", "0"))
    except ValueError:
        return web.json_response({"error": "limit and offset must be integers."}, status=400)

    result = await db.list_files(
        chat_id=chat_id,
        topic_id=topic_id,
        search=search,
        file_kind=file_kind,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    base_url = _resolve_base_url(request, config)
    result["items"] = [_enrich_file_urls(item, base_url) for item in result["items"]]
    return web.json_response(result)


async def handle_file_thumbnail(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        message_id = int(request.match_info["message_id"])
    except (KeyError, ValueError):
        raise web.HTTPNotFound()

    chat_id = _parse_optional_chat_id(request)
    thumb_bytes = await tg.get_message_thumbnail_bytes(message_id, chat_id=chat_id)
    if not thumb_bytes:
        raise web.HTTPNotFound()

    etag = f'"{hashlib.md5(thumb_bytes).hexdigest()}"'
    if request.headers.get(hdrs.IF_NONE_MATCH) == etag:
        return web.Response(status=304)

    return web.Response(
        body=thumb_bytes,
        content_type="image/jpeg",
        headers={
            hdrs.ETAG: etag,
            hdrs.CACHE_CONTROL: "private, max-age=86400, immutable",
        },
    )


async def handle_file_structured_preview(request: web.Request) -> web.Response:
    """Download up to 25 MiB of a document/spreadsheet/presentation/text file from Telegram
    and return a structured JSON preview (`spreadsheet`, `word`, `presentation`, or `text`).
    """
    db: DatabaseIndex = request.app["db"]
    tg: TelegramService = request.app["telegram"]
    try:
        message_id = int(request.match_info["message_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid message_id."}, status=400)

    chat_id = _parse_optional_chat_id(request)
    indexed_file = await db.get_file(message_id, chat_id=chat_id)
    if indexed_file is None:
        return web.json_response({"error": "File not found in index."}, status=404)

    file_size = int(indexed_file["size"])
    if file_size > MAX_PREVIEW_DOWNLOAD_BYTES:
        return web.json_response(
            {
                "error": (
                    f"File is {file_size // (1024 * 1024)} MB, which exceeds the 25 MB structured preview limit. "
                    "Use the direct download button to view locally."
                )
            },
            status=413,
        )

    target_cid = int(indexed_file.get("chat_id") or chat_id or 0)
    live_msg = await tg.get_live_message(message_id, chat_id=target_cid)
    if live_msg is None:
        return web.json_response({"error": "File message is no longer available on Telegram."}, status=404)

    byte_range = parse_http_byte_range(None, max(1, file_size))
    plan = compute_chunk_stream_plan(byte_range, chunk_size=TELEGRAM_CHUNK_SIZE)
    buffer = bytearray()
    async for chunk in tg.iter_media_byte_range(live_msg, plan):
        buffer.extend(chunk)
        if len(buffer) > MAX_PREVIEW_DOWNLOAD_BYTES:
            break

    try:
        preview_data = await asyncio.to_thread(
            build_structured_file_preview,
            bytes(buffer),
            indexed_file["display_filename"],
            indexed_file["mime_type"],
        )
        return web.json_response(preview_data)
    except Exception as exc:
        logger.exception("Failed building structured preview for message %s: %s", message_id, exc)
        return web.json_response({"error": f"Could not parse file preview: {exc}"}, status=422)


async def handle_file_media_tracks(request: web.Request) -> web.Response:
    """Return embedded audio track metadata for a video file using `ffprobe` when available."""
    config: AppConfig = request.app["config"]
    db: DatabaseIndex = request.app["db"]
    try:
        message_id = int(request.match_info["message_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid message_id."}, status=400)

    chat_id = _parse_optional_chat_id(request)
    indexed_file = await db.get_file(message_id, chat_id=chat_id)
    if indexed_file is None:
        return web.json_response({"error": "File not found."}, status=404)

    local_url = f"http://127.0.0.1:{config.port}{indexed_file['download_path']}?inline=1"
    tracks = await probe_video_audio_tracks(local_url)
    return web.json_response(
        {
            "tracks": tracks,
            "ffmpeg_available": bool(shutil.which("ffmpeg")),
        }
    )


async def handle_file_stream_audio_track(request: web.Request) -> web.StreamResponse:
    """Remux a video file on the fly with the user-selected audio track (`?track=0,1,...`)
    into fragmented MP4 (`video: copy`, `audio: aac`) so browsers can switch audio tracks
    even on MKV or multi-audio MP4 files.
    """
    config: AppConfig = request.app["config"]
    db: DatabaseIndex = request.app["db"]
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return web.json_response(
            {"error": "ffmpeg is not installed on the server for server-side audio track remuxing."},
            status=501,
        )

    try:
        message_id = int(request.match_info["message_id"])
        track_idx = max(0, int(request.query.get("track", "0")))
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid message_id or track parameter."}, status=400)

    chat_id = _parse_optional_chat_id(request)
    indexed_file = await db.get_file(message_id, chat_id=chat_id)
    if indexed_file is None:
        raise web.HTTPNotFound()

    local_url = f"http://127.0.0.1:{config.port}{indexed_file['download_path']}?inline=1"
    response = web.StreamResponse(
        status=200,
        headers={
            hdrs.CONTENT_TYPE: "video/mp4",
            "Cache-Control": "no-store",
        },
    )
    await response.prepare(request)

    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin,
        "-nostdin",
        "-loglevel",
        "error",
        "-i",
        local_url,
        "-map",
        "0:v:0",
        "-map",
        f"0:a:{track_idx}",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-ac",
        "2",
        "-f",
        "mp4",
        "-movflags",
        "frag_keyframe+empty_moov+default_base_moof",
        "pipe:1",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(65536)
            if not chunk:
                break
            await response.write(chunk)
        await response.write_eof()
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass
    return response


async def handle_rename_file(request: web.Request) -> web.Response:
    config: AppConfig = request.app["config"]
    db: DatabaseIndex = request.app["db"]

    try:
        message_id = int(request.match_info["message_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid message_id."}, status=400)

    try:
        body = await request.json()
    except Exception:
        return web.json_response({"error": "Invalid JSON body."}, status=400)

    chat_id = _parse_optional_chat_id(request, body)
    custom_filename = body.get("custom_filename")
    if custom_filename is not None:
        custom_filename = normalize_filename_dots(str(custom_filename))
        if not custom_filename:
            return web.json_response({"error": "Filename cannot be empty."}, status=400)
        if len(custom_filename) > 255:
            return web.json_response({"error": "Filename must be 255 characters or fewer."}, status=400)

    updated = await db.rename_file(
        message_id=message_id,
        custom_filename=custom_filename,
        chat_id=chat_id,
    )
    if updated is None:
        return web.json_response({"error": "File not found in index."}, status=404)

    base_url = _resolve_base_url(request, config)
    return web.json_response({"file": _enrich_file_urls(updated, base_url)})


async def handle_delete_file(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    try:
        message_id = int(request.match_info["message_id"])
    except (KeyError, ValueError):
        return web.json_response({"error": "Invalid message_id."}, status=400)

    chat_id = _parse_optional_chat_id(request)
    try:
        deleted = await tg.delete_file_message(message_id=message_id, chat_id=chat_id)
        return web.json_response({"deleted": deleted, "message_id": message_id})
    except Exception as exc:
        logger.exception("Failed to delete Telegram message %s: %s", message_id, exc)
        return web.json_response({"error": f"Failed to delete file from Telegram: {exc}"}, status=500)


async def handle_upload_files(request: web.Request) -> web.Response:
    config: AppConfig = request.app["config"]
    tg: TelegramService = request.app["telegram"]

    if not request.content_type.startswith("multipart/"):
        return web.json_response(
            {"error": "Expected multipart/form-data upload request."},
            status=400,
        )

    reader: MultipartReader = await request.multipart()
    batch_id = uuid.uuid4().hex[:10]
    topic_id = 1
    batch_chat_id: Optional[int] = _parse_optional_chat_id(request)
    metadata_items: list[dict[str, Any]] = []
    staged_files: dict[int, Path] = {}
    staged_original_names: dict[int, str] = {}
    staged_sizes: dict[int, int] = {}
    staged_thumbs: dict[int, Path] = {}
    created_temp_paths: list[Path] = []

    config.temp_upload_dir.mkdir(parents=True, exist_ok=True)

    try:
        while True:
            part = await reader.next()
            if part is None:
                break

            field_name = part.name or ""

            if field_name == "metadata":
                raw_meta = await part.read(decode=True)
                meta_obj = json.loads(raw_meta.decode("utf-8"))
                topic_id = int(meta_obj.get("topic_id", 1) or 1)
                if meta_obj.get("chat_id") is not None:
                    try:
                        batch_chat_id = int(meta_obj["chat_id"])
                    except (TypeError, ValueError):
                        pass
                metadata_items = list(meta_obj.get("items", []))
                continue

            if field_name.startswith("file_") or field_name.startswith("thumb_"):
                is_thumb = field_name.startswith("thumb_")
                prefix = "thumb_" if is_thumb else "file_"
                try:
                    idx = int(field_name[len(prefix) :])
                except ValueError:
                    continue

                orig_filename = Path(part.filename or f"{field_name}.bin").name
                suffix = ".jpg" if is_thumb else (Path(orig_filename).suffix or ".bin")
                temp_path = config.temp_upload_dir / f"stage_{batch_id}_{field_name}_{uuid.uuid4().hex[:8]}{suffix}"
                created_temp_paths.append(temp_path)

                bytes_written = 0
                with open(temp_path, "wb") as f_out:
                    while True:
                        chunk = await part.read_chunk(MULTIPART_READ_CHUNK_SIZE)
                        if not chunk:
                            break
                        bytes_written += len(chunk)
                        if bytes_written > config.max_upload_size_bytes:
                            raise ValueError(
                                f"File {orig_filename!r} exceeds maximum allowed upload size."
                            )
                        await asyncio.to_thread(f_out.write, chunk)

                if is_thumb:
                    if bytes_written > 0:
                        staged_thumbs[idx] = temp_path
                else:
                    staged_files[idx] = temp_path
                    staged_original_names[idx] = orig_filename
                    staged_sizes[idx] = bytes_written
            else:
                while await part.read_chunk(MULTIPART_READ_CHUNK_SIZE):
                    pass

        if not staged_files:
            return web.json_response({"error": "No files were received in the upload request."}, status=400)

        ordered_indices = sorted(staged_files.keys())
        tasks: list[UploadItemTask] = []

        for pos, idx in enumerate(ordered_indices, start=1):
            meta = metadata_items[idx] if idx < len(metadata_items) else {}
            orig_name = staged_original_names.get(idx, f"file.{idx}")
            custom_name = normalize_filename_dots(str(meta.get("custom_filename", "")).strip() or orig_name)
            raw_caption = str(meta.get("caption", "")).strip()
            resolved_caption = default_caption_for_filename(raw_caption, custom_name)
            item_topic_id = int(meta.get("topic_id", topic_id) or topic_id)
            queue_pos = int(meta.get("queue_position", pos) or pos)

            task = tg.create_upload_task_entry(
                batch_id=batch_id,
                queue_position=queue_pos,
                chat_id=batch_chat_id,
                topic_id=item_topic_id,
                original_filename=orig_name,
                custom_filename=custom_name,
                caption=resolved_caption,
                total_size=staged_sizes.get(idx, 0),
                temp_file_path=staged_files[idx],
                thumb_file_path=staged_thumbs.get(idx),
            )
            tasks.append(task)

        tasks.sort(key=lambda t: t.queue_position)
        tg.enqueue_staged_batch(tasks)

        return web.json_response(
            {
                "batch_id": batch_id,
                "queued_count": len(tasks),
                "tasks": [t.to_dict() for t in tasks],
            },
            status=202,
        )
    except Exception as exc:
        for path in created_temp_paths:
            try:
                if path.exists():
                    path.unlink()
            except Exception:
                pass
        logger.exception("Multipart upload staging failed: %s", exc)
        return web.json_response({"error": str(exc)}, status=400)


async def handle_list_uploads(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    return web.json_response({"tasks": tg.list_upload_tasks()})


async def handle_cancel_single_upload(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    item_id = request.match_info.get("item_id", "").strip()
    if not item_id:
        return web.json_response({"error": "Missing item_id"}, status=400)
    cancelled = await tg.cancel_upload_task(item_id)
    return web.json_response({"cancelled": cancelled, "item_id": item_id, "tasks": tg.list_upload_tasks()})


async def handle_cancel_all_uploads(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    cancelled_count = await tg.cancel_all_uploads()
    return web.json_response({"cancelled_count": cancelled_count, "tasks": tg.list_upload_tasks()})


async def handle_clear_uploads(request: web.Request) -> web.Response:
    tg: TelegramService = request.app["telegram"]
    cleared = tg.clear_finished_upload_tasks()
    return web.json_response({"cleared": cleared, "tasks": tg.list_upload_tasks()})


async def handle_public_download(request: web.Request) -> web.StreamResponse:
    """Public, no-cookie bearer download & inline preview endpoint with full HTTP byte-range support.

    Supports:
    - `/d/{group_id}/{topic_id}/{unique_file_id}`
    - `/d/{group_id}/{topic_id}/{unique_file_id}/{filename}`
    - `?inline=1` query parameter for in-browser PDF, Video, Audio, and Image preview streaming
    """
    config: AppConfig = request.app["config"]
    db: DatabaseIndex = request.app["db"]
    tg: TelegramService = request.app["telegram"]

    message_id: Optional[int] = None
    unique_file_id = request.match_info.get("unique_file_id", "")
    group_segment = request.match_info.get("group_id", "")

    if unique_file_id:
        message_id = parse_and_verify_unique_file_id(config.session_secret, unique_file_id)
        if message_id is None:
            raise web.HTTPNotFound(text="Not Found")
    else:
        try:
            message_id = int(request.match_info["message_id"])
        except (KeyError, ValueError):
            raise web.HTTPNotFound(text="Not Found")
        provided_token = request.match_info.get("token", "")
        if not verify_file_bearer_token(config.session_secret, message_id, provided_token):
            raise web.HTTPNotFound(text="Not Found")

    indexed_file = await db.get_file(message_id, group_segment=group_segment)
    target_chat_id = int(indexed_file["chat_id"]) if indexed_file and indexed_file.get("chat_id") else None
    live_message = await tg.get_live_message(message_id, chat_id=target_chat_id)
    if live_message is None and indexed_file is None:
        raise web.HTTPNotFound(text="File not found")

    indexed_file = await db.get_file(message_id, chat_id=target_chat_id, group_segment=group_segment) or indexed_file
    if indexed_file is None or live_message is None:
        raise web.HTTPNotFound(text="File no longer available on Telegram")

    total_size = int(indexed_file["size"])
    display_filename = indexed_file["display_filename"]
    mime_type = indexed_file["mime_type"] or "application/octet-stream"

    range_header = request.headers.get(hdrs.RANGE)
    try:
        byte_range = parse_http_byte_range(range_header, total_size)
    except RangeNotSatisfiableError as exc:
        return web.Response(
            status=416,
            headers={
                hdrs.CONTENT_RANGE: f"bytes */{exc.total_size}",
                hdrs.ACCEPT_RANGES: "bytes",
            },
            text="416 Range Not Satisfiable",
        )

    is_inline = request.query.get("inline", "").strip() in ("1", "true", "yes")
    disposition_type = "inline" if is_inline else "attachment"

    headers: dict[str, str] = {
        hdrs.ACCEPT_RANGES: "bytes",
        hdrs.CONTENT_TYPE: mime_type,
        hdrs.CONTENT_LENGTH: str(byte_range.content_length),
        hdrs.CONTENT_DISPOSITION: format_content_disposition(display_filename, disposition_type),
        "Cache-Control": "private, max-age=3600",
    }
    if not is_inline:
        headers["X-Content-Type-Options"] = "nosniff"

    status_code = 200
    if byte_range.is_partial:
        status_code = 206
        headers[hdrs.CONTENT_RANGE] = byte_range.content_range_header

    response = web.StreamResponse(status=status_code, headers=headers)
    await response.prepare(request)

    if request.method == hdrs.METH_HEAD or byte_range.content_length == 0:
        await response.write_eof()
        return response

    plan = compute_chunk_stream_plan(byte_range, chunk_size=TELEGRAM_CHUNK_SIZE)
    try:
        async for chunk in tg.iter_media_byte_range(live_message, plan):
            await response.write(chunk)
        await response.write_eof()
    except (ConnectionResetError, asyncio.CancelledError):
        logger.debug("Client disconnected during streaming download of message %s", message_id)
    except Exception as exc:
        logger.exception("Error while streaming message %s from Telegram: %s", message_id, exc)

    return response


def setup_routes(app: web.Application) -> None:
    """Register all API, public download, and optional static SPA routes."""
    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/api/auth/session", handle_auth_session)
    app.router.add_post("/api/auth/login", handle_auth_login)
    app.router.add_post("/api/auth/logout", handle_auth_logout)

    app.router.add_get("/api/chats", handle_list_chats)
    app.router.add_post("/api/chats", handle_add_chat)
    app.router.add_delete("/api/chats/{chat_id}", handle_delete_chat)

    app.router.add_get("/api/status", handle_status)
    app.router.add_post("/api/sync", handle_trigger_sync)

    app.router.add_get("/api/topics", handle_list_topics)
    app.router.add_post("/api/topics", handle_create_topic)
    app.router.add_patch("/api/topics/{topic_id}", handle_rename_topic)
    app.router.add_delete("/api/topics/{topic_id}", handle_delete_topic)

    app.router.add_get("/api/files", handle_list_files)
    app.router.add_get("/api/files/{message_id}/thumb", handle_file_thumbnail)
    app.router.add_get("/api/files/{message_id}/preview", handle_file_structured_preview)
    app.router.add_get("/api/files/{message_id}/media-tracks", handle_file_media_tracks)
    app.router.add_get("/api/files/{message_id}/stream-track", handle_file_stream_audio_track)
    app.router.add_patch("/api/files/{message_id}", handle_rename_file)
    app.router.add_delete("/api/files/{message_id}", handle_delete_file)

    app.router.add_post("/api/uploads", handle_upload_files)
    app.router.add_get("/api/uploads", handle_list_uploads)
    app.router.add_post("/api/uploads/cancel-all", handle_cancel_all_uploads)
    app.router.add_delete("/api/uploads/completed", handle_clear_uploads)
    app.router.add_delete("/api/uploads/{item_id}", handle_cancel_single_upload)

    # Public bearer download routes: /d/{group_id}/{topic_id}/{unique_file_id}
    app.router.add_get("/d/{group_id}/{topic_id}/{unique_file_id}", handle_public_download)
    app.router.add_get("/d/{group_id}/{topic_id}/{unique_file_id}/{filename}", handle_public_download)
    app.router.add_get("/d/{message_id}/{token}", handle_public_download)

    config: AppConfig = app["config"]
    static_dir = config.static_dir
    if static_dir.is_dir() and (static_dir / "index.html").is_file():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.router.add_static("/assets", path=str(assets_dir), show_index=False)

        async def _serve_spa(request: web.Request) -> web.FileResponse:
            req_path = request.match_info.get("tail", "").lstrip("/")
            if req_path:
                candidate = (static_dir / req_path).resolve()
                if candidate.is_file() and str(candidate).startswith(str(static_dir.resolve())):
                    return web.FileResponse(candidate)
            return web.FileResponse(static_dir / "index.html")

        app.router.add_get("/", _serve_spa)
        app.router.add_get("/{tail:(?!api/|d/).*}", _serve_spa)
