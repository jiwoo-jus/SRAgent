"""PDF -> text with page markers (so evidence locations read 's45 · Page 3').

Uses pypdf (pure Python). If the system has `pdftotext` (poppler), it is preferred because it keeps
reading order better in two-column layouts. Scanned PDFs without a text layer give almost no text; `ocr_to_text`
then reads the page images with local text recognition (poppler's pdftoppm and tesseract, free) when both are
installed.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path


def _clean(t: str) -> str:
    t = t.replace("\r", "")
    t = re.sub(r"-\n(?=[a-z])", "", t)              # de-hyphenate line breaks
    t = re.sub(r"(?<![.!?:;\n])\n(?!\n)", " ", t)     # join wrapped lines inside paragraphs
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def pdf_to_text(path: str | Path) -> str:
    path = Path(path)
    pages: list[str] = []
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                 capture_output=True, timeout=120, check=True).stdout.decode("utf-8", "ignore")
            pages = out.split("\f")
        except (subprocess.SubprocessError, OSError):
            pages = []
    if not any(p.strip() for p in pages):
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        pages = [(pg.extract_text() or "") for pg in reader.pages]
    parts = []
    for i, p in enumerate(pages, 1):
        p = _clean(re.sub(r" {2,}", " ", p))
        if p:
            parts.append(f"## Page {i}\n{p}")
    return "\n\n".join(parts)


def pdf_title(path: str | Path) -> str:
    """The title in a PDF's document information ("" when there is none)."""
    path = Path(path)
    if shutil.which("pdfinfo"):
        try:
            out = subprocess.run(["pdfinfo", str(path)], capture_output=True, timeout=30).stdout.decode("utf-8", "ignore")
            return next((l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("Title:")), "")
        except (subprocess.SubprocessError, OSError):
            return ""
    try:
        from pypdf import PdfReader
        return str((PdfReader(str(path)).metadata or {}).get("/Title") or "")
    except Exception:
        return ""


OCR_DPI = 300


def ocr_available() -> bool:
    return bool(shutil.which("pdftoppm") and shutil.which("tesseract"))


def ocr_to_text(path: str | Path) -> str:
    """A scanned PDF's text by local text recognition, with the same page markers. The result is kept next to the
    file (.parsed/<name>.<sha>.ocr.txt), so a file is recognised once."""
    import tempfile
    from .provenance import file_sha
    path = Path(path)
    cache = path.parent / ".parsed" / f"{path.name}.{file_sha(path)}.ocr.txt"
    if cache.exists():
        return cache.read_text()
    parts = []
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["pdftoppm", "-r", str(OCR_DPI), "-png", str(path), f"{td}/p"], check=True, capture_output=True, timeout=900)
        pngs = sorted(Path(td).glob("p*.png"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
        for i, img in enumerate(pngs, 1):
            out = subprocess.run(["tesseract", str(img), "-", "-l", "eng"], capture_output=True, timeout=300)
            p = _clean(out.stdout.decode("utf-8", "ignore"))
            if p:
                parts.append(f"## Page {i}\n{p}")
    text = "\n\n".join(parts)
    cache.parent.mkdir(exist_ok=True)
    cache.write_text(text)
    return text
