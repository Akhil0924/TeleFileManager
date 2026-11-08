"""Security utilities for TeleUpload.

Provides:
- Constant-time verification of `APP_PASSWORD`
- Signed, expiring HMAC-SHA256 session tokens for `HttpOnly` cookies
- Deterministic, strictly alphanumeric (`[A-Za-z0-9]+`) unique file IDs and
  public direct download URLs (`/d/{group_id}/{topic_id}/{unique_file_id}`)
- Filename normalization (spaces -> dots, 60-character Telegram upload limit)
- HTTP `Range` header parsing (standard, open-ended resume, and suffix ranges)
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import secrets
import string
import time
from typing import Optional
from urllib.parse import quote

COOKIE_NAME = "teleupload_session"
ALPHANUMERIC_ALPHABET = string.digits + string.ascii_lowercase + string.ascii_uppercase


def normalize_filename_dots(filename: str) -> str:
    """Replace spaces in a filename with dots ('.') and collapse repeated whitespace."""
    cleaned = (filename or "").strip()
    if not cleaned:
        return "file"
    return re.sub(r"\s+", ".", cleaned)


def truncate_telegram_filename(filename: str, max_chars: int = 60) -> str:
    """Return the frontend filename normalized with dots and capped at `max_chars` (60) for Telegram."""
    normalized = normalize_filename_dots(filename)
    if len(normalized) <= max_chars:
        return normalized
    return normalized[:max_chars]


def default_caption_for_filename(caption: Optional[str], filename: str) -> str:
    """Default the caption to the dot-normalized filename if no caption was entered."""
    if caption is not None and caption.strip():
        return caption.strip()
    return normalize_filename_dots(filename)


def normalize_group_id_segment(chat_id: int | str) -> str:
    """Format the Telegram supergroup/channel ID into a clean alphanumeric path segment.

    Strips `-100` or `-` prefixes from numeric supergroup/channel IDs
    (e.g. `-1001234567890` -> `1234567890`) or strips `@` from usernames.
    """
    raw = str(chat_id or "0").strip()
    if raw.startswith("-100") and raw[4:].isdigit():
        return raw[4:]
    if raw.startswith("-") and raw[1:].isdigit():
        return raw[1:]
    cleaned = re.sub(r"[^A-Za-z0-9]", "", raw)
    return cleaned or "group"


def _int_to_base36(num: int) -> str:
    if num < 0:
        raise ValueError("num must be non-negative")
    if num == 0:
        return "0"
    chars = string.digits + string.ascii_lowercase
    out: list[str] = []
    while num > 0:
        num, rem = divmod(num, 36)
        out.append(chars[rem])
    return "".join(reversed(out))


def _base36_to_int(val: str) -> int:
    return int(val, 36)


def _bytes_to_base62(data: bytes, length: int = 22) -> str:
    """Convert raw digest bytes into a fixed-length strictly alphanumeric (`0-9a-zA-Z`) string."""
    num = int.from_bytes(data, "big")
    base = len(ALPHANUMERIC_ALPHABET)
    chars: list[str] = []
    for _ in range(length):
        num, rem = divmod(num, base)
        chars.append(ALPHANUMERIC_ALPHABET[rem])
    return "".join(chars)


def verify_app_password(candidate: str, expected_password: str) -> bool:
    """Compare candidate password with APP_PASSWORD in constant time."""
    if not candidate or not expected_password:
        return False
    return hmac.compare_digest(
        candidate.encode("utf-8"),
        expected_password.encode("utf-8"),
    )


def create_session_cookie_value(
    session_secret: str,
    ttl_seconds: int = 60 * 60 * 24 * 7,
    now: Optional[int] = None,
) -> str:
    """Create a signed session cookie token encoding issuance, expiry, and nonce."""
    issued_at = int(time.time()) if now is None else int(now)
    payload = {
        "iat": issued_at,
        "exp": issued_at + int(ttl_seconds),
        "nonce": secrets.token_hex(12),
        "sub": "admin",
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    signature = hmac.new(
        session_secret.encode("utf-8"),
        f"session:{payload_b64}".encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload_b64}.{signature}"


def verify_session_cookie_value(
    token: str,
    session_secret: str,
    now: Optional[int] = None,
) -> bool:
    """Verify a signed session cookie value in constant time and check expiration."""
    if not token or "." not in token or not session_secret:
        return False
    payload_b64, _, provided_sig = token.partition(".")
    if not payload_b64 or not provided_sig:
        return False

    expected_sig = hmac.new(
        session_secret.encode("utf-8"),
        f"session:{payload_b64}".encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        return False

    try:
        padding = "=" * (-len(payload_b64) % 4)
        raw_bytes = base64.urlsafe_b64decode((payload_b64 + padding).encode("ascii"))
        payload = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return False

    current_time = int(time.time()) if now is None else int(now)
    exp = payload.get("exp")
    if not isinstance(exp, int) or exp < current_time:
        return False
    return payload.get("sub") == "admin"


def generate_unique_file_id(
    session_secret: str,
    message_id: int,
    topic_id: int = 1,
) -> str:
    """Generate a deterministic, strictly alphanumeric (`[A-Za-z0-9]+`) unique file ID.

    Encodes `message_id` in lowercase base36 followed by `'Z'` and a 22-char Base62
    HMAC-SHA256 signature derived from `SESSION_SECRET` and `message_id`.
    """
    if message_id <= 0:
        raise ValueError("message_id must be a positive integer.")
    msg_b36 = _int_to_base36(int(message_id))
    digest = hmac.new(
        session_secret.encode("utf-8"),
        f"teleupload:uid:v2:{int(message_id)}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    sig_alnum = _bytes_to_base62(digest, length=22)
    return f"{msg_b36}Z{sig_alnum}"


def parse_and_verify_unique_file_id(
    session_secret: str,
    unique_file_id: str,
) -> Optional[int]:
    """Verify an alphanumeric `unique_file_id` in constant time and return its `message_id`."""
    if not unique_file_id or not session_secret or "Z" not in unique_file_id:
        return None
    if not unique_file_id.isalnum():
        return None
    msg_b36, _, _ = unique_file_id.partition("Z")
    if not msg_b36:
        return None
    try:
        message_id = _base36_to_int(msg_b36.lower())
    except ValueError:
        return None
    if message_id <= 0:
        return None

    expected = generate_unique_file_id(session_secret, message_id)
    if not hmac.compare_digest(unique_file_id, expected):
        return None
    return message_id


def generate_file_bearer_token(session_secret: str, message_id: int) -> str:
    """Generate a deterministic HMAC-SHA256 bearer token for a file's message ID."""
    if message_id <= 0:
        raise ValueError("message_id must be a positive integer.")
    msg = f"teleupload:file-download:v1:{int(message_id)}".encode("utf-8")
    return hmac.new(
        session_secret.encode("utf-8"),
        msg,
        hashlib.sha256,
    ).hexdigest()


