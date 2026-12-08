from fastapi import FastAPI

from app.config import get_settings
from app.errors import register_exception_handlers
from app.logging_config import RequestLoggingMiddleware, configure_logging
from app.routers.auth import router as auth_router
from app.routers.health import router as health_router

configure_logging()
get_settings()

app = FastAPI(title="Flagship API", version="0.1.0")
app.add_middleware(RequestLoggingMiddleware)
register_exception_handlers(app)

app.include_router(health_router)
app.include_router(auth_router)
