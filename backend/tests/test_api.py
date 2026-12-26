"""End-to-end FastAPI API + worker integration test:
- Upload stages pages immediately WITHOUT automatic OCR (status='imported', doc='ready')
- Page thumbnails render immediately on-the-fly before OCR
- User selects specific pages (scope='selected') OR 'all' to convert to text
- Searchable PDF builds cleanly with converted pages + untouched imported pages intact
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import fitz
from fastapi.testclient import TestClient

from app.arabic import clean_ocr_text, normalize_for_search
from app.db import SessionLocal, init_db
from app.main import app
from app.models import Document, Page, Task
from app.ocr.base import OCRLine, build_ocr_result, split_line_to_words
from app.storage import get_storage, page_key
from app.worker import _check_and_trigger_assembly, handle_assemble, handle_export, handle_ingest, handle_process_page
from tests.test_pipeline import _make_synthetic_scanned_pdf


def run_api_integration_test() -> None:
    init_db()
    client = TestClient(app)

    print("1) Checking /api/v1/health and /api/v1/engines...")
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["ok"] is True
    eng = client.get("/api/v1/engines")
    assert eng.status_code == 200 and eng.json()["limits"]["max_pages"] == 1000

    with tempfile.TemporaryDirectory() as tmpdir:
        pdf_path = _make_synthetic_scanned_pdf(Path(tmpdir) / "arabic_book.pdf", include_spread=True)
        raw_bytes = pdf_path.read_bytes()

        print("2) Testing resumable chunked upload...")
        init_r = client.post("/api/v1/uploads/init", json={"filename": "arabic_book.pdf", "size_bytes": len(raw_bytes)})
        assert init_r.status_code == 200, init_r.text
        upload_id = init_r.json()["upload_id"]

        put_r = client.put(f"/api/v1/uploads/{upload_id}/chunks/0", content=raw_bytes)
        assert put_r.status_code == 200, put_r.text

        comp_r = client.post(f"/api/v1/uploads/{upload_id}/complete")
        assert comp_r.status_code == 200 and comp_r.json()["page_count"] == 2

        print("3) Creating document (default auto_ocr=False) — verifying pages stage WITHOUT auto OCR...")
        doc_r = client.post(
            "/api/v1/documents",
            json={
                "upload_id": upload_id,
                "title": "كتاب اختبار عربي",
                "settings": {
                    "preset": "book",
                    "rtl_order": True,
                    "ocr_engine": "gemini_hybrid",
                    "languages": ["ar", "en"],
                },
            },
        )
        assert doc_r.status_code == 200, doc_r.text
        assert doc_r.json()["source_page_count"] == 2 and doc_r.json()["total_pages"] == 2
        doc_id = doc_r.json()["id"]

        # Verify single-request fast quick-import endpoint works end-to-end
        print("3b) Testing single-request /api/v1/documents/quick-import...")
        quick_r = client.post(
            "/api/v1/documents/quick-import",
            files={"file": ("quick_test.pdf", raw_bytes, "application/pdf")},
            data={"title": "كتاب سريع", "settings_json": json.dumps({"preset": "flat"})},
        )
        assert quick_r.status_code == 200, quick_r.text
        q_doc = quick_r.json()
        assert q_doc["title"] == "كتاب سريع" and q_doc["total_pages"] == 2 and q_doc["source_page_count"] == 2
        client.delete(f"/api/v1/documents/{q_doc['id']}")

        try:
            with SessionLocal() as db:
                t_ing = db.query(Task).filter(Task.document_id == doc_id, Task.kind == "ingest").first()
                assert t_ing is not None
                handle_ingest(t_ing)
                t_ing.status = "done"
                db.commit()

                doc_row = db.get(Document, doc_id)
                assert doc_row.status == "ready", f"Expected doc.status='ready' (no auto OCR), got {doc_row.status}"

                pages = db.query(Page).filter(Page.document_id == doc_id).order_by(Page.order_key).all()
                assert len(pages) == 3, f"Expected 3 pages after RTL spread split, got {len(pages)}"
                assert all(p.status == "imported" for p in pages), [p.status for p in pages]
                assert pages[1].split_side == "right" and pages[2].split_side == "left"

                # Confirm ZERO automatic process_page / ocr_page tasks were queued!
                auto_tasks = db.query(Task).filter(Task.document_id == doc_id, Task.kind.in_(["process_page", "ocr_page"])).all()
                assert len(auto_tasks) == 0, f"Expected 0 auto OCR tasks, found {len(auto_tasks)}"
                p0_id = pages[0].id

            print("4) Verifying instant page thumbnails render BEFORE any OCR...")
            pgs_r = client.get(f"/api/v1/documents/{doc_id}/pages")
            assert pgs_r.status_code == 200 and len(pgs_r.json()) == 3
            for pg in pgs_r.json():
                assert pg["status"] == "imported" and pg["has_text"] is False
                im_r = client.get(f"/api/v1/pages/{pg['id']}/image/thumb")
                assert im_r.status_code == 200 and len(im_r.content) > 500

            print("5) Selecting ONLY Page 1 via /run-ocr (scope='selected') and verifying Pages 2-3 stay untouched...")
            ocr_r = client.post(
                f"/api/v1/documents/{doc_id}/run-ocr",
                json={"ocr_engine": "gemini_hybrid", "scope": "selected", "page_ids": [p0_id]},
            )
            assert ocr_r.status_code == 200, ocr_r.text
            assert ocr_r.json()["status"] == "processing"

            with SessionLocal() as db:
                proc_tasks = (
                    db.query(Task)
                    .filter(Task.document_id == doc_id, Task.kind == "process_page", Task.status == "pending")
                    .all()
                )
                assert len(proc_tasks) == 1 and proc_tasks[0].page_id == p0_id, f"Expected ONLY page 1 queued, got {len(proc_tasks)}"
                handle_process_page(proc_tasks[0])
                proc_tasks[0].status = "done"

                # Verify pages 2 & 3 are still untouched 'imported'
                p_all = db.query(Page).filter(Page.document_id == doc_id).order_by(Page.order_key).all()
                assert p_all[1].status == "imported" and p_all[2].status == "imported"

                # Simulate OCR completion for page 1 only
                st = get_storage()
                txt = "مرحباً بكم في مكتبة المعرفة العربية 2026\nVflate PDF Studio Test"
                ocr_lines = [
                    OCRLine(
                        text=ln,
                        bbox=[0.1, 0.2 + i * 0.1, 0.9, 0.26 + i * 0.1],
                        confidence=0.96,
                        rtl=True,
                        words=split_line_to_words(ln, [0.1, 0.2 + i * 0.1, 0.9, 0.26 + i * 0.1], 0.96),
                    )
                    for i, ln in enumerate(txt.splitlines())
                ]
                res = build_ocr_result(ocr_lines, engine="gemini_hybrid")
                st.put_bytes(page_key(doc_id, p0_id, "ocr.json"), json.dumps(res.to_dict(), ensure_ascii=False).encode("utf-8"))
                p0 = db.get(Page, p0_id)
                p0.raw_text = clean_ocr_text(res.text)
                p0.search_text = normalize_for_search(p0.raw_text)
                p0.avg_confidence = 0.96
                p0.ocr_engine = "gemini_hybrid"
                p0.status = "done"
                db.commit()

                # Trigger assembly check: since active_remaining == 0, assembly should enqueue even with pages 2-3 still 'imported'!
                _check_and_trigger_assembly(db, doc_id)
                t_asm = db.query(Task).filter(Task.document_id == doc_id, Task.kind == "assemble", Task.status == "pending").first()
                assert t_asm is not None, "Assembly did not trigger after selected page finished!"
                handle_assemble(t_asm)

            print("6) Verifying Arabic search, downloadable 3-page PDF (page 1 searchable + pages 2-3 intact), and scope='all'...")
            sr = client.get(f"/api/v1/documents/{doc_id}/search", params={"q": "مكتبه المعرفه"})
            assert sr.status_code == 200 and sr.json()["total"] == 1

            dl_r = client.get(f"/api/v1/documents/{doc_id}/download")
            assert dl_r.status_code == 200 and dl_r.content.startswith(b"%PDF-")
            out_pdf = fitz.open(stream=dl_r.content, filetype="pdf")
            assert out_pdf.page_count == 3
            ar_hits = out_pdf[0].search_for("المعرفة")
            en_hits = out_pdf[0].search_for("Vflate")
            assert len(ar_hits) >= 1 and len(en_hits) >= 1
            # Verify full-height bold highlight boxes (not 0-height thin lines) & single deduplicated font
            ar_union = fitz.Rect()
            for rr in ar_hits:
                ar_union |= rr
            assert ar_union.height >= 25.0, f"Highlight box too thin ({ar_union.height:.1f}pt)!"
            assert len(out_pdf[0].get_fonts(full=True)) == 1
            out_pdf.close()

            # Verify 'Select All' (scope='all') queues all 3 pages cleanly
            all_r = client.post(
                f"/api/v1/documents/{doc_id}/run-ocr",
                json={"ocr_engine": "gemini_hybrid", "scope": "all"},
            )
            assert all_r.status_code == 200
            with SessionLocal() as db:
                queued_all = db.query(Task).filter(
                    Task.document_id == doc_id,
                    Task.kind.in_(["process_page", "ocr_page"]),
                    Task.status == "pending",
                ).count()
                assert queued_all >= 3, f"Expected all 3 pages queued by scope='all', got {queued_all}"
                p1_id = (
                    db.query(Page)
                    .filter(Page.document_id == doc_id)
                    .order_by(Page.order_key)
                    .all()[1]
                    .id
                )

            # Verify single-page vFlat 'Cancel' endpoint cancels ONLY that page
            cancel_r = client.post(f"/api/v1/pages/{p1_id}/cancel")
            assert cancel_r.status_code == 200, cancel_r.text
            assert cancel_r.json()["status"] == "imported", cancel_r.json()
            with SessionLocal() as db:
                rem_p1 = db.query(Task).filter(Task.page_id == p1_id, Task.status == "pending").count()
                assert rem_p1 == 0, f"Expected 0 pending tasks for cancelled page, got {rem_p1}"

            # Verify DOCX export works
            with SessionLocal() as db:
                d_row = db.get(Document, doc_id)
                d_row.status = "completed"
                db.commit()
            ex_r = client.post(f"/api/v1/documents/{doc_id}/exports", json={"format": "docx", "quality": "balanced"})
            assert ex_r.status_code == 200
            exp_id = ex_r.json()["id"]
            with SessionLocal() as db:
                t_exp = db.query(Task).filter(Task.document_id == doc_id, Task.kind == "export").first()
                handle_export(t_exp)
            ex_dl = client.get(f"/api/v1/exports/{exp_id}/download")
            assert ex_dl.status_code == 200 and len(ex_dl.content) > 1000
        finally:
            client.delete(f"/api/v1/documents/{doc_id}")

    print("\nALL SELECT-PAGES / SELECT-ALL END-TO-END TESTS PASSED!")


if __name__ == "__main__":
    run_api_integration_test()
