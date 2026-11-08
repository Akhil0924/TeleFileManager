"""Configuration loader and runtime accelerator detection for TeleUpload.

Loads required settings from `.env` (with `override=True` so `.env` edits always
take effect) and validates `TG_SESSION_STRING` format before starting Hydrogram.
Never logs, prints, or exposes secrets.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import sys
from typing import Optional

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

logger = logging.getLogger("teleupload.config")


class ConfigError(RuntimeError):
    """Raised when required configuration values are missing or invalid."""


def _strip_Wrapping_quotes(val: str) -> str:
    cleaned = (val or "").strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
        return cleaned[1:-1].strip()
    return cleaned


def _load_dotenv_file(env_path: Optional[Path] = None) -> None:
    """Load variables from `.env` with `override=True` so `.env` edits take precedence."""
    path = env_path or Path(".env")
    if load_dotenv is not None and path.is_file():
        load_dotenv(dotenv_path=path, override=True)
        return
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = _strip_Wrapping_quotes(value)
        os.environ[key] = value


def validate_hydrogram_session_string(session_string: str) -> Optional[str]:
    """Validate that `session_string` is a well-formed base64 Hydrogram user session string.

    Returns an error message string if invalid, or `None` if valid.
    A real Hydrogram/Pyrogram session string encodes a 256-byte MTProto auth key plus
    metadata (~267–271 raw bytes -> ~356+ base64 characters).
    """
    cleaned = "".join(_strip_Wrapping_quotes(session_string).split())
    if not cleaned or cleaned == "your_hydrogram_user_session_string":
        return (
            "TG_SESSION_STRING is missing or still set to the placeholder value. "
            "Run `python3 -m backend.session` to generate your Telegram user session string."
        )

    if len(cleaned) < 200:
        return (
            f"TG_SESSION_STRING in `.env` is too short ({len(cleaned)} characters; a valid Hydrogram "
            "session string is ~356 base64 characters). You may have pasted a Bot Token, API Hash, or "
            "truncated string by mistake. Run `python3 -m backend.session` to generate a valid session string."
        )

    try:
        padded = cleaned + "=" * (-len(cleaned) % 4)
        decoded = base64.urlsafe_b64decode(padded)
    except (binascii.Error, ValueError) as exc:
        return (
            f"TG_SESSION_STRING in `.env` is not valid base64 ({exc}). "
            "Run `python3 -m backend.session` to generate and save a fresh session string."
        )

    if len(decoded) < 256:
        return (
            f"TG_SESSION_STRING decoded to only {len(decoded)} bytes (expected >= 256 bytes for an MTProto auth key). "
            "Run `python3 -m backend.session` to generate a valid user session string."
        )

    return None


def setup_event_loop() -> dict[str, bool]:
    """Install uvloop if available on a supported platform and detect TgCrypto."""
    uvloop_active = False
    tgcrypto_active = False

    if sys.platform != "win32":
        try:
            import uvloop  # type: ignore

            uvloop.install()
            uvloop_active = True
            logger.info("uvloop detected and installed as the asyncio event loop policy.")
        except Exception:
            logger.info("uvloop not available; falling back to standard asyncio event loop.")
    else:
        logger.info("Windows platform detected; using standard asyncio event loop.")

    try:
        import tgcrypto  # type: ignore  # noqa: F401

        tgcrypto_active = True
        logger.info("TgCrypto C-extension detected for fast MTProto encryption.")
    except Exception:
        logger.info("TgCrypto not available; Hydrogram will use its pure-Python fallback.")

    return {"uvloop": uvloop_active, "tgcrypto": tgcrypto_active}


@dataclass(frozen=True)
class AppConfig:
    """Validated runtime configuration for TeleUpload."""

    tg_api_id: int
    tg_api_hash: str
    tg_session_string: str
    tg_chat_id: int | str
    app_password: str
    session_secret: str
    host: str = "0.0.0.0"
    port: int = 8080
    database_path: Path = Path("data/teleupload.db")
    temp_upload_dir: Path = Path("data/tmp_uploads")
    static_dir: Path = Path("frontend/dist")
    public_base_url: str = ""
    cookie_secure: Optional[bool] = None
    session_ttl_seconds: int = 60 * 60 * 24 * 7
    sync_message_limit: int = 0
    max_upload_size_bytes: int = 2 * 1024 * 1024 * 1024

    def __repr__(self) -> str:
        return (
            f"AppConfig(tg_api_id={self.tg_api_id}, tg_chat_id={self.tg_chat_id!r}, "
            f"host={self.host!r}, port={self.port}, database_path={str(self.database_path)!r}, "
            "tg_api_hash='***REDACTED***', tg_session_string='***REDACTED***', "
            "app_password='***REDACTED***', session_secret='***REDACTED***')"
        )


def _parse_chat_id(raw: str) -> int | str:
    cleaned = _strip_Wrapping_quotes(raw)
    if not cleaned:
        raise ConfigError("TG_CHAT_ID cannot be empty.")
    try:
        return int(cleaned)
    except ValueError:
        return cleaned


def load_config(env_path: Optional[Path] = None, require_session: bool = True) -> AppConfig:
    """Load and validate application configuration from environment variables."""
    _load_dotenv_file(env_path)

    errors: list[str] = []

    raw_api_id = _strip_Wrapping_quotes(os.environ.get("TG_API_ID", ""))
    tg_api_id = 0
    if not raw_api_id:
        errors.append("TG_API_ID is missing (obtain your numeric API ID from https://my.telegram.org).")
    else:
        try:
            tg_api_id = int(raw_api_id)
            if tg_api_id <= 0:
                raise ValueError
        except ValueError:
            errors.append("TG_API_ID must be a positive integer.")

    tg_api_hash = _strip_Wrapping_quotes(os.environ.get("TG_API_HASH", ""))
    if not tg_api_hash or tg_api_hash == "your_telegram_api_hash_here":
        errors.append("TG_API_HASH is missing (obtain your API hash from https://my.telegram.org).")

    raw_session_string = "".join(_strip_Wrapping_quotes(os.environ.get("TG_SESSION_STRING", "")).split())
    if require_session:
        session_err = validate_hydrogram_session_string(raw_session_string)
        if session_err:
            errors.append(session_err)

    raw_chat_id = _strip_Wrapping_quotes(os.environ.get("TG_CHAT_ID", ""))
    tg_chat_id: int | str = 0
    if require_session:
        if not raw_chat_id or raw_chat_id == "-1001234567890":
            errors.append(
                "TG_CHAT_ID is missing or still set to the placeholder -1001234567890. "
                "Set it to your forum supergroup or channel ID (e.g., -100xxxxxxxxxx) or @username."
            )
        else:
            try:
                tg_chat_id = _parse_chat_id(raw_chat_id)
            except ConfigError as exc:
                errors.append(str(exc))

    app_password = _strip_Wrapping_quotes(os.environ.get("APP_PASSWORD", ""))
    if require_session:
        if not app_password or app_password == "change_me_to_a_long_password_at_least_12_chars":
            errors.append("APP_PASSWORD is missing or still set to the example placeholder.")
        elif len(app_password) < 12:
            errors.append("APP_PASSWORD must be at least 12 characters long for management interface security.")

    session_secret = _strip_Wrapping_quotes(os.environ.get("SESSION_SECRET", ""))
    if require_session:
        if not session_secret or session_secret == "replace_with_64_hex_char_secret_from_openssl_rand_hex_32":
            errors.append(
                "SESSION_SECRET is missing or still set to the example placeholder. "
                "Generate one with: python3 -c \"import secrets; print(secrets.token_hex(32))\""
            )
        elif len(session_secret) < 32:
            errors.append("SESSION_SECRET must be at least 32 characters long.")

    if errors:
        bullet_list = "\n  - ".join(errors)
        raise ConfigError(
            "TeleUpload configuration check failed:\n"
            f"  - {bullet_list}\n\n"
            "Fix the values in `.env` and run `python3 -m backend.session` "
            "to generate a valid Telegram user session string."
        )

    host = _strip_Wrapping_quotes(os.environ.get("HOST", "0.0.0.0")) or "0.0.0.0"
    try:
        port = int(_strip_Wrapping_quotes(os.environ.get("PORT", "8080")))
    except ValueError:
        port = 8080

    database_path = Path(_strip_Wrapping_quotes(os.environ.get("DATABASE_PATH", "data/teleupload.db")))
    temp_upload_dir = Path(_strip_Wrapping_quotes(os.environ.get("TEMP_UPLOAD_DIR", "data/tmp_uploads")))
    static_dir = Path(_strip_Wrapping_quotes(os.environ.get("STATIC_DIR", "frontend/dist")))
    public_base_url = _strip_Wrapping_quotes(os.environ.get("PUBLIC_BASE_URL", "")).rstrip("/")

    raw_cookie_secure = _strip_Wrapping_quotes(os.environ.get("COOKIE_SECURE", "auto")).lower()
    if raw_cookie_secure in ("1", "true", "yes", "on"):
        cookie_secure: Optional[bool] = True
    elif raw_cookie_secure in ("0", "false", "no", "off"):
        cookie_secure = False
    else:
        cookie_secure = None

    try:
        sync_message_limit = max(0, int(_strip_Wrapping_quotes(os.environ.get("SYNC_MESSAGE_LIMIT", "0"))))
    except ValueError:
        sync_message_limit = 0

    try:
        max_upload_size_bytes = int(
            _strip_Wrapping_quotes(os.environ.get("MAX_UPLOAD_SIZE_BYTES", str(2 * 1024 * 1024 * 1024)))
        )
    except ValueError:
        max_upload_size_bytes = 2 * 1024 * 1024 * 1024

    database_path.parent.mkdir(parents=True, exist_ok=True)
    temp_upload_dir.mkdir(parents=True, exist_ok=True)

    return AppConfig(
        tg_api_id=tg_api_id,
        tg_api_hash=tg_api_hash,
        tg_session_string=raw_session_string,
        tg_chat_id=tg_chat_id,
        app_password=app_password,
        session_secret=session_secret,
        host=host,
        port=port,
        database_path=database_path,
        temp_upload_dir=temp_upload_dir,
        static_dir=static_dir,
        public_base_url=public_base_url,
        cookie_secure=cookie_secure,
        sync_message_limit=sync_message_limit,
        max_upload_size_bytes=max_upload_size_bytes,
    )
