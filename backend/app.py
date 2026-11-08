"""Application factory and lifecycle hooks for TeleUpload (`aiohttp`)."""

from __future__ import annotations

import logging
from typing import Optional

from aiohttp import web

from backend.config import AppConfig
from backend.db import DatabaseIndex
from backend.routes import auth_middleware, setup_routes
from backend.telegram_service import TelegramService

logger = logging.getLogger("teleupload.app")


def create_app(
    config: AppConfig,
    db: Optional[DatabaseIndex] = None,
    telegram_service: Optional[TelegramService] = None,
    start_telegram: bool = True,
) -> web.Application:
    """Create and wire the `aiohttp.web.Application` instance."""
    database = db or DatabaseIndex(config.database_path, config.session_secret)
    tg = telegram_service or TelegramService(config, database)

    # Set client_max_size high because multipart uploads are streamed chunk-by-chunk to disk
    app = web.Application(
        middlewares=[auth_middleware],
        client_max_size=config.max_upload_size_bytes + (16 * 1024 * 1024),
    )
    app["config"] = config
    app["db"] = database
    app["telegram"] = tg

    async def _on_startup(application: web.Application) -> None:
        await application["db"].initialize()
        if start_telegram:
            await application["telegram"].start()

    async def _on_cleanup(application: web.Application) -> None:
        if start_telegram:
            await application["telegram"].stop()
        await application["db"].close()

    app.on_startup.append(_on_startup)
    app.on_cleanup.append(_on_cleanup)

    setup_routes(app)
    return app
