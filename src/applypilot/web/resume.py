"""Resume upload and storage for the web UI."""

from __future__ import annotations

import io
from pathlib import Path

from applypilot.config import RESUME_PATH, RESUME_PDF_PATH, ensure_dirs

ALLOWED_EXTENSIONS = {".txt", ".pdf", ".docx"}
MAX_BYTES = 5 * 1024 * 1024  # 5 MB


def get_resume_status() -> dict:
    """Return resume file status and a short text preview."""
    txt_exists = RESUME_PATH.is_file()
    pdf_exists = RESUME_PDF_PATH.is_file()

    preview = ""
    char_count = 0
    if txt_exists:
        text = RESUME_PATH.read_text(encoding="utf-8", errors="replace")
        char_count = len(text)
        preview = text[:500].strip()

    return {
        "resume_txt": txt_exists,
        "resume_pdf": pdf_exists,
        "txt_path": str(RESUME_PATH),
        "pdf_path": str(RESUME_PDF_PATH),
        "char_count": char_count,
        "preview": preview,
        "ready_for_ai": txt_exists and char_count > 50,
    }


def _detect_suffix(filename: str, content_type: str | None, data: bytes) -> str:
    """Infer file type from name, content-type, or magic bytes."""
    suffix = Path(filename or "").suffix.lower()
    if suffix in ALLOWED_EXTENSIONS:
        return suffix

    ct = (content_type or "").lower()
    if "pdf" in ct or data[:4] == b"%PDF":
        return ".pdf"
    if "text/plain" in ct:
        return ".txt"
    if "wordprocessingml" in ct or data[:2] == b"PK":
        return ".docx"

    return suffix


def _extract_docx_text(data: bytes) -> str:
    import xml.etree.ElementTree as ET
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml")
        root = ET.fromstring(xml)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        parts = [node.text for node in root.findall(".//w:t", ns) if node.text]
        return " ".join(parts).strip()
    except Exception:
        return ""


def _extract_pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""

    try:
        reader = PdfReader(io.BytesIO(data))
        parts = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                parts.append(text)
        return "\n\n".join(parts).strip()
    except Exception:
        return ""


def save_resume(filename: str, data: bytes, content_type: str | None = None) -> dict:
    """Save uploaded resume bytes. Returns result metadata."""
    ensure_dirs()

    if not data:
        raise ValueError("Uploaded file is empty")

    if len(data) > MAX_BYTES:
        raise ValueError(f"File too large (max {MAX_BYTES // (1024 * 1024)} MB)")

    suffix = _detect_suffix(filename, content_type, data)
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type. Upload .txt, .pdf, or .docx")

    warnings: list[str] = []

    if suffix == ".txt":
        text = data.decode("utf-8", errors="replace").strip()
        if len(text) < 50:
            raise ValueError("Resume text is too short — try saving as UTF-8 .txt")
        RESUME_PATH.write_text(text, encoding="utf-8")
        return {
            "saved": ["resume.txt"],
            "warnings": warnings,
            "char_count": len(text),
            "resume_txt": True,
            "resume_pdf": RESUME_PDF_PATH.is_file(),
            "preview": text[:500],
        }

    if suffix == ".docx":
        text = _extract_docx_text(data)
        if len(text) < 50:
            raise ValueError("Could not read enough text from the Word document")
        RESUME_PATH.write_text(text, encoding="utf-8")
        return {
            "saved": ["resume.txt"],
            "warnings": ["Converted from .docx — upload a .pdf copy if you need resume.pdf"],
            "char_count": len(text),
            "resume_txt": True,
            "resume_pdf": RESUME_PDF_PATH.is_file(),
            "preview": text[:500],
        }

    # PDF
    RESUME_PDF_PATH.write_bytes(data)
    saved = ["resume.pdf"]

    extracted = _extract_pdf_text(data)
    if extracted and len(extracted) >= 50:
        RESUME_PATH.write_text(extracted, encoding="utf-8")
        saved.append("resume.txt")
    else:
        if not RESUME_PATH.is_file():
            warnings.append(
                "Could not extract text from PDF. Upload a .txt version for AI scoring and tailoring."
            )
        else:
            warnings.append("Kept existing resume.txt — PDF text extraction was empty.")

    return {
        "saved": saved,
        "warnings": warnings,
        "char_count": len(extracted) if extracted else (
            len(RESUME_PATH.read_text(encoding="utf-8")) if RESUME_PATH.is_file() else 0
        ),
        "resume_txt": RESUME_PATH.is_file(),
        "resume_pdf": True,
        "preview": (
            RESUME_PATH.read_text(encoding="utf-8", errors="replace")[:500]
            if RESUME_PATH.is_file() else ""
        ),
    }
