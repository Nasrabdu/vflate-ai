"""End-to-end authentication tests: salted scrypt hashing, HttpOnly cookie guard, password rotation, logout."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.auth import get_auth_user, hash_password, set_auth_user, verify_password
from app.config import get_settings
from app.db import SessionLocal, init_db
from app.main import app
from app.models import AppSetting


def run_auth_test() -> None:
    init_db()
    s = get_settings()
    prev_enabled = s.auth_enabled
    with SessionLocal() as db:
        prev_u, prev_h, prev_v = get_auth_user(db)

    try:
        # 1) Verify scrypt hashing uses unique random salts and never stores plaintext
        h1 = hash_password("test_secret_123")
        h2 = hash_password("test_secret_123")
        assert h1.startswith("scrypt:") and h1 != h2
        assert "test_secret_123" not in h1
        assert verify_password("test_secret_123", h1)
        assert not verify_password("wrong", h1)

        with SessionLocal() as db:
            set_auth_user(db, "testadmin", "initpass")

        s.auth_enabled = True
        client = TestClient(app)

        # 2) Public health & auth/status work, protected endpoints return 401
        assert client.get("/api/v1/health").status_code == 200
        st = client.get("/api/v1/auth/status")
        assert st.status_code == 200 and st.json()["auth_enabled"] is True and st.json()["authenticated"] is False
        assert client.get("/api/v1/documents").status_code == 401
        assert client.get("/api/v1/engines").status_code == 401
        assert client.get("/api/v1/api-keys").status_code == 401

        # 3) Wrong password returns 401
        bad = client.post("/api/v1/auth/login", json={"username": "testadmin", "password": "wrong"})
        assert bad.status_code == 401

        # 4) Valid login sets HttpOnly cookie and grants access
        ok = client.post("/api/v1/auth/login", json={"username": "testadmin", "password": "initpass"})
        assert ok.status_code == 200 and ok.json()["ok"] is True
        set_cookie_hdr = ok.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie_hdr and "samesite=lax" in set_cookie_hdr
        old_cookie = ok.cookies.get(s.auth_cookie_name)
        assert old_cookie

        assert client.get("/api/v1/auth/status").json()["authenticated"] is True
        assert client.get("/api/v1/documents").status_code == 200
        assert client.get("/api/v1/engines").status_code == 200

        # 5) Changing password invalidates old session token & keeps current session active
        ch = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "initpass", "new_username": "testadmin", "new_password": "newstrongpass"},
        )
        assert ch.status_code == 200
        assert client.get("/api/v1/documents").status_code == 200

        stale_client = TestClient(app)
        stale_client.cookies.set(s.auth_cookie_name, old_cookie)
        assert stale_client.get("/api/v1/documents").status_code == 401

        # 6) Logout clears cookie and locks endpoints again
        lo = client.post("/api/v1/auth/logout")
        assert lo.status_code == 200
        assert client.get("/api/v1/documents").status_code == 401

        print("ALL AUTHENTICATION & SCRYPT SECURITY TESTS PASSED!")
    finally:
        s.auth_enabled = prev_enabled
        with SessionLocal() as db:
            for k, v in (("auth:username", prev_u), ("auth:password_hash", prev_h), ("auth:token_version", str(prev_v))):
                row = db.get(AppSetting, k)
                if not v and row:
                    db.delete(row)
                elif v:
                    if row:
                        row.value = v
                    else:
                        db.add(AppSetting(key=k, value=v))
            db.commit()


if __name__ == "__main__":
    run_auth_test()
