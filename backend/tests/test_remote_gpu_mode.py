"""Tests for OCR_MODE (cloud_only vs hybrid) and Remote Local-GPU Bridge."""
from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import SessionLocal, init_db
from app.main import app
from app.models import Document, Page, Task
from app.ocr.base import OCRLine, build_ocr_result, split_line_to_words
from app.routers import remote_gpu
from app.secrets import set_ocr_mode
from app.worker import handle_ingest, handle_process_page
from tests.test_pipeline import _make_synthetic_scanned_pdf


def run_remote_gpu_mode_test() -> None:
    init_db()
    client = TestClient(app)

    # Save initial mode so we restore cleanly at the end
    initial = client.get("/api/v1/system/ocr-mode").json()["mode"]
    try:
        # 1) Switch to cloud_only (VPS API-only mode)
        r = client.put("/api/v1/system/ocr-mode", json={"mode": "cloud_only"})
        assert r.status_code == 200 and r.json()["mode"] == "cloud_only"

        engs = client.get("/api/v1/engines").json()
        assert engs["ocr_mode"] == "cloud_only"
        ids = [e["id"] for e in engs["engines"]]
        assert "gemini_hybrid" in ids and "google_vision" in ids and "azure_read" in ids
        assert "surya" not in ids and "qari_hybrid" not in ids

        # 2) Rotate remote GPU token & switch to hybrid mode
        rot = client.post("/api/v1/system/remote-gpu-token/rotate")
        assert rot.status_code == 200
        token = rot.json()["token"]
        assert token.startswith("vflate_gpu_")

        r2 = client.put("/api/v1/system/ocr-mode", json={"mode": "hybrid"})
        assert r2.status_code == 200 and r2.json()["mode"] == "hybrid"

        # Unauthorized heartbeat fails
        bad = client.post(
            "/api/v1/remote-gpu/heartbeat",
            json={"worker_id": "test-pc-1", "hostname": "pc", "gpu_name": "RTX Test", "engines": ["surya"]},
            headers={"X-Worker-Token": "wrong"},
        )
        assert bad.status_code == 401

        # Authorized heartbeat registers remote GPU worker
        ok = client.post(
            "/api/v1/remote-gpu/heartbeat",
            json={
                "worker_id": "test-pc-1",
                "hostname": "my-pc",
                "gpu_name": "RTX 4060 Test",
                "engines": ["surya", "qari_hybrid"],
            },
            headers={"X-Worker-Token": token},
        )
        assert ok.status_code == 200 and ok.json()["active"] is True

        engs_h = client.get("/api/v1/engines").json()
        assert engs_h["ocr_mode"] == "hybrid"
        surya_e = next(e for e in engs_h["engines"] if e["id"] == "surya")
        assert surya_e["available"] is True

        # 3) Full remote GPU claim -> image -> complete flow
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = _make_synthetic_scanned_pdf(Path(tmpdir) / "remote_gpu_test.pdf", include_spread=False)
            raw = pdf_path.read_bytes()
            u_id = client.post("/api/v1/uploads/init", json={"filename": "t.pdf", "size_bytes": len(raw)}).json()["upload_id"]
            assert client.put(f"/api/v1/uploads/{u_id}/chunks/0", content=raw).status_code == 200
            assert client.post(f"/api/v1/uploads/{u_id}/complete").status_code == 200
            doc_id = client.post(
                "/api/v1/documents",
                json={"upload_id": u_id, "title": "Remote GPU Test", "settings": {"preset": "flat", "ocr_engine": "surya"}},
            ).json()["id"]

            try:
                with SessionLocal() as db:
                    t_ing = db.query(Task).filter(Task.document_id == doc_id, Task.kind == "ingest").first()
                    handle_ingest(t_ing)
                    t_ing.status = "done"
                    db.commit()
                    p0 = db.query(Page).filter(Page.document_id == doc_id).first()
                    p0_id = p0.id

                run_r = client.post(
                    f"/api/v1/documents/{doc_id}/run-ocr",
                    json={"ocr_engine": "surya", "scope": "selected", "page_ids": [p0_id]},
                )
                assert run_r.status_code == 200, run_r.text

                with SessionLocal() as db:
                    t_proc = db.query(Task).filter(Task.document_id == doc_id, Task.kind == "process_page").first()
                    handle_process_page(t_proc)
                    t_proc.status = "done"
                    db.commit()

                claim_r = client.post(
                    "/api/v1/remote-gpu/claim",
                    json={"worker_id": "test-pc-1", "engines": ["surya"], "limit": 2},
                    headers={"X-Worker-Token": token},
                )
                assert claim_r.status_code == 200
                tasks = claim_r.json()["tasks"]
                assert len(tasks) == 1 and tasks[0]["engine"] == "surya"
                tid = tasks[0]["task_id"]

                img_r = client.get(f"/api/v1/remote-gpu/tasks/{tid}/image", headers={"X-Worker-Token": token})
                assert img_r.status_code == 200 and len(img_r.content) > 200

                bbox = [0.1, 0.1, 0.9, 0.2]
                res = build_ocr_result(
                    [OCRLine(text="نص من كرت الشاشة المحلي", bbox=bbox, confidence=0.98, rtl=True, words=split_line_to_words("نص من كرت الشاشة المحلي", bbox, 0.98))],
                    engine="surya",
                )
                comp_r = client.post(
                    f"/api/v1/remote-gpu/tasks/{tid}/complete",
                    json={"worker_id": "test-pc-1", "result": res.to_dict(), "elapsed_s": 0.42},
                    headers={"X-Worker-Token": token},
                )
                assert comp_r.status_code == 200

                detail = client.get(f"/api/v1/pages/{p0_id}").json()
                assert detail["status"] == "done"
                assert "كرت الشاشة المحلي" in detail["raw_text"]
                assert detail["ocr_engine"] == "surya"
            finally:
                client.delete(f"/api/v1/documents/{doc_id}")

        print("ALL REMOTE GPU + OCR_MODE TESTS PASSED!")
    finally:
        with remote_gpu._workers_lock:
            remote_gpu._remote_workers.pop("test-pc-1", None)
        with SessionLocal() as db:
            set_ocr_mode(db, initial)


if __name__ == "__main__":
    run_remote_gpu_mode_test()