def verify_file_bearer_token(
    session_secret: str,
    message_id: int,
    provided_token: str,
) -> bool:
    """Verify a public download bearer token in constant time (supports both v2 alphanumeric IDs and v1 hex tokens)."""
    if not provided_token or message_id <= 0 or not session_secret:
        return False
    parsed_id = parse_and_verify_unique_file_id(session_secret, provided_token.strip())
    if parsed_id == int(message_id):
        return True
    expected = generate_file_bearer_token(session_secret, message_id)
    return hmac.compare_digest(provided_token.strip().lower(), expected.lower())


def build_public_download_path(
    group_id: int | str,
    topic_id: int,
    unique_file_id: str,
) -> str:
    """Construct the relative path for a direct public bearer download URL:
    `/d/{group_id}/{topic_id}/{unique_file_id}`
    """
    grp = normalize_group_id_segment(group_id)
    t_id = max(1, int(topic_id or 1))
    return f"/d/{grp}/{t_id}/{unique_file_id}"


def format_content_disposition(filename: str, disposition_type: str = "attachment") -> str:
    """Format an RFC 6266 / RFC 5987 Content-Disposition header for UTF-8 filenames."""
    clean_name = (filename or "download").replace("\r", " ").replace("\n", " ").strip()
    ascii_fallback = "".join(
        ch if 32 <= ord(ch) < 127 and ch not in ('"', "\\", ";") else "_"
        for ch in clean_name
    ).strip() or "download"
    utf8_quoted = quote(clean_name, safe="!#$&+-.^_`|~")
    return f'{disposition_type}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_quoted}'


