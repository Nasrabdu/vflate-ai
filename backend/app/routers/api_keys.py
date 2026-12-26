"""Secure API key management endpoints (encrypted at rest, never echoed in plaintext)."""
from __future__ import annotations

from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..secrets import (
    GEMINI_MODELS,
    MISTRAL_OCR_MODELS,
    OPENROUTER_MODELS,
    delete_secret,
    get_azure_docintel_credentials,
    get_gemini_api_key,
    get_gemini_model,
    get_google_vision_api_key,
    get_mistral_api_key,
    get_mistral_ocr_model,
    get_openrouter_api_key,
    get_openrouter_model,
    mask_secret,
    resolve_secret,
    set_plain_setting,
    set_secret,
)

router = APIRouter(prefix="/api/v1/api-keys", tags=["api-keys"])
ProviderId = Literal["mistral_ocr", "openrouter", "gemini", "google_vision", "azure_read"]


class SaveApiKeyIn(BaseModel):
    api_key: str | None = None
    model: str | None = None
    endpoint: str | None = None
    verify: bool = False


class TestApiKeyIn(BaseModel):
    api_key: str | None = None
    model: str | None = None
    endpoint: str | None = None


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"


def _build_status(db: Session) -> dict:
    s = get_settings()
    mis_val, mis_src, mis_upd = resolve_secret("mistral_api_key", s.mistral_api_key, db=db)
    or_val, or_src, or_upd = resolve_secret("openrouter_api_key", s.openrouter_api_key, db=db)
    gem_val, gem_src, gem_upd = resolve_secret("gemini_api_key", s.gemini_api_key, db=db)
    gv_val, gv_src, gv_upd = resolve_secret("google_vision_api_key", s.google_vision_api_key, db=db)
    az_key, az_src, az_upd = resolve_secret("azure_docintel_key", s.azure_docintel_key, db=db)
    az_endpoint, _ = get_azure_docintel_credentials(db=db)

    return {
        "encrypted_at_rest": True,
        "encryption_alg": "Fernet (AES-128 + HMAC-SHA256)",
        "gemini_models": GEMINI_MODELS,
        "mistral_models": MISTRAL_OCR_MODELS,
        "openrouter_models": OPENROUTER_MODELS,
        "providers": {
            "mistral_ocr": {
                "configured": bool(mis_val),
                "source": mis_src,
                "masked_key": mask_secret(mis_val),
                "model": get_mistral_ocr_model(db=db),
                "updated_at": mis_upd,
            },
            "openrouter": {
                "configured": bool(or_val),
                "source": or_src,
                "masked_key": mask_secret(or_val),
                "model": get_openrouter_model(db=db),
                "updated_at": or_upd,
            },
            "gemini": {
                "configured": bool(gem_val),
                "source": gem_src,
                "masked_key": mask_secret(gem_val),
                "model": get_gemini_model(db=db),
                "updated_at": gem_upd,
            },
            "google_vision": {
                "configured": bool(gv_val),
                "source": gv_src,
                "masked_key": mask_secret(gv_val),
                "updated_at": gv_upd,
            },
            "azure_read": {
                "configured": bool(az_key and az_endpoint),
                "source": az_src if (az_key and az_endpoint) else "none",
                "masked_key": mask_secret(az_key),
                "endpoint": az_endpoint,
                "updated_at": az_upd,
            },
        },
    }


def _extract_google_err(resp: httpx.Response, secret_key: str) -> str:
    msg = ""
    try:
        data = resp.json()
        err = data.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or "")
    except Exception:  # noqa: BLE001
        msg = (resp.text or "")[:240]
    if secret_key and secret_key in msg:
        msg = msg.replace(secret_key, "***")
    return msg.strip()[:260]


