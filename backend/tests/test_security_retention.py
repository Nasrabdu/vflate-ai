"""Verification tests for:
1. Encrypted-at-rest API key storage (Fernet), masking, zero plaintext leakage,
   dynamic /api/v1/engines refresh, and clean deletion.
2. 48-hour (2-day) automatic file retention & cleanup service (documents, uploads, orphan folders).
"""
from __future__ import annotations

import os
import time
from datetime import timedelta

from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import SessionLocal, init_db
from app.main import app
from app.models import AppSetting, Document, Upload, utcnow
from app.secrets import ENC_PREFIX, get_gemini_api_key, get_google_vision_api_key
from app.services.retention import cleanup_expired_storage
from app.storage import doc_prefix, get_storage, source_key, upload_dir


def run_security_and_retention_tests() -> None:
    init_db()
    client = TestClient(app)

    print("1) Checking default 48-hour retention config & /api/v1/storage/status...")
    assert get_settings().document_ttl_hours == 48, f"Expected 48h TTL, got {get_settings().document_ttl_hours}"
    st_r = client.get("/api/v1/storage/status")
    assert st_r.status_code == 200, st_r.text
    assert st_r.json()["retention_hours"] == 48
    assert st_r.json()["retention_days"] == 2.0

    eng_r = client.get("/api/v1/engines")
    assert eng_r.status_code == 200
    assert eng_r.json()["limits"]["retention_hours"] == 48

    print("2) Testing encrypted API key save, masking, no-plaintext leak, and dynamic engine update...")
    dummy_gv_key = "AIzaSyTEST_DUMMY_VISION_KEY_9876543210"
    try:
        # Save Google Vision key via frontend API (skip live network check with verify=False)
        save_r = client.put(
            "/api/v1/api-keys/google_vision",
            json={"api_key": dummy_gv_key, "verify": False},
        )
        assert save_r.status_code == 200, save_r.text
        assert "no-store" in save_r.headers.get("cache-control", "").lower()
        body = save_r.json()
        assert body["encrypted_at_rest"] is True
        gv = body["providers"]["google_vision"]
        assert gv["configured"] is True
        assert gv["source"] == "saved"
        assert gv["masked_key"].startswith("AIza") and gv["masked_key"].endswith("3210")
        # Ensure raw key is NEVER returned in HTTP response!
        assert dummy_gv_key not in save_r.text

        # Ensure DB stores ciphertext ONLY (starts with enc:v1:, never plaintext)
        with SessionLocal() as db:
            row = db.get(AppSetting, "secret:google_vision_api_key")
            assert row is not None
            assert row.value.startswith(ENC_PREFIX), f"Expected encrypted value, got {row.value[:20]}"
            assert dummy_gv_key not in row.value

        # Ensure runtime accessor decrypts cleanly & /api/v1/engines flips available=True immediately
        assert get_google_vision_api_key() == dummy_gv_key
        eng_after = client.get("/api/v1/engines").json()["engines"]
        gv_eng = next(e for e in eng_after if e["id"] == "google_vision")
        assert gv_eng["available"] is True

        # Ensure GET /api/v1/api-keys never leaks Gemini or Vision plaintext
        get_r = client.get("/api/v1/api-keys")
        assert get_r.status_code == 200
        assert dummy_gv_key not in get_r.text
        real_gem = get_gemini_api_key()
        if real_gem:
            assert real_gem not in get_r.text

        # Delete UI-saved Vision key and confirm removal
        del_r = client.delete("/api/v1/api-keys/google_vision")
        assert del_r.status_code == 200
        assert del_r.json()["providers"]["google_vision"]["source"] != "saved"
    finally:
        client.delete("/api/v1/api-keys/google_vision")

    print("3) Testing 48-hour automatic file deletion (expired deleted, fresh preserved, orphans swept)...")
    st = get_storage()
    now = utcnow()
    old_doc_id = "testolddoc48h0000000000000000001"
    fresh_doc_id = "testfreshdoc48h00000000000000002"
    old_up_id = "testoldupload48h0000000000000003"
    orphan_id = "testorphandir48h0000000000000004"

    try:
        with SessionLocal() as db:
            # Expired document (created 50 hours ago)
            old_doc = Document(
                id=old_doc_id,
                title="ملف قديم منتهي الصلاحية",
                status="ready",
                source_key=source_key(old_doc_id),
                created_at=now - timedelta(hours=50),
                expires_at=now - timedelta(hours=2),
            )
            # Fresh document (created 1 hour ago, expires in 47 hours)
            fresh_doc = Document(
                id=fresh_doc_id,
                title="ملف حديث سليم",
                status="ready",
                source_key=source_key(fresh_doc_id),
                created_at=now - timedelta(hours=1),
                expires_at=now + timedelta(hours=47),
            )
            # Expired abandoned upload (created 30 hours ago)
            old_up = Upload(
                id=old_up_id,
                filename="abandoned.pdf",
                size_bytes=1234,
                chunk_size=1024,
                total_chunks=2,
                received_chunks=[0],
                status="uploading",
                created_at=now - timedelta(hours=30),
            )
            db.add_all([old_doc, fresh_doc, old_up])
            db.commit()

        st.put_bytes(source_key(old_doc_id), b"%PDF-1.4 old-content" * 100)
        st.put_bytes(source_key(fresh_doc_id), b"%PDF-1.4 fresh-content" * 100)
        st.put_bytes(f"{upload_dir(old_up_id)}/chunk_0", b"chunkdata" * 50)

        # Orphan directory older than 48h
        orphan_file = st.path(f"docs/{orphan_id}/stale.bin")
        orphan_file.parent.mkdir(parents=True, exist_ok=True)
        orphan_file.write_bytes(b"orphan" * 100)
        old_ts = time.time() - (50 * 3600)
        os.utime(orphan_file.parent, (old_ts, old_ts))

        # Trigger cleanup via API endpoint
        clean_r = client.post("/api/v1/storage/cleanup")
        assert clean_r.status_code == 200, clean_r.text
        c_data = clean_r.json()
        assert c_data["deleted_documents"] >= 1, c_data
        assert c_data["deleted_uploads"] >= 1, c_data
        assert c_data["deleted_orphans"] >= 1, c_data
        assert c_data["freed_bytes"] > 0, c_data

        # Verify expired doc, upload, and orphan directory are GONE from DB & disk
        with SessionLocal() as db:
            assert db.get(Document, old_doc_id) is None
            assert db.get(Upload, old_up_id) is None
            assert db.get(Document, fresh_doc_id) is not None

        assert not st.path(doc_prefix(old_doc_id)).exists()
        assert not st.path(upload_dir(old_up_id)).exists()
        assert not st.path(f"docs/{orphan_id}").exists()
        assert st.exists(source_key(fresh_doc_id))

        # Verify fresh doc's expires_at is exposed in GET /api/v1/documents/{id}
        fresh_r = client.get(f"/api/v1/documents/{fresh_doc_id}")
        assert fresh_r.status_code == 200
        assert fresh_r.json()["expires_at"] is not None
    finally:
        with SessionLocal() as db:
            for did in (old_doc_id, fresh_doc_id):
                d = db.get(Document, did)
                if d:
                    db.delete(d)
            u = db.get(Upload, old_up_id)
            if u:
                db.delete(u)
            db.commit()
        st.delete_prefix(doc_prefix(old_doc_id))
        st.delete_prefix(doc_prefix(fresh_doc_id))
        st.delete_prefix(upload_dir(old_up_id))
        st.delete_prefix(f"docs/{orphan_id}")

    print("\nALL ENCRYPTED API-KEY & 48-HOUR RETENTION TESTS PASSED!")


if __name__ == "__main__":
    run_security_and_retention_tests()
