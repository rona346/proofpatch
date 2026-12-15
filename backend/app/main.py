"""FastAPI application entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.health import router as health_router
from app.api.routes.investigations import router as investigations_router
from app.artifacts.intake import MAX_TOTAL_INPUT_BYTES, IntakeValidationError
from app.db.sqlite import initialize_database
from app.settings import get_settings


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Initialize local application storage on startup."""

    settings = get_settings()
    initialize_database(settings.database_path)
    yield


def create_app() -> FastAPI:
    """Create the FastAPI application without starting feature workflows."""

    settings = get_settings()
    application = FastAPI(title=settings.app_name, lifespan=lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["POST", "GET"],
        allow_headers=["Content-Type"],
    )

    @application.middleware("http")
    async def enforce_intake_request_limit(request: Request, call_next):
        if request.method == "POST" and request.url.path == "/api/investigations":
            content_length = request.headers.get("content-length")
            if content_length is not None:
                try:
                    if int(content_length) > MAX_TOTAL_INPUT_BYTES:
                        return JSONResponse(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            content={
                                "error": "payload_too_large",
                                "message": "The total request size exceeds the 5 MiB limit.",
                            },
                        )
                except ValueError:
                    return JSONResponse(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        content={
                            "error": "malformed_request",
                            "message": "The Content-Length header is invalid.",
                        },
                    )
        return await call_next(request)

    @application.exception_handler(IntakeValidationError)
    async def handle_intake_validation_error(
        _request: Request, exception: IntakeValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exception.status_code,
            content={"error": "invalid_intake", "message": exception.message},
        )

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        _request: Request, _exception: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "error": "malformed_request",
                "message": (
                    "Provide an error log and at least one source file as multipart form data."
                ),
            },
        )

    application.include_router(health_router)
    application.include_router(investigations_router)
    return application


app = create_app()