def _verify_gemini(api_key: str, model: str) -> tuple[bool, str]:
    from ..ocr.cloud_providers import gemini_endpoint_urls, gemini_model_candidates

    key = api_key.strip()
    if not key:
        return False, "لم يتم إدخال مفتاح Gemini API."
    mdl = (model or "gemini-3.5-flash-lite").strip()
    candidates = gemini_model_candidates(mdl)
    ping_body = {"contents": [{"role": "user", "parts": [{"text": "ping"}]}]}

    last_status = 0
    last_msg = ""
    saw_geo_block = False
    saw_vertex_disabled = False
    saw_auth_error = False

    try:
        with httpx.Client(timeout=20.0) as client:
            for cand in candidates:
                for backend_name, url in gemini_endpoint_urls(key, cand, "countTokens"):
                    resp = client.post(
                        url,
                        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                        json=ping_body,
                    )
                    last_status = resp.status_code
                    if resp.status_code == 200:
                        via = "Vertex AI" if backend_name.startswith("vertex") else "Google AI Studio"
                        if cand == mdl:
                            return True, f"المفتاح صالح ومتصل بنجاح عبر {via} بنموذج {cand} (0 توكن للاختبار)."
                        return (
                            True,
                            f"المفتاح صالح ومتصل عبر {via} (سيُستخدم النموذج {cand} تلقائياً).",
                        )

                    gmsg = _extract_google_err(resp, key)
                    low = gmsg.lower()
                    if gmsg:
                        last_msg = gmsg
                    if "user location is not supported" in low:
                        saw_geo_block = True
                        continue
                    if "has not been used in project" in low or "is disabled" in low:
                        saw_vertex_disabled = True
                        continue
                    if resp.status_code == 429:
                        return True, f"المفتاح صالح لكنه وصل للحد المؤقت للطلبات (HTTP 429): {gmsg}"
                    if resp.status_code in (401, 403) or "api key not valid" in low:
                        saw_auth_error = True
                        continue
                    if resp.status_code == 404:
                        continue

        if saw_geo_block:
            extra = (
                " كما أن خدمة Vertex AI (aiplatform.googleapis.com) غير مفعّلة في مشروع Google Cloud."
                if saw_vertex_disabled
                else ""
            )
            return (
                False,
                "مفتاحك سليم لكن Google AI Studio يرفض موقع السيرفر الحالي (User location is not supported للطبقة المجانية في أوروبا/هولندا)."
                f"{extra} الحل الرسمي: فعّل الفوترة (Billing) أو فعّل Vertex AI API في Google Cloud Console، أو استخدم Google Cloud Vision / Azure، أو اربط جهازك المحلي بالوضع الهجين.",
            )
        if saw_auth_error:
            return False, f"مفتاح Gemini API غير صالح أو لا يملك صلاحية الوصول ({last_msg or f'HTTP {last_status}'})."
        if last_status == 404:
            return False, f"النموذج ({mdl}) غير متاح لهذا المفتاح — جرّب gemini-3.5-flash-lite. ({last_msg})"
        return False, f"استجابة غير متوقعة من Gemini (HTTP {last_status}): {last_msg}"
    except httpx.TimeoutException:
        return False, "انتهت مهلة الاتصال بخادم Gemini — تحقق من الإنترنت."
    except Exception as e:  # noqa: BLE001
        return False, f"تعذّر الاتصال بخادم Gemini: {type(e).__name__}"


def _verify_mistral(api_key: str) -> tuple[bool, str]:
    key = api_key.strip()
    if not key:
        return False, "لم يتم إدخال مفتاح Mistral API."
    url = "https://api.mistral.ai/v1/models"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, headers={"Authorization": f"Bearer {key}"})
        if resp.status_code == 200:
            data = resp.json()
            ids = {str(m.get("id") or "") for m in (data.get("data") or []) if isinstance(m, dict)}
            has_ocr = any("ocr" in mid for mid in ids)
            if has_ocr:
                return True, "مفتاح Mistral OCR صالح ومتصل بنجاح من سيرفرك في أوروبا (0 توكن للاختبار)."
            return True, "مفتاح Mistral API صالح ومتصل بنجاح (0 توكن للاختبار)."
        if resp.status_code in (401, 403):
            return False, "مفتاح Mistral API غير صالح أو تم إلغاؤه."
        return False, f"استجابة غير متوقعة من Mistral (HTTP {resp.status_code})."
    except httpx.TimeoutException:
        return False, "انتهت مهلة الاتصال بخادم Mistral — تحقق من الإنترنت."
    except Exception as e:  # noqa: BLE001
        return False, f"تعذّر الاتصال بخادم Mistral: {type(e).__name__}"


