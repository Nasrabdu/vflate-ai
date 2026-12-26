"""Encrypted-at-rest secret storage for Cloud OCR API keys.

Keys added via the frontend UI are encrypted using Fernet (AES-128-CBC + HMAC-SHA256)
before being stored in `app_settings` (`secret:<name>`). Raw keys are NEVER returned
to clients, NEVER logged, and work dynamically across both API and worker processes
without requiring a server restart.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets as py_secrets
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from .config import BASE_DIR, get_settings
from .db import SessionLocal
from .models import AppSetting

ENC_PREFIX = "enc:v1:"
KEY_FILE = BASE_DIR / "data" / ".secrets.key"

_fernet_lock = threading.Lock()
_fernet_instance: Fernet | None = None

GEMINI_MODELS = [
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash Lite (الأسرع والأوفر — موصى به)"},
    {"id": "gemini-3.5-flash", "label": "Gemini 3.5 Flash (توازن عالٍ ودقة ممتازة)"},
    {"id": "gemini-3.1-flash-lite", "label": "Gemini 3.1 Flash Lite (احتياطي سريع)"},
    {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash (للمشاريع القديمة / Vertex AI)"},
    {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro (أقصى دقة للمخطوطات المعقدة)"},
]

MISTRAL_OCR_MODELS = [
    {"id": "mistral-ocr-latest", "label": "Mistral OCR Latest (الأحدث — ممتاز للعربي والجداول)"},
    {"id": "mistral-ocr-2505", "label": "Mistral OCR 2505 (إصدار مستقر)"},
]

OPENROUTER_MODELS = [
    {"id": "particle-ai/particle-1:free", "label": "Particle-1 Vision (مجاني 100% + تبديل تلقائي بين النماذج المجانية)"},
    {"id": "google/gemma-4-31b-it:free", "label": "Google Gemma 4 31B (مجاني 100% — قوي بالعربي)"},
    {"id": "google/gemma-4-26b-a4b-it:free", "label": "Google Gemma 4 26B (مجاني 100% — سريع)"},
    {"id": "qwen/qwen4-35b-a3b", "label": "Qwen 4 35B Vision (مدفوع أرخص نموذج — ~3 سنت لكل 1,000 صفحة)"},
    {"id": "google/gemma-4-31b-it", "label": "Google Gemma 4 31B (مدفوع اقتصادي وسريع بلا حدود 429)"},
    {"id": "google/gemini-2.5-flash-lite", "label": "Google Gemini 2.5 Flash Lite (مدفوع اقتصادي — ممتاز للعربي)"},
    {"id": "google/gemini-3.1-flash-lite", "label": "Google Gemini 3.1 Flash Lite (مدفوع سريع وموفر)"},
    {"id": "google/gemini-3.5-flash-lite", "label": "Google Gemini 3.5 Flash Lite (مدفوع — أعلى دقة عربية بدون حظر أوروبا)"},
]


def _derive_fernet_key(raw: str) -> bytes:
    """Accept either a valid Fernet key or derive a deterministic 32-byte key from a passphrase."""
    b = raw.strip().encode("utf-8")
    try:
        Fernet(b)
        return b
    except Exception:  # noqa: BLE001
        digest = hashlib.sha256(b).digest()
        return base64.urlsafe_b64encode(digest)


def _get_fernet() -> Fernet:
    global _fernet_instance
    if _fernet_instance is not None:
        return _fernet_instance
    with _fernet_lock:
        if _fernet_instance is not None:
            return _fernet_instance

        env_master = os.environ.get("VFLATE_MASTER_KEY", "").strip()
        if env_master:
            key_bytes = _derive_fernet_key(env_master)
        else:
            KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
            if KEY_FILE.exists():
                key_bytes = KEY_FILE.read_bytes().strip()
            else:
                key_bytes = Fernet.generate_key()
                tmp = KEY_FILE.with_suffix(".key.tmp")
                tmp.write_bytes(key_bytes)
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
                os.replace(tmp, KEY_FILE)
                try:
                    os.chmod(KEY_FILE, 0o600)
                except OSError:
                    pass
        _fernet_instance = Fernet(key_bytes)
        return _fernet_instance


def encrypt_value(plaintext: str) -> str:
    token = _get_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{ENC_PREFIX}{token}"


def decrypt_value(stored: str) -> str:
    if not stored:
        return ""
    if not stored.startswith(ENC_PREFIX):
        return stored
    token = stored[len(ENC_PREFIX) :].encode("ascii")
    try:
        return _get_fernet().decrypt(token).decode("utf-8")
    except InvalidToken:
        return ""


def mask_secret(raw: str) -> str:
    v = (raw or "").strip()
    if not v:
        return ""
    if len(v) <= 8:
        return "••••" + v[-2:]
    return f"{v[:4]}••••••{v[-4:]}"


def _db_key(name: str) -> str:
    return f"secret:{name}"


def set_secret(db: Session, name: str, plaintext: str) -> None:
    clean = plaintext.strip()
    if not clean:
        delete_secret(db, name)
        return
    enc = encrypt_value(clean)
    k = _db_key(name)
    row = db.get(AppSetting, k)
    if row:
        row.value = enc
    else:
        db.add(AppSetting(key=k, value=enc))
    db.commit()


def set_plain_setting(db: Session, name: str, value: str) -> None:
    k = f"cfg:{name}"
    clean = value.strip()
    row = db.get(AppSetting, k)
    if not clean:
        if row:
            db.delete(row)
            db.commit()
        return
    if row:
        row.value = clean[:500]
    else:
        db.add(AppSetting(key=k, value=clean[:500]))
    db.commit()


def get_plain_setting(db: Session, name: str, default: str = "") -> str:
    row = db.get(AppSetting, f"cfg:{name}")
    if row and row.value.strip():
        return row.value.strip()
    return default


def delete_secret(db: Session, name: str) -> bool:
    row = db.get(AppSetting, _db_key(name))
    if row:
        db.delete(row)
        db.commit()
        return True
    return False


def get_saved_secret_row(db: Session, name: str) -> tuple[str, str | None]:
    """Return (decrypted_value, updated_at_iso) for a UI-saved secret only."""
    row = db.get(AppSetting, _db_key(name))
    if not row:
        return "", None
    val = decrypt_value(row.value)
    if not val:
        return "", None
    return val, row.updated_at.isoformat() if row.updated_at else None


def resolve_secret(name: str, env_fallback: str, db: Session | None = None) -> tuple[str, str, str | None]:
    """Resolve effective secret: returns (value, source: 'saved'|'env'|'none', updated_at_iso)."""
    try:
        if db is not None:
            saved, updated_at = get_saved_secret_row(db, name)
        else:
            with SessionLocal() as sdb:
                saved, updated_at = get_saved_secret_row(sdb, name)
        if saved:
            return saved, "saved", updated_at
    except Exception:  # noqa: BLE001
        pass

    env_val = (env_fallback or "").strip()
    if env_val:
        return env_val, "env", None
    return "", "none", None


# ---------------------------------------------------------------------------
# Dynamic runtime accessors used by OCR providers, router, and /api/v1/engines
# ---------------------------------------------------------------------------
def get_gemini_api_key(db: Session | None = None) -> str:
    val, _, _ = resolve_secret("gemini_api_key", get_settings().gemini_api_key, db=db)
    return val


def get_gemini_model(db: Session | None = None) -> str:
    default = get_settings().gemini_model
    try:
        if db is not None:
            return get_plain_setting(db, "gemini_model", default)
        with SessionLocal() as sdb:
            return get_plain_setting(sdb, "gemini_model", default)
    except Exception:  # noqa: BLE001
        return default


def get_google_vision_api_key(db: Session | None = None) -> str:
    val, _, _ = resolve_secret("google_vision_api_key", get_settings().google_vision_api_key, db=db)
    return val


def get_mistral_api_key(db: Session | None = None) -> str:
    val, _, _ = resolve_secret("mistral_api_key", get_settings().mistral_api_key, db=db)
    return val


def get_mistral_ocr_model(db: Session | None = None) -> str:
    default = get_settings().mistral_ocr_model
    try:
        if db is not None:
            return get_plain_setting(db, "mistral_ocr_model", default)
        with SessionLocal() as sdb:
            return get_plain_setting(sdb, "mistral_ocr_model", default)
    except Exception:  # noqa: BLE001
        return default


def get_openrouter_api_key(db: Session | None = None) -> str:
    val, _, _ = resolve_secret("openrouter_api_key", get_settings().openrouter_api_key, db=db)
    return val


def get_openrouter_model(db: Session | None = None) -> str:
    default = get_settings().openrouter_model
    try:
        if db is not None:
            return get_plain_setting(db, "openrouter_model", default)
        with SessionLocal() as sdb:
            return get_plain_setting(sdb, "openrouter_model", default)
    except Exception:  # noqa: BLE001
        return default


def get_azure_docintel_credentials(db: Session | None = None) -> tuple[str, str]:
    s = get_settings()
    key, _, _ = resolve_secret("azure_docintel_key", s.azure_docintel_key, db=db)
    try:
        if db is not None:
            endpoint = get_plain_setting(db, "azure_docintel_endpoint", s.azure_docintel_endpoint)
        else:
            with SessionLocal() as sdb:
                endpoint = get_plain_setting(sdb, "azure_docintel_endpoint", s.azure_docintel_endpoint)
    except Exception:  # noqa: BLE001
        endpoint = s.azure_docintel_endpoint
    return (endpoint or "").strip().rstrip("/"), key


VALID_OCR_MODES = ("cloud_only", "hybrid")


def _normalize_ocr_mode(raw: str | None) -> str:
    val = (raw or "").strip().lower()
    return val if val in VALID_OCR_MODES else "hybrid"


def get_ocr_mode(db: Session | None = None) -> str:
    """Resolve effective OCR execution mode: 'cloud_only' (API-only) or 'hybrid' (Local GPU + API)."""
    default = _normalize_ocr_mode(get_settings().ocr_mode)
    try:
        if db is not None:
            saved = get_plain_setting(db, "ocr_mode", "")
        else:
            with SessionLocal() as sdb:
                saved = get_plain_setting(sdb, "ocr_mode", "")
        if saved in VALID_OCR_MODES:
            return saved
    except Exception:  # noqa: BLE001
        pass
    return default


def set_ocr_mode(db: Session, mode: str) -> str:
    clean = _normalize_ocr_mode(mode)
    set_plain_setting(db, "ocr_mode", clean)
    return clean


def get_remote_gpu_token(db: Session | None = None) -> str:
    val, _, _ = resolve_secret("remote_gpu_token", get_settings().remote_gpu_token, db=db)
    return val


def rotate_remote_gpu_token(db: Session) -> str:
    token = "vflate_gpu_" + py_secrets.token_urlsafe(28)
    set_secret(db, "remote_gpu_token", token)
    return token
