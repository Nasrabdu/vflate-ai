"""Tests for Client-Side Browser-Direct Gemini OCR result submission."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import SessionLocal, init_db
from app.main import app
from app.models import Document, Page, Task, TokenUsage
from app.storage import get_storage, page_key


class BrowserOcrEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_db()
        cls.client = TestClient(app)

    def test_engines_lists_gemini_browser(self) -> None:
        r = self.client.get("/api/v1/engines")
        self.assertEqual(r.status_code, 200)
        engines = r.json()["engines"]
        ids = [e["id"] for e in engines]
        self.assertIn("gemini_browser", ids)
        gb = next(e for e in engines if e["id"] == "gemini_browser")
        self.assertEqual(gb["kind"], "browser")
        self.assertFalse(gb["available"])

    def test_submit_browser_ocr_results_and_finalize(self) -> None:
        with SessionLocal() as db:
            doc = Document(
                title="Browser OCR Test Book",
                source_key="test/source.pdf",
                settings={"ocr_engine": "gemini_browser"},
                status="ready",
                source_page_count=1,
                total_pages=1,
            )
            db.add(doc)
            db.flush()
            page = Page(
                document_id=doc.id,
                source_index=0,
                sub_index=0,
                order_key=0.0,
                status="imported",
                page_type="scanned",
            )
            db.add(page)
            db.commit()
            doc_id, page_id = doc.id, page.id

        try:
            # Server-side run-ocr should politely tell client that gemini_browser runs in browser
            r_run = self.client.post(
                f"/api/v1/documents/{doc_id}/run-ocr",
                json={"ocr_engine": "gemini_browser", "scope": "all"},
            )
            self.assertEqual(r_run.status_code, 422)

            # Submit browser-direct OCR result with Arabic RTL lines + token usage + finalize=True
            r_sub = self.client.post(
                f"/api/v1/documents/{doc_id}/browser-ocr-results",
                json={
                    "finalize": True,
                    "results": [
                        {
                            "page_id": page_id,
                            "lines": [
                                {"text": "بسم الله الرحمن الرحيم", "bbox": [0.1, 0.05, 0.9, 0.12], "confidence": 0.98},
                                {"text": "الفصل الأول: مقدمة في الذكاء الاصطناعي", "bbox": [0.1, 0.15, 0.9, 0.22]},
                            ],
                            "model": "gemini-3.5-flash-lite",
                            "prompt_tokens": 320,
                            "output_tokens": 95,
                            "total_tokens": 415,
                            "elapsed_s": 1.42,
                        }
                    ],
                },
            )
            self.assertEqual(r_sub.status_code, 200, r_sub.text)
            body = r_sub.json()
            self.assertEqual(body["done_pages"], 1)
            self.assertEqual(body["status"], "assembling")

            # Verify page detail & ocr.json stored properly
            r_pd = self.client.get(f"/api/v1/pages/{page_id}")
            self.assertEqual(r_pd.status_code, 200)
            pd = r_pd.json()
            self.assertEqual(pd["status"], "done")
            self.assertEqual(pd["ocr_engine"], "gemini_browser")
            self.assertIn("الذكاء الاصطناعي", pd["raw_text"])
            self.assertEqual(len(pd["lines"]), 2)
            self.assertTrue(pd["lines"][0]["rtl"])

            st = get_storage()
            ocr_k = page_key(doc_id, page_id, "ocr.json")
            self.assertTrue(st.exists(ocr_k))
            saved_json = json.loads(st.get_bytes(ocr_k))
            self.assertEqual(saved_json["engine"], "gemini_browser")

            # Verify full-text search finds the Arabic page immediately
            r_search = self.client.get(f"/api/v1/documents/{doc_id}/search?q=الذكاء")
            self.assertEqual(r_search.status_code, 200)
            self.assertEqual(r_search.json()["total"], 1)

            # Verify TokenUsage + assemble task recorded
            with SessionLocal() as db:
                tu = db.query(TokenUsage).filter(TokenUsage.page_id == page_id).first()
                self.assertIsNotNone(tu)
                self.assertEqual(tu.engine, "gemini_browser")
                self.assertEqual(tu.total_tokens, 415)
                asm = (
                    db.query(Task)
                    .filter(Task.document_id == doc_id, Task.kind == "assemble", Task.status == "pending")
                    .first()
                )
                self.assertIsNotNone(asm)
        finally:
            self.client.delete(f"/api/v1/documents/{doc_id}")


if __name__ == "__main__":
    unittest.main()
