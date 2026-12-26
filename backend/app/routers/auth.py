"""Authentication endpoints: status, login, logout, and secure password change."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import (
    authenticate_credentials,
    clear_failed_attempts,
    create_session_token,
    get_auth_user,
    is_rate_limited,
    record_failed_attempt,
    set_auth_user,
    verify_session_token,
)
from ..config import get_settings
from ..db import get_db

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"


def _client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if xff:
        return xff
    return request.client.host if request.client else "unknown"


def _is_https(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    return proto == "https"


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.auth_cookie_name,
        value=token,
        max_age=max(300, int(s.auth_session_hours) * 3600),
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_username: str | None = Field(default=None, max_length=64)
    new_password: str = Field(..., min_length=4, max_length=128)


@router.get("/status")
def auth_status(request: Request, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    s = get_settings()
    u, h, _ = get_auth_user(db)
    configured = bool(u and h)
    if not s.auth_enabled:
        return {
            "auth_enabled": False,
            "authenticated": True,
            "username": u or None,
            "configured": configured,
        }
    cookie = request.cookies.get(s.auth_cookie_name)
    authed_user = verify_session_token(cookie, db=db)
    return {
        "auth_enabled": True,
        "authenticated": bool(authed_user),
        "username": authed_user,
        "configured": configured,
    }


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    ip = _client_ip(request)
    if is_rate_limited(ip):
        raise HTTPException(429, "تم تجاوز الحد المسموح لمحاولات الدخول الخاطئة — حاول بعد بضع دقائق.")

    ok, user, ver = authenticate_credentials(db, body.username, body.password)
    if not ok:
        record_failed_attempt(ip)
        raise HTTPException(401, "اسم المستخدم أو كلمة المرور غير صحيحة.")

    clear_failed_attempts(ip)
    token = create_session_token(user, ver)
    _set_session_cookie(response, request, token)
    return {"ok": True, "username": user}


@router.post("/logout")
def logout(response: Response):
    _no_store(response)
    s = get_settings()
    response.delete_cookie(key=s.auth_cookie_name, path="/")
    return {"ok": True}


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    s = get_settings()
    cur_u, cur_h, _ = get_auth_user(db)
    if s.auth_enabled:
        cookie = request.cookies.get(s.auth_cookie_name)
        if not verify_session_token(cookie, db=db):
            raise HTTPException(401, "يرجى تسجيل الدخول أولاً.")

    if cur_u and cur_h:
        ok, _, _ = authenticate_credentials(db, cur_u, body.current_password)
        if not ok:
            raise HTTPException(400, "كلمة المرور الحالية غير صحيحة.")

    target_user = (body.new_username or cur_u or "admin").strip()
    try:
        saved_u, new_ver = set_auth_user(db, target_user, body.new_password)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e

    token = create_session_token(saved_u, new_ver)
    _set_session_cookie(response, request, token)
    return {"ok": True, "username": saved_u, "message": "تم تحديث بيانات الدخول وتشفير كلمة المرور بنجاح."}
