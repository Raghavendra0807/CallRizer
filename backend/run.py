"""Callrizer Backend Launcher Script."""

import sys
import uvicorn
from app.api.system import set_server_instance
from app.core.config import settings
from app.core.logging import logger
from app.main import app


def main():
    """Launch the Callrizer FastAPI server with uvicorn."""
    if settings.is_production:
        settings.HOST = "127.0.0.1"
    logger.info(
        "Starting Callrizer Backend server on %s:%d (env: %s, packaged: %s)...",
        settings.HOST,
        settings.PORT,
        settings.ENV,
        getattr(sys, "frozen", False),
    )

    # In production or packaged environment, reload must be False
    reload_enabled = settings.DEBUG and not settings.is_production and not getattr(sys, "frozen", False)

    config = uvicorn.Config(
        app,
        host=settings.HOST,
        port=settings.PORT,
        reload=reload_enabled,
        log_level="info",
        access_log=False,
        proxy_headers=False,
    )

    server = uvicorn.Server(config)
    set_server_instance(server)
    server.run()


if __name__ == "__main__":
    main()
