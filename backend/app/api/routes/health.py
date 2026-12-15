"""Health endpoint for process and storage initialization checks."""

from fastapi import APIRouter

router = APIRouter(tags=["system"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """Return a deliberately small, dependency-free health response."""

    return {"status": "ok"}
