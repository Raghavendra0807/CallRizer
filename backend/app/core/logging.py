"""Logging configuration for Callrizer Backend with rotating file handler and sensitive data redaction."""

import logging
from logging.handlers import RotatingFileHandler
import os
import sys
from pathlib import Path
from typing import Optional

from app.core.config import settings


class SensitiveDataFilter(logging.Filter):
    """Filter that intercepts log messages to redact tokens and sensitive information."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            # Redact shutdown token if present
            if settings.SHUTDOWN_TOKEN and settings.SHUTDOWN_TOKEN in record.msg:
                record.msg = record.msg.replace(settings.SHUTDOWN_TOKEN, "[REDACTED_SHUTDOWN_TOKEN]")
        return True


def setup_logging(
    debug: Optional[bool] = None,
    log_file_dir: Optional[Path] = None,
) -> logging.Logger:
    """Configure and return the root application logger with console and rotating file outputs."""
    is_debug = settings.DEBUG if debug is None else debug
    level = logging.DEBUG if is_debug else logging.INFO

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s:%(funcName)s:%(lineno)d - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logger = logging.getLogger("callrizer")
    logger.setLevel(level)

    # Avoid duplicate handlers on module reload
    if logger.handlers:
        return logger

    sensitive_filter = SensitiveDataFilter()

    # 1. Console Handler (for dev and when stdout is attached)
    if sys.stdout is not None:
        try:
            stream_handler = logging.StreamHandler(sys.stdout)
            stream_handler.setFormatter(formatter)
            stream_handler.setLevel(level)
            stream_handler.addFilter(sensitive_filter)
            logger.addHandler(stream_handler)
        except Exception:
            pass

    # 2. Production Rotating File Handler (5 MB max size, 3 backups)
    target_dir = log_file_dir or settings.LOGS_DIR
    if target_dir:
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            log_path = target_dir / "callrizer.log"
            file_handler = RotatingFileHandler(
                filename=str(log_path),
                maxBytes=5 * 1024 * 1024,  # 5 MB
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setFormatter(formatter)
            file_handler.setLevel(level)
            file_handler.addFilter(sensitive_filter)
            logger.addHandler(file_handler)
        except Exception:
            # Fall back safely if file cannot be created in restricted environments
            pass

    logger.propagate = False
    return logger


logger = setup_logging()
