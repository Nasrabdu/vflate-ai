"""Arabic / bidirectional text utilities shared by API and workers."""
from __future__ import annotations

import re
import unicodedata

# Harakat (tashkeel), Quranic marks, superscript alef
_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06DC\u06DF-\u06E8\u06EA-\u06ED]")
_TATWEEL = "\u0640"
_PRESENTATION_FORMS = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]+")
_ARABIC_CHAR = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_CHAR = re.compile(r"[A-Za-z\u00C0-\u024F]")
_BIDI_CONTROLS = re.compile(r"[\u200E\u200F\u202A-\u202E\u2066-\u2069\uFEFF]")
_MULTISPACE = re.compile(r"[ \t\u00A0]+")

_SEARCH_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ٲ": "ا",
        "ٳ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ی": "ي",  # Persian yeh
        "ک": "ك",  # Persian kaf
        "ؤ": "و",
        "ئ": "ي",
        "٠": "0", "١": "1", "٢": "2", "٣": "3", "٤": "4",
        "٥": "5", "٦": "6", "٧": "7", "٨": "8", "٩": "9",
        "۰": "0", "۱": "1", "۲": "2", "۳": "3", "۴": "4",
        "۵": "5", "۶": "6", "۷": "7", "۸": "8", "۹": "9",
    }
)


def clean_ocr_text(text: str) -> str:
    """Canonicalise OCR output while keeping the exact wording (used for raw_text)."""
    if not text:
        return ""
    text = _BIDI_CONTROLS.sub("", text)
    # Presentation forms (e.g. from some cloud engines / old PDFs) -> base letters in logical order
    text = _PRESENTATION_FORMS.sub(lambda m: unicodedata.normalize("NFKC", m.group(0)), text)
    text = unicodedata.normalize("NFC", text)
    text = text.replace(_TATWEEL * 2, _TATWEEL)
    lines = [_MULTISPACE.sub(" ", ln).strip() for ln in text.splitlines()]
    return "\n".join(lines).strip()


def normalize_for_search(text: str) -> str:
    """Aggressive normalisation so users find words regardless of hamza/tashkeel/case."""
    if not text:
        return ""
    text = clean_ocr_text(text)
    text = _TASHKEEL.sub("", text).replace(_TATWEEL, "")
    text = text.translate(_SEARCH_MAP).lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_CHAR.search(text or ""))


def is_rtl_word(word: str) -> bool:
    return bool(_ARABIC_CHAR.search(word))


def is_rtl_text(text: str) -> bool:
    """Paragraph direction by majority of strong characters (Arabic vs Latin)."""
    ar = len(_ARABIC_CHAR.findall(text or ""))
    la = len(_LATIN_CHAR.findall(text or ""))
    return ar >= la and ar > 0


def is_garbled_text_layer(text: str) -> bool:
    """Detect broken embedded text layers (e.g. reversed/presentation-form Arabic, private-use glyphs)."""
    if not text.strip():
        return True
    total = len(text)
    pua = sum(1 for c in text if 0xE000 <= ord(c) <= 0xF8FF)
    repl = text.count("\ufffd")
    pres = len(_PRESENTATION_FORMS.findall(text))
    return (pua + repl) / total > 0.05 or pres > 20