@dataclass(frozen=True)
class ByteRange:
    """Inclusive byte range `[start, end]` within a file of `total_size` bytes."""

    start: int
    end: int
    total_size: int
    is_partial: bool

    @property
    def content_length(self) -> int:
        if self.total_size == 0:
            return 0
        return (self.end - self.start) + 1

    @property
    def content_range_header(self) -> str:
        return f"bytes {self.start}-{self.end}/{self.total_size}"


class RangeNotSatisfiableError(ValueError):
    """Raised when an HTTP Range header is syntactically invalid or out of bounds."""

    def __init__(self, total_size: int, message: str = "Requested range not satisfiable") -> None:
        super().__init__(message)
        self.total_size = total_size


@dataclass(frozen=True)
class ChunkStreamPlan:
    """Mapping from an inclusive HTTP byte range to fixed-size Telegram chunks."""

    chunk_size: int
    first_chunk_index: int
    last_chunk_index: int
    chunk_limit: int
    first_chunk_offset: int
    total_bytes_to_send: int


def parse_http_byte_range(range_header: Optional[str], total_size: int) -> ByteRange:
    """Parse an HTTP `Range: bytes=...` header according to RFC 9110."""
    if total_size < 0:
        raise ValueError("total_size must be non-negative")

    if not range_header or not range_header.strip():
        if total_size == 0:
            return ByteRange(start=0, end=-1, total_size=0, is_partial=False)
        return ByteRange(start=0, end=total_size - 1, total_size=total_size, is_partial=False)

    if total_size == 0:
        raise RangeNotSatisfiableError(0, "Cannot satisfy byte range on an empty (0-byte) file.")

    header = range_header.strip()
    if not header.lower().startswith("bytes="):
        raise RangeNotSatisfiableError(total_size, "Only 'bytes' range unit is supported.")

    spec = header[6:].strip()
    if not spec or "," in spec or "-" not in spec:
        raise RangeNotSatisfiableError(total_size, "Invalid or unsupported multi-part Range header.")

    start_str, _, end_str = spec.partition("-")
    start_str = start_str.strip()
    end_str = end_str.strip()

    if not start_str:
        if not end_str or not end_str.isdigit():
            raise RangeNotSatisfiableError(total_size, "Invalid suffix byte range.")
        suffix_length = int(end_str)
        if suffix_length <= 0:
            raise RangeNotSatisfiableError(total_size, "Suffix length must be greater than zero.")
        if suffix_length >= total_size:
            start = 0
        else:
            start = total_size - suffix_length
        end = total_size - 1
        return ByteRange(start=start, end=end, total_size=total_size, is_partial=True)

    if not start_str.isdigit():
        raise RangeNotSatisfiableError(total_size, "Invalid range start offset.")
    start = int(start_str)
    if start >= total_size or start < 0:
        raise RangeNotSatisfiableError(total_size, "Range start offset exceeds file size.")

    if not end_str:
        end = total_size - 1
    else:
        if not end_str.isdigit():
            raise RangeNotSatisfiableError(total_size, "Invalid range end offset.")
        end = int(end_str)
        if end < start:
            raise RangeNotSatisfiableError(total_size, "Range end offset is smaller than start offset.")
        if end >= total_size:
            end = total_size - 1

    return ByteRange(start=start, end=end, total_size=total_size, is_partial=True)


def compute_chunk_stream_plan(
    byte_range: ByteRange,
    chunk_size: int = 1024 * 1024,
) -> ChunkStreamPlan:
    """Compute Hydrogram `stream_media(offset=..., limit=...)` parameters for a byte range."""
    if byte_range.content_length <= 0:
        return ChunkStreamPlan(
            chunk_size=chunk_size,
            first_chunk_index=0,
            last_chunk_index=0,
            chunk_limit=0,
            first_chunk_offset=0,
            total_bytes_to_send=0,
        )

    first_chunk_index = byte_range.start // chunk_size
    last_chunk_index = byte_range.end // chunk_size
    chunk_limit = (last_chunk_index - first_chunk_index) + 1
    first_chunk_offset = byte_range.start % chunk_size

    return ChunkStreamPlan(
        chunk_size=chunk_size,
        first_chunk_index=first_chunk_index,
        last_chunk_index=last_chunk_index,
        chunk_limit=chunk_limit,
        first_chunk_offset=first_chunk_offset,
        total_bytes_to_send=byte_range.content_length,
    )
