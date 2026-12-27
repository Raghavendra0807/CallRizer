"""Persist user settings without storing conversation content."""

import json
import os
import threading

from app.core.config import settings
from app.core.logging import logger

_lock = threading.RLock()


def read_preferences() -> dict:
    with _lock:
        try:
            return json.loads((settings.CONFIG_DIR / "preferences.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            logger.warning("Could not read saved preferences: %s", error)
            return {}


def save_preferences(key: str, value: dict) -> None:
    with _lock:
        data = read_preferences()
        data[key] = value
        settings.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        target = settings.CONFIG_DIR / "preferences.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, target)
