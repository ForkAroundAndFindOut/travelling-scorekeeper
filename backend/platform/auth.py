import hashlib
import hmac
from time import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .config import Settings

SESSION_SECONDS = 8 * 60 * 60


class Login(BaseModel):
    token: str = Field(max_length=1024)


def token_matches(received: str | None, expected: str | None) -> bool:
    return bool(received and expected and hmac.compare_digest(received.encode(), expected.encode()))


def signature(text: str, settings: Settings) -> str:
    assert settings.token is not None
    return hmac.new(settings.token.encode(), f"session-v1:{settings.owner_id}:{text}".encode(),
                    hashlib.sha256).hexdigest()


def authenticated(request: Request, settings: Settings) -> bool:
    if settings.mode == "fixture" and not settings.token:
        return True
    authorization = request.headers.get("authorization", "")
    scheme, _, presented = authorization.partition(" ")
    if scheme.lower() == "bearer" and token_matches(presented, settings.token):
        return True
    expiry, _, received = request.cookies.get(settings.session_cookie, "").partition(".")
    if not expiry.isascii() or not expiry.isdecimal() or len(expiry) > 12:
        return False
    return int(expiry) > int(time()) and token_matches(received, signature(expiry, settings))


def auth_router(settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.post("/session")
    def login(credential: Login, response: Response):
        if not token_matches(credential.token, settings.token):
            raise HTTPException(401, detail={"code": "INVALID_CREDENTIAL", "message": "Access token was rejected"})
        expiry = str(int(time()) + SESSION_SECONDS)
        response.set_cookie(settings.session_cookie, f"{expiry}.{signature(expiry, settings)}", max_age=SESSION_SECONDS,
                            httponly=True, samesite="strict", secure=settings.secure_cookie, path="/")
        return {"authenticated": True, "mode": settings.mode}

    @router.get("/session")
    def session(request: Request):
        if not authenticated(request, settings):
            raise HTTPException(401, detail={"code": "SIGN_IN_REQUIRED", "message": "Sign in to continue"})
        return {"authenticated": True, "mode": settings.mode}

    @router.delete("/session", status_code=204)
    def logout(response: Response):
        response.delete_cookie(settings.session_cookie, httponly=True, samesite="strict", secure=settings.secure_cookie)

    return router