def _verify_openrouter(api_key: str, model: str) -> tuple[bool, str]:
    key = api_key.strip()
    if not key:
        return False, "لم يتم إدخال مفتاح OpenRouter API."
    url = "https://openrouter.ai/api/v1/auth/key"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, headers={"Authorization": f"Bearer {key}"})
        if resp.status_code == 200:
            info = (resp.json() or {}).get("data") or {}
            is_free = bool(info.get("is_free_tier"))
            tier_lbl = "حساب مجاني" if is_free else "حساب رصيد فعّال"
            return True, f"مفتاح OpenRouter صالح ومتصل بنجاح ({tier_lbl} — النموذج: {model})."
        if resp.status_code in (401, 403):
            return False, "مفتاح OpenRouter غير صالح — تأكد من نسخه كاملاً (يبدأ عادةً بـ sk-or-v1-...)."
        return False, f"استجابة غير متوقعة من OpenRouter (HTTP {resp.status_code})."
    except httpx.TimeoutException:
        return False, "انتهت مهلة الاتصال بخادم OpenRouter — تحقق من الإنترنت."
    except Exception as e:  # noqa: BLE001
        return False, f"تعذّر الاتصال بخادم OpenRouter: {type(e).__name__}"


def _verify_google_vision(api_key: str) -> tuple[bool, str]:
    key = api_key.strip()
    if not key:
        return False, "لم يتم إدخال مفتاح Google Cloud Vision."
    # Lightweight empty request check: invalid keys get 400/403 API_KEY_INVALID, valid keys return 200 empty responses
    url = "https://vision.googleapis.com/v1/images:annotate"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers={"X-Goog-Api-Key": key}, json={"requests": []})
        if resp.status_code == 200:
            return True, "مفتاح Google Cloud Vision صالح ومتصل بنجاح."
        if resp.status_code in (400, 401, 403):
            txt = resp.text.lower()
            if "api key" in txt or "permission" in txt or "not enabled" in txt or resp.status_code in (401, 403):
                return False, "المفتاح غير صالح أو خدمة Cloud Vision غير مفعّلة في مشروعك."
        return False, f"فشل التحقق من Google Vision (HTTP {resp.status_code})."
    except Exception as e:  # noqa: BLE001
        return False, f"تعذّر الاتصال بخادم Google Vision: {type(e).__name__}"


def _verify_azure(endpoint: str, api_key: str) -> tuple[bool, str]:
    ep = endpoint.strip().rstrip("/")
    key = api_key.strip()
    if not ep.startswith("https://"):
        return False, "يجب أن يبدأ رابط Azure Endpoint بـ https://"
    if not key:
        return False, "لم يتم إدخال مفتاح Azure Document Intelligence."
    url = f"{ep}/documentintelligence/info?api-version=2024-11-30"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(url, headers={"Ocp-Apim-Subscription-Key": key})
            if resp.status_code == 404:
                resp = client.get(
                    f"{ep}/formrecognizer/info?api-version=2023-07-31",
                    headers={"Ocp-Apim-Subscription-Key": key},
                )
        if resp.status_code == 200:
            return True, "تم التحقق من اتصال Azure Document Intelligence بنجاح."
        if resp.status_code in (401, 403):
            return False, "مفتاح Azure غير صالح أو لا يطابق الرابط المحدد."
        return False, f"استجابة غير متوقعة من Azure (HTTP {resp.status_code})."
    except Exception as e:  # noqa: BLE001
        return False, f"تعذّر الاتصال بخادم Azure: {type(e).__name__}"


