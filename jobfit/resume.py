"""Read resume text from uploaded PDF, DOCX, TXT, or Markdown files.

Everything runs locally with stdlib + pypdf; uploaded bytes never leave the
machine and are not written to disk.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import List
from xml.etree import ElementTree

from .text import tidy_multiline, truncate

MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_RESUME_CHARS = 40000
MAX_PDF_PAGES = 8
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024
SUPPORTED_EXTENSIONS = ("pdf", "docx", "txt", "md", "markdown")

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class ResumeError(ValueError):
    """Raised when an uploaded resume cannot be turned into usable text."""


def clean_resume_text(text: str) -> str:
    """Tidy line breaks and spacing while keeping the resume's line structure."""
    value = (text or "").replace("\x00", " ")
    return tidy_multiline(value)


def normalize_resume_text(text: str) -> str:
    """Clean pasted resume text and enforce the app's length limit."""
    cleaned = clean_resume_text(text)
    if not cleaned:
        raise ResumeError("The resume text is empty.")
    return truncate(cleaned, MAX_RESUME_CHARS)


def extract_resume_text(filename: str, data: bytes) -> str:
    """Extract plain text from an uploaded resume file."""
    if not data:
        raise ResumeError("That file is empty.")
    if len(data) > MAX_RESUME_BYTES:
        limit_mb = MAX_RESUME_BYTES // (1024 * 1024)
        raise ResumeError(
            f"That file is larger than {limit_mb} MB. Upload a smaller file or paste the text instead."
        )

    suffix = Path(filename or "").suffix.lower().lstrip(".")
    if suffix == "pdf":
        raw = _pdf_text(data)
    elif suffix == "docx":
        raw = _docx_text(data)
    elif suffix in {"txt", "md", "markdown"}:
        raw = _decode_text(data)
    else:
        raise ResumeError(
            "Unsupported file type. Upload a PDF, DOCX, TXT, or MD file, or paste your resume text instead."
        )

    cleaned = clean_resume_text(raw)
    if len(cleaned) < 20:
        raise ResumeError(
            "Not enough readable text was found in that file. If it is a scanned PDF, paste the text instead."
        )
    return truncate(cleaned, MAX_RESUME_CHARS)


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is pinned in requirements
        raise ResumeError("PDF support is not installed. Paste your resume text instead.") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - pypdf raises many exception types
        raise ResumeError(
            "Could not read that PDF. It may be damaged or not a PDF file; paste the text instead."
        ) from exc

    if getattr(reader, "is_encrypted", False):
        try:
            unlocked = bool(reader.decrypt(""))
        except Exception:  # noqa: BLE001
            unlocked = False
        if not unlocked:
            raise ResumeError(
                "That PDF is password-protected. Remove the password, or paste the text instead."
            )

    pages: List[str] = []
    try:
        for index, page in enumerate(reader.pages):
            if index >= MAX_PDF_PAGES:
                break
            pages.append(page.extract_text() or "")
    except Exception as exc:  # noqa: BLE001
        raise ResumeError(
            "Could not extract text from that PDF. Try exporting it again as PDF or TXT, or paste the text."
        ) from exc
    return "\n".join(pages)


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            try:
                info = archive.getinfo("word/document.xml")
            except KeyError as exc:
                raise ResumeError(
                    "That DOCX file has no readable document text. Re-save it from Word or Google Docs, or paste the text."
                ) from exc
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ResumeError("That DOCX file is too large to read. Paste the text instead.")
            xml_bytes = archive.read(info)
    except ResumeError:
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ResumeError(
            "Could not read that DOCX file. It may be damaged; paste the text instead."
        ) from exc

    try:
        root = ElementTree.fromstring(xml_bytes)
    except ElementTree.ParseError as exc:
        raise ResumeError("Could not read that DOCX file. Paste the text instead.") from exc

    paragraphs: List[str] = []
    for paragraph in root.iter(f"{_W}p"):
        parts: List[str] = []
        for node in paragraph.iter():
            tag = node.tag
            if tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif tag == f"{_W}tab":
                parts.append("\t")
            elif tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        text = "".join(parts).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        return data.decode("latin-1", errors="replace")
