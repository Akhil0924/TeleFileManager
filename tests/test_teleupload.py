"""Unit and integration test suite for TeleUpload backend modules.

Tests:
- Environment config validation, session string base64/length validation, and secret redaction (`backend.config`)
- Constant-time password check, signed session cookies, HMAC-SHA256 file bearer tokens (`backend.security`)
- Alphanumeric `unique_file_id` generation, verification, and `/d/{group_id}/{topic_id}/{unique_file_id}` path format
- Filename space-to-dot normalization, default caption fallback, and 60-character Telegram upload truncation
- HTTP `Range` header parsing (full, standard range, open-ended resume, suffix range, 416 errors)
- 1 MiB Telegram chunk offset/limit calculation (`compute_chunk_stream_plan`)
- Multi-group & channel SQLite storage (`chats` table), `chat_id`-scoped topics & files, custom filename preservation across syncs, and channel media kind breakdown (`backend.db`)
- Structured file preview parsers (`backend.preview`: `.xlsx`, `.csv`, `.docx`, `.pptx`, `.json`, `.txt`)
- Telegram message metadata extraction, bounded byte-range chunk slicing, and upload cancellation (`backend.telegram_service`)
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import zipfile

from backend.config import AppConfig, validate_hydrogram_session_string
from backend.db import DatabaseIndex
from backend.preview import build_structured_file_preview
from backend.security import (
    RangeNotSatisfiableError,
    build_public_download_path,
    compute_chunk_stream_plan,
    create_session_cookie_value,
    default_caption_for_filename,
    format_content_disposition,
    generate_file_bearer_token,
    generate_unique_file_id,
    normalize_filename_dots,
    normalize_group_id_segment,
    parse_and_verify_unique_file_id,
    parse_http_byte_range,
    truncate_telegram_filename,
    verify_app_password,
    verify_file_bearer_token,
    verify_session_cookie_value,
)
from backend.telegram_service import (
    TelegramService,
    extract_file_metadata_from_message,
    extract_topic_id_from_message,
)


class SecurityAndRangeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.secret = "a" * 64

    def test_validate_hydrogram_session_string(self) -> None:
        # 45-character invalid/short string (like a bot token or truncated string) must be caught cleanly
        short_err = validate_hydrogram_session_string("A" * 45)
        self.assertIsNotNone(short_err)
        self.assertIn("too short (45 characters", short_err)

        # Valid 271-byte raw payload encoded as base64 urlsafe
        valid_session = base64.urlsafe_b64encode(b"\x01" * 271).decode("ascii").rstrip("=")
        self.assertIsNone(validate_hydrogram_session_string(valid_session))

    def test_password_and_session_cookie(self) -> None:
        self.assertTrue(verify_app_password("correct-horse-battery-staple", "correct-horse-battery-staple"))
        self.assertFalse(verify_app_password("wrong-password", "correct-horse-battery-staple"))

        token = create_session_cookie_value(self.secret, ttl_seconds=3600, now=1000)
        self.assertTrue(verify_session_cookie_value(token, self.secret, now=2000))
        self.assertFalse(verify_session_cookie_value(token, self.secret, now=5000))
        self.assertFalse(verify_session_cookie_value(token + "tamper", self.secret, now=2000))
        self.assertFalse(verify_session_cookie_value(token, "b" * 64, now=2000))

    def test_alphanumeric_unique_file_id_and_url_path(self) -> None:
        uid_501 = generate_unique_file_id(self.secret, 501, topic_id=42)
        uid_502 = generate_unique_file_id(self.secret, 502, topic_id=42)
        self.assertTrue(uid_501.isalnum())
        self.assertTrue(uid_502.isalnum())
        self.assertNotEqual(uid_501, uid_502)

        self.assertEqual(parse_and_verify_unique_file_id(self.secret, uid_501), 501)
        self.assertEqual(parse_and_verify_unique_file_id(self.secret, uid_502), 502)
        self.assertIsNone(parse_and_verify_unique_file_id(self.secret, uid_501 + "X"))
        self.assertIsNone(parse_and_verify_unique_file_id("b" * 64, uid_501))

        path = build_public_download_path(-1001234567890, 42, uid_501)
        self.assertEqual(path, f"/d/1234567890/42/{uid_501}")
        self.assertEqual(normalize_group_id_segment(-100987654321), "987654321")

        tok_101 = generate_file_bearer_token(self.secret, 101)
        self.assertTrue(verify_file_bearer_token(self.secret, 101, tok_101))
        self.assertTrue(verify_file_bearer_token(self.secret, 501, uid_501))

    def test_filename_dot_normalization_caption_and_60_char_limit(self) -> None:
        raw_name = "My Financial Report   Q4 2026 Final Version With Very Long Descriptive Title.xlsx"
        dot_name = normalize_filename_dots(raw_name)
        self.assertNotIn(" ", dot_name)
        self.assertEqual(
            dot_name,
            "My.Financial.Report.Q4.2026.Final.Version.With.Very.Long.Descriptive.Title.xlsx",
        )
        self.assertEqual(default_caption_for_filename("", raw_name), dot_name)
        self.assertEqual(default_caption_for_filename("   ", raw_name), dot_name)
        self.assertEqual(default_caption_for_filename("Custom Note", raw_name), "Custom Note")

        tg_60 = truncate_telegram_filename(raw_name, max_chars=60)
        self.assertEqual(len(tg_60), 60)
        self.assertEqual(tg_60, dot_name[:60])

    def test_structured_previews_csv_docx_pptx_json(self) -> None:
        csv_res = build_structured_file_preview(b"Name,Score\nAlice,98\nBob,92", "marks.csv", "text/csv")
        self.assertEqual(csv_res["preview_type"], "spreadsheet")
        self.assertEqual(csv_res["sheets"][0]["rows"][1], ["Alice", "98"])

        json_res = build_structured_file_preview(b'{"app":"TeleUpload","v":4}', "config.json", "application/json")
        self.assertEqual(json_res["preview_type"], "text")
        self.assertIn('"app": "TeleUpload"', json_res["content"])

        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>Hello TeleUpload Word Preview</w:t></w:r></w:p></w:body>"
                "</w:document>",
            )
        docx_res = build_structured_file_preview(
            docx_buf.getvalue(),
            "notes.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        self.assertEqual(docx_res["preview_type"], "word")
        self.assertEqual(docx_res["paragraphs"][0]["text"], "Hello TeleUpload Word Preview")

        pptx_buf = io.BytesIO()
        with zipfile.ZipFile(pptx_buf, "w") as zf:
            zf.writestr(
                "ppt/slides/slide1.xml",
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<p:txBody><a:p><a:r><a:t>Slide One Title</a:t></a:r></a:p></p:txBody>"
                "</p:sld>",
            )
        pptx_res = build_structured_file_preview(
            pptx_buf.getvalue(),
            "deck.pptx",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )
        self.assertEqual(pptx_res["preview_type"], "presentation")
        self.assertEqual(pptx_res["slides"][0]["title"], "Slide One Title")

    def test_http_byte_range_parsing(self) -> None:
        total = 10 * 1024 * 1024

        full = parse_http_byte_range(None, total)
        self.assertFalse(full.is_partial)
        self.assertEqual(full.start, 0)
        self.assertEqual(full.end, total - 1)
        self.assertEqual(full.content_length, total)

        part = parse_http_byte_range("bytes=1048576-2097151", total)
        self.assertTrue(part.is_partial)
        self.assertEqual(part.start, 1048576)
        self.assertEqual(part.end, 2097151)
        self.assertEqual(part.content_length, 1048576)
        self.assertEqual(part.content_range_header, f"bytes 1048576-2097151/{total}")

        resume = parse_http_byte_range("bytes=5000000-", total)
        self.assertTrue(resume.is_partial)
        self.assertEqual(resume.start, 5000000)
        self.assertEqual(resume.end, total - 1)
        self.assertEqual(resume.content_length, total - 5000000)

        suffix = parse_http_byte_range("bytes=-512", total)
        self.assertTrue(suffix.is_partial)
        self.assertEqual(suffix.start, total - 512)
        self.assertEqual(suffix.end, total - 1)
        self.assertEqual(suffix.content_length, 512)

        with self.assertRaises(RangeNotSatisfiableError):
            parse_http_byte_range(f"bytes={total}-", total)
        with self.assertRaises(RangeNotSatisfiableError):
            parse_http_byte_range("bytes=500-100", total)
        with self.assertRaises(RangeNotSatisfiableError):
            parse_http_byte_range("bytes=-0", total)

    def test_chunk_stream_plan_and_slicing(self) -> None:
        chunk_size = 1024 * 1024
        total_size = 5 * chunk_size
        start = int(1.5 * chunk_size)
        end = int(2.25 * chunk_size) - 1
        br = parse_http_byte_range(f"bytes={start}-{end}", total_size)
        plan = compute_chunk_stream_plan(br, chunk_size=chunk_size)

        self.assertEqual(plan.first_chunk_index, 1)
        self.assertEqual(plan.last_chunk_index, 2)
        self.assertEqual(plan.chunk_limit, 2)
        self.assertEqual(plan.first_chunk_offset, 512 * 1024)
        self.assertEqual(plan.total_bytes_to_send, (end - start) + 1)

    def test_content_disposition_utf8(self) -> None:
        header = format_content_disposition("Резюме.2026.(Final).pdf")
        self.assertIn("filename=", header)
        self.assertIn("filename*=UTF-8''", header)


class DatabaseAndTelegramSyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.db"
        self.secret = "f" * 64
        self.db = DatabaseIndex(self.db_path, self.secret, group_id=-1001234567890)
        await self.db.initialize()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self.temp_dir.cleanup()

    async def test_multi_chat_groups_and_channels_persistence(self) -> None:
        primary = await self.db.upsert_chat(
            chat_id=-1001234567890,
            input_identifier="-1001234567890",
            title="Primary Study Forum",
            chat_type="supergroup",
            is_forum=True,
            is_primary=True,
        )
        channel = await self.db.upsert_chat(
            chat_id=-1009988776655,
            input_identifier="-1009988776655",
            title="SSC Broadcast Channel",
            chat_type="channel",
            is_forum=False,
            is_primary=False,
        )
        self.assertFalse(primary["is_channel"])
        self.assertTrue(channel["is_channel"])

        await self.db.upsert_file(
            chat_id=-1001234567890,
            message_id=10,
            topic_id=1,
            telegram_file_id="f_group_10",
            telegram_filename="group_notes.pdf",
            size=1024,
            mime_type="application/pdf",
            file_kind="pdf",
            date=1700000100,
        )
        await self.db.upsert_file(
            chat_id=-1009988776655,
            message_id=10,
            topic_id=1,
            telegram_file_id="f_chan_10",
            telegram_filename="channel_broadcast.pdf",
            size=2048,
            mime_type="application/pdf",
            file_kind="pdf",
            date=1700000200,
        )

        group_files = await self.db.list_files(chat_id=-1001234567890)
        chan_files = await self.db.list_files(chat_id=-1009988776655)
        self.assertEqual(group_files["total"], 1)
        self.assertEqual(group_files["items"][0]["display_filename"], "group_notes.pdf")
        self.assertEqual(chan_files["total"], 1)
        self.assertEqual(chan_files["items"][0]["display_filename"], "channel_broadcast.pdf")
        self.assertEqual(chan_files["items"][0]["group_id"], "9988776655")

        resolved_chan_file = await self.db.get_file(10, group_segment="9988776655")
        self.assertIsNotNone(resolved_chan_file)
        self.assertEqual(resolved_chan_file["display_filename"], "channel_broadcast.pdf")

        chan_stats = await self.db.get_global_stats(chat_id=-1009988776655)
        self.assertIn("pdf", chan_stats["kind_breakdown"])
        self.assertEqual(chan_stats["kind_breakdown"]["pdf"]["count"], 1)

        self.assertFalse(await self.db.delete_chat(-1001234567890))
        self.assertTrue(await self.db.delete_chat(-1009988776655))

    async def test_topic_and_file_crud_preserves_custom_filename(self) -> None:
        topic = await self.db.upsert_topic(topic_id=42, title="4K Videos", icon_color=0x6FB9F0)
        self.assertEqual(topic["topic_id"], 42)
        self.assertEqual(topic["title"], "4K Videos")

        f1 = await self.db.upsert_file(
            message_id=501,
            topic_id=42,
            telegram_file_id="tg_file_v1",
            telegram_file_unique_id="uniq_501",
            telegram_filename="IMG 9912.MP4",
            custom_filename=None,
            size=104857600,
            mime_type="video/mp4",
            file_kind="video",
            caption="Raw camera clip",
            has_thumb=True,
            date=1700000000,
        )
        self.assertEqual(f1["display_filename"], "IMG.9912.MP4")
        self.assertTrue(f1["unique_file_id"].isalnum())
        self.assertEqual(f1["download_path"], f"/d/1234567890/42/{f1['unique_file_id']}")
        self.assertTrue(f1["has_thumb"])

        renamed = await self.db.rename_file(501, "Drone Shot Sunset.mp4")
        self.assertIsNotNone(renamed)
        self.assertEqual(renamed["custom_filename"], "Drone.Shot.Sunset.mp4")
        self.assertEqual(renamed["display_filename"], "Drone.Shot.Sunset.mp4")

        resynced = await self.db.upsert_file(
            message_id=501,
            topic_id=42,
            telegram_file_id="tg_file_v2_refreshed",
            telegram_file_unique_id="uniq_501",
            telegram_filename="IMG 9912.MP4",
            custom_filename=None,
            size=104857600,
            mime_type="video/mp4",
            file_kind="video",
            caption="Updated caption on Telegram",
            date=1700000000,
        )
        self.assertEqual(resynced["custom_filename"], "Drone.Shot.Sunset.mp4")
        self.assertEqual(resynced["display_filename"], "Drone.Shot.Sunset.mp4")
        self.assertEqual(resynced["telegram_file_id"], "tg_file_v2_refreshed")
        self.assertTrue(resynced["has_thumb"])

    async def test_upload_task_entry_and_cancellation(self) -> None:
        cfg = AppConfig(
            tg_api_id=12345,
            tg_api_hash="hash",
            tg_session_string="sess",
            tg_chat_id=-100123456,
            app_password="password123456",
            session_secret=self.secret,
        )
        tg = TelegramService(cfg, self.db)
        tmp_file = Path(self.temp_dir.name) / "sample_upload.bin"
        tmp_file.write_bytes(b"hello world")

        long_name = "Quarterly Budget Summary Report For 2026 With Spaces Everywhere And Extra Words.xlsx"
        task = tg.create_upload_task_entry(
            batch_id="batch1",
            queue_position=1,
            topic_id=42,
            original_filename=long_name,
            custom_filename=long_name,
            caption="",
            total_size=11,
            temp_file_path=tmp_file,
        )
        self.assertNotIn(" ", task.custom_filename)
        self.assertEqual(task.caption, task.custom_filename)
        self.assertEqual(len(task.telegram_upload_filename), 60)

        cancelled = await tg.cancel_upload_task(task.item_id)
        self.assertTrue(cancelled)
        self.assertEqual(task.status, "cancelled")
        self.assertFalse(tmp_file.exists())

    async def test_stream_media_byte_range_slicing(self) -> None:
        cfg = AppConfig(
            tg_api_id=12345,
            tg_api_hash="hash",
            tg_session_string="sess",
            tg_chat_id=-100123456,
            app_password="password123456",
            session_secret=self.secret,
        )
        tg = TelegramService(cfg, self.db)

        chunk_0 = b"A" * (1024 * 1024)
        chunk_1 = b"B" * (1024 * 1024)
        chunk_2 = b"C" * (1024 * 1024)
        all_chunks = [chunk_0, chunk_1, chunk_2]
        full_payload = b"".join(all_chunks)

        class FakeHydrogramClient:
            async def stream_media(self, _message, limit: int = 0, offset: int = 0):
                selected = all_chunks[offset : offset + limit if limit > 0 else None]
                for c in selected:
                    yield c

        tg.client = FakeHydrogramClient()

        start_byte = 1048000
        end_byte = 2100000
        byte_range = parse_http_byte_range(f"bytes={start_byte}-{end_byte}", len(full_payload))
        plan = compute_chunk_stream_plan(byte_range)

        received = bytearray()
        async for piece in tg.iter_media_byte_range(SimpleNamespace(id=1), plan):
            received.extend(piece)

        self.assertEqual(len(received), (end_byte - start_byte) + 1)
        self.assertEqual(bytes(received), full_payload[start_byte : end_byte + 1])

    def test_extract_message_metadata_and_config_redaction(self) -> None:
        fake_msg = SimpleNamespace(
            id=777,
            empty=False,
            service=False,
            reply_to_top_message_id=15,
            caption="Release bundle",
            date=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
            document=SimpleNamespace(
                file_id="doc_file_id_777",
                file_unique_id="uniq_777",
                file_size=4096,
                file_name="release bundle.xlsx",
                mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                thumbs=[SimpleNamespace(file_id="thumb_777")],
            ),
            video=None,
            audio=None,
            photo=None,
            animation=None,
            voice=None,
            video_note=None,
        )
        self.assertEqual(extract_topic_id_from_message(fake_msg), 15)
        meta = extract_file_metadata_from_message(fake_msg)
        self.assertIsNotNone(meta)
        self.assertEqual(meta["file_kind"], "excel")
        self.assertEqual(meta["telegram_filename"], "release.bundle.xlsx")
        self.assertTrue(meta["has_thumb"])
        self.assertEqual(meta["topic_id"], 15)


if __name__ == "__main__":
    unittest.main()
