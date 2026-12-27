"""Access control for the desktop application's loopback service."""

import secrets

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.core.config import settings

DESKTOP_ORIGINS = ("http://tauri.localhost", "https://tauri.localhost", "tauri://localhost")
WS_PROTOCOL = "callrizer"


def protected() -> bool:
    return settings.is_production or bool(settings.LOCAL_TOKEN)


def valid_token(token: str) -> bool:
    return bool(settings.LOCAL_TOKEN and token.isascii() and secrets.compare_digest(token, settings.LOCAL_TOKEN))


def allowed_origin(origin: str | None) -> bool:
    return origin is None or origin in (DESKTOP_ORIGINS if settings.is_production else settings.CORS_ORIGINS)


class LocalAccessMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not protected():
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = headers.get("origin")
        host = headers.get("host", "").split(":", 1)[0]
        if host not in {"127.0.0.1", "localhost"} or not allowed_origin(origin):
            await JSONResponse({"detail": "Local desktop access required."}, 403)(scope, receive, send)
            return

        path, method = scope["path"], scope["method"]
        public = (method == "GET" and path == "/health") or (method == "POST" and path == "/system/shutdown")
        credential = headers.get("authorization", "").removeprefix("Bearer ")
        if not public and not valid_token(credential):
            await JSONResponse({"detail": "Desktop session authorization required."}, 401)(scope, receive, send)
            return

        async def no_cache(message):
            if message["type"] == "http.response.start":
                message["headers"] = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        await self.app(scope, receive, no_cache)
