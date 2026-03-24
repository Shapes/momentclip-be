from fastapi import Request, HTTPException
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings


class APIKeyMiddleware(BaseHTTPMiddleware):
    """Simple API key auth. Disabled when API_KEY env var is empty."""

    async def dispatch(self, request: Request, call_next):
        # Skip auth if no key configured or for health endpoint
        if not settings.api_key or request.url.path == "/api/health":
            return await call_next(request)

        key = request.headers.get("X-API-Key", "")
        if key != settings.api_key:
            raise HTTPException(status_code=401, detail="Invalid or missing API key")

        return await call_next(request)
