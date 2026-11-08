"""Main entrypoint for running the TeleUpload backend server (`python -m backend`)."""

from __future__ import annotations

import logging
import sys

from aiohttp import web

from backend.app import create_app
from backend.config import ConfigError, load_config, setup_event_loop


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("teleupload.main")

    accel = setup_event_loop()
    try:
        config = load_config(require_session=True)
    except ConfigError as exc:
        logger.error("\n%s", exc)
        sys.exit(1)

    logger.info(
        "Starting TeleUpload server on %s:%d (uvloop=%s, tgcrypto=%s)",
        config.host,
        config.port,
        accel["uvloop"],
        accel["tgcrypto"],
    )
    app = create_app(config)
    web.run_app(app, host=config.host, port=config.port, print=None)


if __name__ == "__main__":
    main()
