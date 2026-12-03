import logging
import time
import uuid
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.routing import Match
from starlette.types import ASGIApp, Receive, Scope, Send
from app.core.config import settings

_log_level = getattr(logging, str(settings.LOG_LEVEL).upper(), logging.INFO)
logging.basicConfig(level=_log_level)
logger = logging.getLogger(__name__)


class TrailingSlashNormalizeMiddleware:
    """Resolve missing trailing slashes in-process so proxies never receive cross-origin 307 redirects."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope.get("type") == "http":
            path = scope.get("path", "")
            if len(path) > 1 and not path.endswith("/"):
                app_obj = scope.get("app")
                routes = getattr(getattr(app_obj, "router", None), "routes", None) or getattr(app_obj, "routes", [])
                if routes and not any(r.matches(scope)[0] == Match.FULL for r in routes):
                    alt_scope = dict(scope)
                    alt_scope["path"] = f"{path}/"
                    if any(r.matches(alt_scope)[0] in (Match.FULL, Match.PARTIAL) for r in routes):
                        scope["path"] = f"{path}/"
                        raw_path = scope.get("raw_path")
                        if isinstance(raw_path, bytes) and not raw_path.endswith(b"/"):
                            scope["raw_path"] = raw_path + b"/"
        await self.app(scope, receive, send)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id

        start_time = time.time()
        logger.info(f"Incoming request: {request.method} {request.url.path} (ID: {request_id})")

        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            process_time = time.time() - start_time
            logger.info(
                f"Completed request: {request.method} {request.url.path} - Status: {status_code} in {process_time:.4f}s (ID: {request_id})"
            )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp):
        super().__init__(app)

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), payment=(), microphone=(self)"
        if request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com data:; "
                "img-src 'self' data: blob: https://fastapi.tiangolo.com https://cdn.jsdelivr.net https:; "
                "connect-src 'self' http://localhost:* http://127.0.0.1:* ws://localhost:* wss://localhost:*; "
                "frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com data:; "
                "img-src 'self' data: blob: https:; "
                "connect-src 'self' https://learn-flow-ai-roan.vercel.app https://learnflow-ai-4x5d.onrender.com http://localhost:* http://127.0.0.1:* ws://localhost:* wss://localhost:* https://api.groq.com https://generativelanguage.googleapis.com; "
                "frame-ancestors 'none'"
            )
        if request.url.scheme == "https" or settings.ENV == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
