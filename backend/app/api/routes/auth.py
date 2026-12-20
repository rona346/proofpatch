"""Single-owner login and session endpoints."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.auth.service import (
    AuthSession,
    login,
    logout,
    require_authenticated,
    require_origin,
    require_state_change,
)
from app.settings import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=512)


class SessionResponse(BaseModel):
    authenticated: bool = True
    owner_id: str
    csrf_token: str
    expires_at: str


@router.post("/login", response_model=SessionResponse)
def login_endpoint(payload: LoginRequest, request: Request, response: Response) -> SessionResponse:
    settings = get_settings()
    require_origin(settings, request)
    session = login(
        settings,
        payload.email,
        payload.password,
        response,
        request.cookies.get("proofpatch_session"),
    )
    return SessionResponse(
        owner_id=session.owner_id,
        csrf_token=session.csrf_token,
        expires_at=session.expires_at,
    )


@router.get("/session", response_model=SessionResponse)
def session_endpoint(session: AuthSession = Depends(require_authenticated)) -> SessionResponse:
    return SessionResponse(
        owner_id=session.owner_id,
        csrf_token=session.csrf_token,
        expires_at=session.expires_at,
    )


@router.post("/logout", status_code=204)
def logout_endpoint(
    request: Request,
    response: Response,
    session: AuthSession = Depends(require_state_change),
) -> None:
    del session
    settings = get_settings()
    logout(settings, request, response)
