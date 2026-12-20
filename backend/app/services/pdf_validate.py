"""PDF validation (magic bytes, encryption, page limits)."""
from __future__ import annotations

from pathlib import Path

import fitz  # PyMuPDF


def validate_pdf(path: Path, max_pages: int) -> dict:
    with open(path, "rb") as f:
        if not f.read(5).startswith(b"%PDF-"):
            raise ValueError("الملف ليس PDF صالحاً")
    try:
        doc = fitz.open(path)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"تعذر فتح ملف PDF: {e}") from e
    try:
        if doc.needs_pass:
            raise ValueError("الملف محمي بكلمة مرور")
        n = doc.page_count
        if n == 0:
            raise ValueError("الملف لا يحتوي على صفحات")
        if n > max_pages:
            raise ValueError(f"عدد الصفحات ({n}) يتجاوز الحد الأقصى ({max_pages} صفحة)")
        return {"page_count": n}
    finally:
        doc.close()
