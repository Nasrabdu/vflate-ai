"""End-to-end verification tests for Vflate PDF Studio (Arabic/English RTL, vFlat pipeline, Searchable PDF, API)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import cv2
import fitz
import numpy as np
import pikepdf
from PIL import Image, ImageDraw, ImageFont

from app.arabic import clean_ocr_text, is_rtl_text, normalize_for_search
from app.ocr.base import OCRLine, build_ocr_result, detect_lines_opencv, split_line_to_words
from app.pipeline.classifier import classify_pdf_page
from app.pipeline.enhancer import apply_color_mode, clean_scan_borders_and_fingers, deskew_image
from app.pipeline.exporters import run_export
from app.pipeline.pdf_builder import build_searchable_pdf, find_unicode_font
from app.pipeline.processor import process_page_image
from app.pipeline.spread_split import detect_spread_split
from app.storage import get_storage, page_key, source_key


def _make_synthetic_scanned_pdf(path: Path, include_spread: bool = True) -> Path:
    """Create a realistic non-searchable image-only PDF containing Arabic + English text + shadow gradient."""
    font_path = find_unicode_font()
    pil_font = ImageFont.truetype(str(font_path), 46) if font_path else ImageFont.load_default()
    pil_font_sm = ImageFont.truetype(str(font_path), 34) if font_path else ImageFont.load_default()

    # Page 1: single scanned page with realistic shadow gradient and slight 2.5 deg skew
    w, h = 1240, 1754
    img = Image.new("RGB", (w, h), (236, 232, 224))
    draw = ImageDraw.Draw(img)

    # Draw Arabic (shaped via arabic_reshaper+bidi if available for visual realism) + English lines
    lines_to_draw = [
        ("Vflate PDF Studio - Test Document 2026", pil_font, 160),
        ("This scanned page has NO selectable text layer.", pil_font_sm, 260),
        ("Optical Character Recognition for Arabic & English", pil_font_sm, 340),
    ]
    ar_lines = ["مرحبا بكم في منصة معالجة الكتب العربية", "تحويل ملفات الصور إلى نصوص قابلة للبحث"]
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display

        for idx, al in enumerate(ar_lines):
            vis = get_display(arabic_reshaper.reshape(al))
            lines_to_draw.append((vis, pil_font, 480 + idx * 95))
    except Exception:
        pass

    for txt, fnt, y in lines_to_draw:
        draw.text((120, y), txt, fill=(28, 28, 32), font=fnt)

    # Simulate uneven book spine shadow on left + slight 2.2 deg skew
    arr = np.array(img, dtype=np.float32)
    xs = np.linspace(0.55, 1.0, w, dtype=np.float32)[None, :, None]
    arr = np.clip(arr * xs, 0, 255).astype(np.uint8)
    M = cv2.getRotationMatrix2D((w / 2, h / 2), 2.2, 1.0)
    arr = cv2.warpAffine(arr, M, (w, h), borderValue=(45, 45, 45))

    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 90])
    assert ok
    p1.insert_image(p1.rect, stream=buf.tobytes())

    if include_spread:
        # Page 2: two-page landscape book spread with dark spine gutter in center
        sw, sh = 2200, 1400
        sp = Image.new("RGB", (sw, sh), (242, 240, 235))
        sdraw = ImageDraw.Draw(sp)
        for y in range(180, 1200, 90):
            sdraw.text((120, y), f"Left Page Line {y} - English Sample Text", fill=(30, 30, 30), font=pil_font_sm)
            sdraw.text((1240, y), f"Right Page Line {y} - Arabic Book Side", fill=(30, 30, 30), font=pil_font_sm)
        sp_arr = np.array(sp, dtype=np.float32)
        # Dark gutter valley near center x = 1100
        gx = np.arange(sw, dtype=np.float32)
        gutter = 1.0 - 0.55 * np.exp(-((gx - sw / 2.0) ** 2) / (2 * 45.0**2))
        sp_arr = np.clip(sp_arr * gutter[None, :, None], 0, 255).astype(np.uint8)
        p2 = doc.new_page(width=1190, height=842)
        ok2, buf2 = cv2.imencode(".jpg", cv2.cvtColor(sp_arr, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
        assert ok2
        p2.insert_image(p2.rect, stream=buf2.tobytes())

    doc.save(path)
    doc.close()
    return path


def run_all_tests() -> None:
    print("1) Testing Arabic normalization & RTL word splitting...")
    assert normalize_for_search("أَهلًا بِكُم في المَكْتَبَةِ") == "اهلا بكم في المكتبه"
    assert is_rtl_text("مرحبا بالعالم 2026") is True
    assert is_rtl_text("Hello World 2026") is False
    words = split_line_to_words("مرحبا بكم هنا", [0.1, 0.2, 0.9, 0.25])
    assert len(words) == 3
    # RTL: first word must be further right than last word!
    assert words[0].bbox[0] > words[-1].bbox[0], f"Expected RTL word boxes, got {words}"

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        sample_pdf = _make_synthetic_scanned_pdf(tmp / "sample_scan.pdf", include_spread=True)

        print("2) Testing page classifier & RTL spread splitting...")
        d = fitz.open(sample_pdf)
        p_type, native = classify_pdf_page(d[0])
        assert p_type == "scanned" and native is None, f"Expected scanned, got {p_type}"
        d.close()

        # Render spread page and verify RTL splits right page first!
        from app.pipeline.processor import render_pdf_page_bgr

        spread_bgr, _, _ = render_pdf_page_bgr(sample_pdf, 1, dpi=96)
        splits = detect_spread_split(spread_bgr, mode="auto", rtl_order=True)
        assert len(splits) == 2 and splits[0][0] == "right" and splits[1][0] == "left", f"Unexpected splits: {splits}"

        print("3) Testing vFlat image enhancement (deskew, shadow removal, B&W, borders, UVDoc dewarp)...")
        test_doc_id = "testdoc001"
        test_page_id = "testpage001"
        st = get_storage()
        st.put_file(source_key(test_doc_id), sample_pdf)
        meta = process_page_image(
            doc_id=test_doc_id,
            page_id=test_page_id,
            pdf_path=st.path(source_key(test_doc_id)),
            source_index=0,
            crop_box=None,
            rotation=0,
            effective_settings={
                "auto_crop": False,
                "dewarp": True,
                "deskew": True,
                "clean_borders": True,
                "remove_shadows": True,
                "color_mode": "bw",
            },
        )
        print("   Enhancement timings:", meta["timings"])
        assert meta["width_px"] > 500 and meta["height_px"] > 500
        assert st.exists(page_key(test_doc_id, test_page_id, "clean.webp"))
        assert st.exists(page_key(test_doc_id, test_page_id, "orig.webp"))

        # Test OpenCV fallback line detector on cleaned page
        with Image.open(st.path(meta["ocr_image_key"])) as pil_im:
            detected_boxes = detect_lines_opencv(pil_im, rtl=True)
        print(f"   OpenCV detected {len(detected_boxes)} text line boxes.")
        assert len(detected_boxes) >= 3

        print("4) Testing Searchable PDF assembly (Arabic + English search & copy-paste + linearization)...")
        ocr_lines = [
            OCRLine(
                text="مرحبا بكم في منصة معالجة الكتب العربية",
                bbox=[0.1, 0.27, 0.85, 0.32],
                confidence=0.98,
                rtl=True,
                words=split_line_to_words("مرحبا بكم في منصة معالجة الكتب العربية", [0.1, 0.27, 0.85, 0.32], 0.98),
            ),
            OCRLine(
                text="Vflate PDF Studio - Test Document 2026",
                bbox=[0.1, 0.09, 0.85, 0.14],
                confidence=0.99,
                rtl=False,
                words=split_line_to_words("Vflate PDF Studio - Test Document 2026", [0.1, 0.09, 0.85, 0.14], 0.99),
            ),
        ]
        ocr_res = build_ocr_result(ocr_lines, engine="test")
        st.put_bytes(
            page_key(test_doc_id, test_page_id, "ocr.json"),
            json.dumps(ocr_res.to_dict(), ensure_ascii=False).encode("utf-8"),
        )

        # Build dummy Document + Page objects
        from app.models import Document, Page

        doc_obj = Document(id=test_doc_id, title="اختبار عربي Vflate", source_key=source_key(test_doc_id), settings={"color_mode": "bw"})
        page_obj = Page(
            id=test_page_id,
            document_id=test_doc_id,
            source_index=0,
            sub_index=0,
            order_key=0.0,
            status="done",
            page_type="scanned",
            width_px=meta["width_px"],
            height_px=meta["height_px"],
            width_pt=meta["width_pt"],
            height_pt=meta["height_pt"],
            raw_text=ocr_res.text,
            search_text=normalize_for_search(ocr_res.text),
            avg_confidence=ocr_res.avg_confidence,
            deleted=False,
            text_edited=False,
            rotation=0,
            overrides={},
        )

        out_k, out_sz = build_searchable_pdf(doc_obj, [page_obj], quality="balanced")
        out_path = st.path(out_k)
        print(f"   Built searchable PDF: {out_path} ({out_sz} bytes)")
        assert out_sz > 1000

        # Verify searchability & copy-paste logical text order in PyMuPDF!
        check_doc = fitz.open(out_path)
        try:
            cp = check_doc[0]
            extracted = cp.get_text("text")
            print("   Extracted PDF text layer:\n   ", repr(extracted))
            assert "Vflate PDF Studio" in extracted, "English text not extracted cleanly!"
            assert "منصة" in extracted or "العربية" in extracted, f"Arabic text not extracted cleanly! Got: {extracted!r}"
            hits_en = cp.search_for("Vflate")
            hits_ar = cp.search_for("العربية")
            print(f"   PDF search hits: EN={len(hits_en)}, AR={len(hits_ar)}")
            assert len(hits_en) >= 1, "English search_for failed!"
            assert len(hits_ar) >= 1, "Arabic search_for failed!"
        finally:
            check_doc.close()

        with pikepdf.open(out_path) as pk:
            print(f"   PDF is_linearized (Fast Web View): {pk.is_linearized}")

        print("5) Testing multi-format exporters (TXT, MD, DOCX, JSON)...")
        for fmt in ("txt", "md", "docx", "json"):
            ek, esz = run_export(doc_obj, [page_obj], fmt, f"t-{fmt}")
            assert st.exists(ek) and esz > 20, f"Export {fmt} failed!"
            print(f"   Export {fmt}: {esz} bytes OK")

        # Cleanup test storage prefix
        st.delete_prefix(f"docs/{test_doc_id}")

    print("\nALL CORE PIPELINE & ARABIC SEARCHABLE PDF TESTS PASSED!")


if __name__ == "__main__":
    run_all_tests()
