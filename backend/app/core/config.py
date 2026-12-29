"""Application configuration using Pydantic Settings for development and production."""

import os
import secrets
import sys
from pathlib import Path
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


def is_packaged() -> bool:
    """Check if the backend is running within a PyInstaller packaged bundle."""
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def get_default_appdata_dir() -> Path:
    """Resolve platform-native application data directory for CallRizer."""
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "CallRizer"
        return Path.home() / "AppData" / "Local" / "CallRizer"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CallRizer"
    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    if xdg_data_home:
        return Path(xdg_data_home) / "CallRizer"
    return Path.home() / ".local" / "share" / "CallRizer"


class Settings(BaseSettings):
    """Configuration settings for Callrizer Backend."""

    model_config = SettingsConfigDict(
        env_prefix="CALLRIZER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "CallRizer Backend"
    APP_VERSION: str = "0.8.3"
    ENV: str = "production" if is_packaged() else "development"
    DEBUG: bool = False if is_packaged() else True

    # Server binding - strictly localhost for desktop security
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Application data & state paths
    APP_DATA_DIR: Path = get_default_appdata_dir()
    CONFIG_DIR: Optional[Path] = None
    MODELS_DIR: Optional[Path] = None
    LOGS_DIR: Optional[Path] = None

    # Model settings
    WHISPER_MODEL_SIZE: str = "base"

    # Per-launch random shutdown token for authorized programmatic termination
    SHUTDOWN_TOKEN: Optional[str] = None
    LOCAL_TOKEN: Optional[str] = None

    # CORS origins permitted for Tauri desktop app and local dev
    CORS_ORIGINS: List[str] = [
        "http://localhost:1420",
        "http://127.0.0.1:1420",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ]

    # WebSocket heartbeat intervals (in seconds)
    WS_HEARTBEAT_INTERVAL: float = 15.0

    def model_post_init(self, __context) -> None:
        """Initialize derived directory paths and random authentication tokens."""
        if self.CONFIG_DIR is None:
            self.CONFIG_DIR = self.APP_DATA_DIR
        if self.MODELS_DIR is None:
            self.MODELS_DIR = self.APP_DATA_DIR / "models"
        if self.LOGS_DIR is None:
            self.LOGS_DIR = self.APP_DATA_DIR / "logs"
        if not self.SHUTDOWN_TOKEN:
            self.SHUTDOWN_TOKEN = secrets.token_hex(32)

    @property
    def shutdown_token_file(self) -> Path:
        """Path to the ephemeral per-session shutdown token file."""
        return self.APP_DATA_DIR / "session.token"

    @property
    def is_production(self) -> bool:
        """Return True if running in production mode."""
        return self.ENV.lower() == "production"

    def ensure_directories(self) -> None:
        """Create necessary platform application directories if they do not exist."""
        try:
            self.APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            if self.MODELS_DIR:
                self.MODELS_DIR.mkdir(parents=True, exist_ok=True)
                (self.MODELS_DIR / "vad").mkdir(parents=True, exist_ok=True)
                (self.MODELS_DIR / "whisper").mkdir(parents=True, exist_ok=True)
                (self.MODELS_DIR / "diarization").mkdir(parents=True, exist_ok=True)
            if self.LOGS_DIR:
                self.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            sys.stderr.write(f"Warning: Failed to ensure Callrizer directories: {exc}\n")


settings = Settings()