@router.get("")
def get_api_keys(response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    return _build_status(db)


@router.put("/{provider}")
def save_api_key(provider: ProviderId, body: SaveApiKeyIn, response: Response, db: Session = Depends(get_db)):
    _no_store(response)

    if provider == "mistral_ocr":
        key = (body.api_key or "").strip()
        model = (body.model or "").strip() or get_mistral_ocr_model(db=db)
        if not key and not body.model:
            raise HTTPException(400, "يرجى إدخال مفتاح Mistral API أو اختيار نموذج.")
        if key and len(key) < 12:
            raise HTTPException(400, "مفتاح Mistral قصير جداً — تأكد من نسخه كاملاً.")
        if body.verify:
            eff_key = key or get_mistral_api_key(db=db)
            ok, msg = _verify_mistral(eff_key)
            if not ok:
                raise HTTPException(400, msg)
        if key:
            set_secret(db, "mistral_api_key", key)
        if body.model and body.model.strip():
            set_plain_setting(db, "mistral_ocr_model", body.model.strip())

    elif provider == "openrouter":
        key = (body.api_key or "").strip()
        model = (body.model or "").strip() or get_openrouter_model(db=db)
        if not key and not body.model:
            raise HTTPException(400, "يرجى إدخال مفتاح OpenRouter API أو اختيار نموذج.")
        if key and len(key) < 12:
            raise HTTPException(400, "مفتاح OpenRouter قصير جداً — تأكد من نسخه كاملاً.")
        if body.verify:
            eff_key = key or get_openrouter_api_key(db=db)
            ok, msg = _verify_openrouter(eff_key, model)
            if not ok:
                raise HTTPException(400, msg)
        if key:
            set_secret(db, "openrouter_api_key", key)
        if body.model and body.model.strip():
            set_plain_setting(db, "openrouter_model", body.model.strip())

    elif provider == "gemini":
        key = (body.api_key or "").strip()
        model = (body.model or "").strip() or get_gemini_model(db=db)
        if not key and not body.model:
            raise HTTPException(400, "يرجى إدخال مفتاح Gemini API أو اختيار نموذج.")
        if key and len(key) < 12:
            raise HTTPException(400, "مفتاح API قصير جداً — تأكد من نسخه كاملاً.")
        if body.verify:
            eff_key = key or get_gemini_api_key(db=db)
            ok, msg = _verify_gemini(eff_key, model)
            if not ok:
                raise HTTPException(400, msg)
        if key:
            set_secret(db, "gemini_api_key", key)
        if body.model and body.model.strip():
            set_plain_setting(db, "gemini_model", body.model.strip())

    elif provider == "google_vision":
        key = (body.api_key or "").strip()
        if len(key) < 12:
            raise HTTPException(400, "يرجى إدخال مفتاح Google Cloud Vision صالح.")
        if body.verify:
            ok, msg = _verify_google_vision(key)
            if not ok:
                raise HTTPException(400, msg)
        set_secret(db, "google_vision_api_key", key)

    elif provider == "azure_read":
        cur_ep, cur_key = get_azure_docintel_credentials(db=db)
        ep = (body.endpoint or cur_ep or "").strip().rstrip("/")
        key = (body.api_key or cur_key or "").strip()
        if not ep.startswith("https://"):
            raise HTTPException(400, "يجب أن يبدأ رابط Azure Endpoint بـ https://")
        if len(key) < 12:
            raise HTTPException(400, "يرجى إدخال مفتاح Azure صالح.")
        if body.verify:
            ok, msg = _verify_azure(ep, key)
            if not ok:
                raise HTTPException(400, msg)
        set_plain_setting(db, "azure_docintel_endpoint", ep)
        if body.api_key and body.api_key.strip():
            set_secret(db, "azure_docintel_key", body.api_key.strip())

    return _build_status(db)


@router.post("/{provider}/test")
def test_api_key(provider: ProviderId, body: TestApiKeyIn, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    if provider == "mistral_ocr":
        key = (body.api_key or "").strip() or get_mistral_api_key(db=db)
        model = (body.model or "").strip() or get_mistral_ocr_model(db=db)
        ok, msg = _verify_mistral(key)
        return {"ok": ok, "message": msg, "model": model}
    if provider == "openrouter":
        key = (body.api_key or "").strip() or get_openrouter_api_key(db=db)
        model = (body.model or "").strip() or get_openrouter_model(db=db)
        ok, msg = _verify_openrouter(key, model)
        return {"ok": ok, "message": msg, "model": model}
    if provider == "gemini":
        key = (body.api_key or "").strip() or get_gemini_api_key(db=db)
        model = (body.model or "").strip() or get_gemini_model(db=db)
        ok, msg = _verify_gemini(key, model)
        return {"ok": ok, "message": msg, "model": model}
    if provider == "google_vision":
        key = (body.api_key or "").strip() or get_google_vision_api_key(db=db)
        ok, msg = _verify_google_vision(key)
        return {"ok": ok, "message": msg}
    if provider == "azure_read":
        cur_ep, cur_key = get_azure_docintel_credentials(db=db)
        ep = (body.endpoint or "").strip() or cur_ep
        key = (body.api_key or "").strip() or cur_key
        ok, msg = _verify_azure(ep, key)
        return {"ok": ok, "message": msg}
    raise HTTPException(400, "مزود غير معروف")


@router.delete("/{provider}")
def remove_api_key(provider: ProviderId, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    if provider == "mistral_ocr":
        delete_secret(db, "mistral_api_key")
    elif provider == "openrouter":
        delete_secret(db, "openrouter_api_key")
    elif provider == "gemini":
        delete_secret(db, "gemini_api_key")
    elif provider == "google_vision":
        delete_secret(db, "google_vision_api_key")
    elif provider == "azure_read":
        delete_secret(db, "azure_docintel_key")
        set_plain_setting(db, "azure_docintel_endpoint", "")
    return _build_status(db)
