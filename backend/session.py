"""Interactive CLI helper to generate a Hydrogram user session string.

Run with:
    python -m backend.session

Reads `TG_API_ID` and `TG_API_HASH` from `.env` (or prompts if missing),
authenticates interactively via Telegram, and allows saving the generated
`TG_SESSION_STRING` directly into `.env` without leaving secrets in shell
history or server logs.
"""

from __future__ import annotations

import asyncio
import getpass
from pathlib import Path
import re
import sys

from backend.config import ConfigError, _load_dotenv_file, setup_event_loop


def _upsert_env_variable(env_path: Path, key: str, value: str) -> None:
    """Safely insert or update `key=value` inside `.env` with restrictive file permissions."""
    if env_path.is_file():
        content = env_path.read_text(encoding="utf-8")
    else:
        example_path = Path(".env.example")
        content = example_path.read_text(encoding="utf-8") if example_path.is_file() else ""

    pattern = re.compile(rf"^{re.escape(key)}=.*$", flags=re.MULTILINE)
    replacement = f'{key}="{value}"'
    if pattern.search(content):
        updated = pattern.sub(replacement, content, count=1)
    else:
        if content and not content.endswith("\n"):
            content += "\n"
        updated = f"{content}{replacement}\n"

    env_path.write_text(updated, encoding="utf-8")
    try:
        env_path.chmod(0o600)
    except OSError:
        pass


async def _run_session_generator() -> int:
    _load_dotenv_file()

    try:
        from hydrogram import Client  # type: ignore
    except ImportError:
        print(
            "Error: Hydrogram is not installed. Run `pip install -r requirements.txt` first.",
            file=sys.stderr,
        )
        return 1

    import os

    raw_api_id = os.environ.get("TG_API_ID", "").strip()
    if not raw_api_id:
        raw_api_id = input("Enter your Telegram API ID (from https://my.telegram.org): ").strip()
    try:
        api_id = int(raw_api_id)
        if api_id <= 0:
            raise ValueError
    except ValueError:
        print("Error: TG_API_ID must be a positive integer.", file=sys.stderr)
        return 1

    api_hash = os.environ.get("TG_API_HASH", "").strip()
    if not api_hash or api_hash == "your_telegram_api_hash_here":
        api_hash = getpass.getpass("Enter your Telegram API Hash (hidden): ").strip()
    if not api_hash:
        print("Error: TG_API_HASH cannot be empty.", file=sys.stderr)
        return 1

    print("\nStarting interactive Telegram user authentication via Hydrogram...")
    print("You will be prompted for your phone number, login code, and 2FA password (if enabled).\n")

    async with Client(
        name="teleupload_session_generator",
        api_id=api_id,
        api_hash=api_hash,
        in_memory=True,
    ) as client:
        me = await client.get_me()
        session_string = await client.export_session_string()
        user_label = f"{me.first_name or ''} (@{me.username})" if getattr(me, "username", None) else str(me.id)
        print(f"\nAuthenticated as Telegram user: {user_label}")

    env_path = Path(".env")
    save_choice = input(
        f"Save TG_SESSION_STRING directly into {env_path.resolve()} without printing it to the terminal? [Y/n]: "
    ).strip().lower()

    if save_choice in ("", "y", "yes"):
        _upsert_env_variable(env_path, "TG_API_ID", str(api_id))
        _upsert_env_variable(env_path, "TG_API_HASH", api_hash)
        _upsert_env_variable(env_path, "TG_SESSION_STRING", session_string)
        print(f"Saved TG_SESSION_STRING to {env_path} (chmod 600).")
    else:
        reveal = input(
            "Display the session string once in this terminal so you can copy it to Secret Manager? [y/N]: "
        ).strip().lower()
        if reveal in ("y", "yes"):
            print("\n--- BEGIN TG_SESSION_STRING (TREAT AS SECRET) ---")
            print(session_string)
            print("--- END TG_SESSION_STRING ---\n")
        else:
            print("Session string discarded without printing.")

    return 0


def main() -> None:
    setup_event_loop()
    try:
        exit_code = asyncio.run(_run_session_generator())
    except KeyboardInterrupt:
        print("\nSession generation cancelled.", file=sys.stderr)
        exit_code = 130
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        exit_code = 1
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
