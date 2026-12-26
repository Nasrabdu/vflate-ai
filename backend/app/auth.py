"""Secure password hashing (salted scrypt) & signed HttpOnly session tokens.

Credentials are NEVER stored in plaintext and NEVER committed to source control.
They are persisted in SQLite (`app_settings`: `auth:username`, `auth:password_hash`,
`auth:token_version`) and signed with a server-side key derived from the Fernet master key.

CLI usage on server (safe stdin mode — leaves no password in shell args/history):
    echo -n "my-strong-password" | python -m app.auth set-user --username admin --password-stdin
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import os
import sys
import threading
import time
from collections import deque

from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal, init_db
from .models import AppSetting
from .secrets import KEY_FILE, _get_fernet

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

_RATE_LOCK = threading.Lock()
_FAILED_BY_IP: dict[str, deque[float]] = {}
RATE_LIMIT_MAX_ATTEMPTS = 10
RATE_LIMIT_WINDOW_S = 600.0

_CACHE_LOCK = threading.Lock()
_CACHED_SIGNING_KEY: bytes | None = None
_CACHED_AUTH_USER: tuple[str, str, int] | None = None
_CACHED_AUTH_TS: float = 0.0
_AUTH_CACHE_TTL_S = 5.0


def invalidate_auth_cache() -> None:
    global _CACHED_AUTH_USER, _CACHED_AUTH_TS
    with _CACHE_LOCK:
        _CACHED_AUTH_USER = None
        _CACHED_AUTH_TS = 0.0


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    dk_b64 = base64.urlsafe_b64encode(dk).decode("ascii")
    return f"scrypt:{SCRYPT_N}:{SCRYPT_R}:{SCRYPT_P}:{salt_b64}:{dk_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not password or not stored_hash or not stored_hash.startswith("scrypt:"):
        return False
    parts = stored_hash.split(":")
    if len(parts) != 6:
        return False
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.urlsafe_b64decode(parts[4].encode("ascii"))
        expected = base64.urlsafe_b64decode(parts[5].encode("ascii"))
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except Exception:  # noqa: BLE001
        return False


def _signing_key() -> bytes:
    global _CACHED_SIGNING_KEY
    if _CACHED_SIGNING_KEY is not None:
        return _CACHED_SIGNING_KEY
    with _CACHE_LOCK:
        if _CACHED_SIGNING_KEY is not None:
            return _CACHED_SIGNING_KEY
        # Ensure master key file is initialized via secrets._get_fernet()
        _get_fernet()
        env_master = os.environ.get("VFLATE_MASTER_KEY", "").strip().encode("utf-8")
        raw_master = env_master if env_master else KEY_FILE.read_bytes().strip()
        _CACHED_SIGNING_KEY = hmac.new(raw_master, b"vflate-auth-session-v1", hashlib.sha256).digest()
        return _CACHED_SIGNING_KEY


def _get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(AppSetting, key)
    return row.value.strip() if (row and row.value) else default


def _set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def get_auth_user(db: Session | None = None, *, use_cache: bool = False) -> tuple[str, str, int]:
    """Return (username, password_hash, token_version)."""
    global _CACHED_AUTH_USER, _CACHED_AUTH_TS
    if use_cache and db is None:
        now = time.monotonic()
        with _CACHE_LOCK:
            if _CACHED_AUTH_USER is not None and (now - _CACHED_AUTH_TS) < _AUTH_CACHE_TTL_S:
                return _CACHED_AUTH_USER
    if db is not None:
        u = _get_setting(db, "auth:username", "")
        h = _get_setting(db, "auth:password_hash", "")
        v = int(_get_setting(db, "auth:token_version", "1") or "1")
        res = (u, h, v)
    else:
        with SessionLocal() as sdb:
            res = get_auth_user(sdb)
    with _CACHE_LOCK:
        _CACHED_AUTH_USER = res
        _CACHED_AUTH_TS = time.monotonic()
    return res


def set_auth_user(db: Session, username: str, password: str) -> tuple[str, int]:
    clean_user = username.strip()
    if len(clean_user) < 2 or len(clean_user) > 64:
        raise ValueError("يجب أن يكون اسم المستخدم بين 2 و 64 حرفاً.")
    if len(password) < 4 or len(password) > 128:
        raise ValueError("يجب أن تكون كلمة المرور 4 أحرف على الأقل.")

    _, _, cur_ver = get_auth_user(db)
    new_ver = cur_ver + 1
    _set_setting(db, "auth:username", clean_user)
    _set_setting(db, "auth:password_hash", hash_password(password))
    _set_setting(db, "auth:token_version", str(new_ver))
    db.commit()
    invalidate_auth_cache()
    return clean_user, new_ver


def create_session_token(username: str, token_version: int) -> str:
    ttl_s = max(300, int(get_settings().auth_session_hours) * 3600)
    payload = {
        "u": username,
        "v": int(token_version),
        "exp": int(time.time()) + ttl_s,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = base64.urlsafe_b64encode(
        hmac.new(_signing_key(), body.encode("ascii"), hashlib.sha256).digest()
    ).decode("ascii")
    return f"{body}.{sig}"


def verify_session_token(token: str | None, db: Session | None = None) -> str | None:
    """Return authenticated username if token is valid, unexpired, and matches current token_version."""
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    body, sig = parts
    try:
        expected_sig = base64.urlsafe_b64encode(
            hmac.new(_signing_key(), body.encode("ascii"), hashlib.sha256).digest()
        ).decode("ascii")
        if not hmac.compare_digest(sig, expected_sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        u = str(payload.get("u") or "")
        v = int(payload.get("v", -1))
        cur_u, cur_h, cur_v = get_auth_user(db, use_cache=(db is None))
        if not cur_u or not cur_h:
            return None
        if v != cur_v or not hmac.compare_digest(u.lower(), cur_u.lower()):
            return None
        return cur_u
    except Exception:  # noqa: BLE001
        return None


def authenticate_credentials(db: Session, username: str, password: str) -> tuple[bool, str, int]:
    cur_u, cur_h, cur_v = get_auth_user(db)
    if not cur_u or not cur_h:
        return False, "", 0
    user_ok = hmac.compare_digest((username or "").strip().lower(), cur_u.lower())
    pass_ok = verify_password(password or "", cur_h)
    if user_ok and pass_ok:
        return True, cur_u, cur_v
    return False, "", 0


# ---------------------------------------------------------------------------
# In-memory sliding-window brute-force guard
# ---------------------------------------------------------------------------
def is_rate_limited(ip: str) -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        q = _FAILED_BY_IP.get(ip)
        if not q:
            return False
        while q and now - q[0] > RATE_LIMIT_WINDOW_S:
            q.popleft()
        return len(q) >= RATE_LIMIT_MAX_ATTEMPTS


def record_failed_attempt(ip: str) -> None:
    now = time.monotonic()
    with _RATE_LOCK:
        q = _FAILED_BY_IP.setdefault(ip, deque())
        while q and now - q[0] > RATE_LIMIT_WINDOW_S:
            q.popleft()
        q.append(now)


def clear_failed_attempts(ip: str) -> None:
    with _RATE_LOCK:
        _FAILED_BY_IP.pop(ip, None)


def _cli() -> None:
    parser = argparse.ArgumentParser(description="Vflate Auth CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_set = sub.add_parser("set-user", help="Create or update login credentials (salted scrypt hash)")
    p_set.add_argument("--username", required=True, help="Login username")
    p_set.add_argument("--password-stdin", action="store_true", help="Read password from stdin")
    args = parser.parse_args()

    init_db()
    if args.cmd == "set-user":
        if args.password_stdin:
            pw = sys.stdin.read().strip("\r\n")
        else:
            pw = getpass.getpass("Password: ")
        with SessionLocal() as db:
            u, ver = set_auth_user(db, args.username, pw)
        print(f"Credentials saved securely (scrypt) for user '{u}' (session version={ver}).")


if __name__ == "__main__":
    _cli()
