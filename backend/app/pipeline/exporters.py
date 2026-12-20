"""Multi-format exporters: Searchable PDF, TXT, Markdown, DOCX (RTL-aware), and structured JSON."""
from __future__ import annotations

import json

from docx import Document as DocxDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from ..arabic import is_rtl_text
from ..models import Document, Page
from ..storage import get_storage, output_key, page_key
from .pdf_builder import build_searchable_pdf


def _set_paragraph_rtl(paragraph) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    bidi = OxmlElement("w:bidi")
    bidi.set(qn("w:val"), "1")
    pPr.append(bidi)
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def run_export(doc: Document, pages: list[Page], fmt: str, export_id: str, quality: str = "balanced") -> tuple[str, int]:
    """Generate an export artifact and return (storage_key, size_bytes)."""
    active_pages = [p for p in pages if not p.deleted]
    st = get_storage()

    if fmt == "pdf":
        k = output_key(doc.id, f"export-{export_id}.pdf")
        return build_searchable_pdf(doc, active_pages, dest_key=k, quality=quality)

    if fmt == "txt":
        chunks = []
        for idx, p in enumerate(active_pages, start=1):
            chunks.append(f"===== صفحة {idx} =====\n{(p.raw_text or '').strip()}")
        data = "\n\n".join(chunks).encode("utf-8")
        k = output_key(doc.id, f"export-{export_id}.txt")
        st.put_bytes(k, data)
        return k, len(data)

    if fmt == "md":
        chunks = [f"# {doc.title}\n"]
        for idx, p in enumerate(active_pages, start=1):
            chunks.append(f"## صفحة {idx}\n\n{(p.raw_text or '').strip()}")
        data = "\n\n---\n\n".join(chunks).encode("utf-8")
        k = output_key(doc.id, f"export-{export_id}.md")
        st.put_bytes(k, data)
        return k, len(data)

    if fmt == "json":
        items = []
        for idx, p in enumerate(active_pages, start=1):
            ocr_k = page_key(doc.id, p.id, "ocr.json")
            lines = json.loads(st.get_bytes(ocr_k)).get("lines", []) if st.exists(ocr_k) else []
            items.append(
                {
                    "page_number": idx,
                    "source_page": p.source_index + 1,
                    "split_side": p.split_side,
                    "page_type": p.page_type,
                    "avg_confidence": p.avg_confidence,
                    "text": p.raw_text or "",
                    "lines": lines,
                }
            )
        payload = {"document_id": doc.id, "title": doc.title, "total_pages": len(items), "pages": items}
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        k = output_key(doc.id, f"export-{export_id}.json")
        st.put_bytes(k, data)
        return k, len(data)

    if fmt == "docx":
        docx = DocxDocument()
        heading = docx.add_heading(doc.title, level=1)
        if is_rtl_text(doc.title):
            _set_paragraph_rtl(heading)

        for idx, p in enumerate(active_pages, start=1):
            if idx > 1:
                docx.add_page_break()
            h_p = docx.add_heading(f"صفحة {idx}", level=2)
            _set_paragraph_rtl(h_p)
            for line in (p.raw_text or "").splitlines():
                txt = line.strip()
                if not txt:
                    continue
                para = docx.add_paragraph(txt)
                if is_rtl_text(txt):
                    _set_paragraph_rtl(para)

        k = output_key(doc.id, f"export-{export_id}.docx")
        dest = st.path(k)
        dest.parent.mkdir(parents=True, exist_ok=True)
        docx.save(dest)
        return k, dest.stat().st_size

    raise ValueError(f"Unsupported export format: {fmt}")
