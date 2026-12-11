from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.errors import PAYLOAD_TOO_LARGE, register_exception_handlers
from app.logging_config import RequestLoggingMiddleware, configure_logging, request_id_ctx
from app.routers.auth import router as auth_router
from app.routers.flags import router as flags_router
from app.routers.health import router as health_router
from app.routers.projects import router as projects_router

MAX_REQUEST_BODY_BYTES = 64 * 1024


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject oversized HTTP request bodies with the standard error payload."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        content_length = request.headers.get("Content-Length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_REQUEST_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "error": {
                                "code": PAYLOAD_TOO_LARGE,
                                "message": "Request body too large.",
                                "request_id": request_id_ctx.get(),
                            }
                        },
                    )
            except ValueError:
                pass

        body = await request.body()
        if len(body) > MAX_REQUEST_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={
                    "error": {
                        "code": PAYLOAD_TOO_LARGE,
                        "message": "Request body too large.",
                        "request_id": request_id_ctx.get(),
                    }
                },
            )
        return await call_next(request)


configure_logging()
get_settings()

app = FastAPI(title="Flagship API", version="0.1.0")
# BodySizeLimitMiddleware runs inside RequestLoggingMiddleware so request_id is always set.
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(RequestLoggingMiddleware)
register_exception_handlers(app)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(flags_router)
