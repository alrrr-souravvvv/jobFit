import io
import zipfile

import pytest

from jobfit.resume import (
    MAX_RESUME_BYTES,
    MAX_RESUME_CHARS,
    ResumeError,
    clean_resume_text,
    extract_resume_text,
    normalize_resume_text,
)


def make_docx(body_xml: str) -> bytes:
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def test_txt_and_markdown_resumes_are_read_as_utf8():
    text = "Sourav Pawar — B.Tech AIML\nSkills: Python, SQL, pandas, scikit-learn\nProjects: duplicate image finder"
    for name in ("resume.txt", "RESUME.MD", "cv.markdown"):
        extracted = extract_resume_text(name, text.encode("utf-8"))
        assert "Sourav Pawar" in extracted
        assert "scikit-learn" in extracted
        assert "\r" not in extracted


def test_txt_with_bom_utf16_and_cp1252_fallbacks():
    text = "Résumé — Python, SQL, pandas\nSecond line of the resume"
    assert extract_resume_text("a.txt", b"\xef\xbb\xbf" + text.encode("utf-8")).startswith("Résumé")
    assert extract_resume_text("b.txt", text.encode("utf-16")).startswith("Résumé")
    assert extract_resume_text("c.txt", text.encode("cp1252")).startswith("Résumé")
    assert extract_resume_text("d.txt", b"Python, SQL, machine learning, pandas, numpy\n").startswith("Python, SQL")


def test_docx_paragraphs_tabs_and_line_breaks():
    data = make_docx(
        "<w:p><w:r><w:t>Sourav Pawar</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Skills:</w:t><w:tab/><w:t>Python, SQL, scikit-learn</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Line one</w:t><w:br/><w:t>Line two</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Table cell skill: pandas</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    extracted = extract_resume_text("resume.docx", data)
    assert extracted.splitlines()[0] == "Sourav Pawar"
    assert "Skills: Python, SQL, scikit-learn" in extracted
    assert "Line one" in extracted and "Line two" in extracted
    assert "Table cell skill: pandas" in extracted


def test_docx_errors():
    with pytest.raises(ResumeError, match="DOCX"):
        extract_resume_text("broken.docx", b"not a zip file at all")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("other.xml", "<x/>")
    with pytest.raises(ResumeError, match="no readable document text"):
        extract_resume_text("nodoc.docx", buffer.getvalue())

    bad_xml = io.BytesIO()
    with zipfile.ZipFile(bad_xml, "w") as archive:
        archive.writestr("word/document.xml", "<w:document><unclosed>")
    with pytest.raises(ResumeError, match="Could not read"):
        extract_resume_text("badxml.docx", bad_xml.getvalue())


def test_pdf_roundtrip_with_pypdf_writer(tmp_path):
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buffer = io.BytesIO()
    writer.write(buffer)
    # A blank PDF has no text -> actionable error rather than an empty resume.
    with pytest.raises(ResumeError, match="Not enough readable text"):
        extract_resume_text("blank.pdf", buffer.getvalue())

    with pytest.raises(ResumeError, match="Could not read that PDF"):
        extract_resume_text("broken.pdf", b"%PDF-1.4 this is not really a pdf")


def test_pdf_from_fpdf2_extracts_text():
    pytest.importorskip("fpdf")
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(0, 10, "Sourav Pawar - B.Tech AIML", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 10, "Skills: Python, SQL, pandas, scikit-learn", new_x="LMARGIN", new_y="NEXT")
    data = bytes(pdf.output())
    extracted = extract_resume_text("resume.pdf", data)
    assert "Sourav Pawar" in extracted
    assert "scikit-learn" in extracted


def test_encrypted_pdf_error(monkeypatch):
    class FakeReader:
        is_encrypted = True

        def decrypt(self, password):
            return 0

    monkeypatch.setattr("pypdf.PdfReader", lambda stream: FakeReader())
    with pytest.raises(ResumeError, match="password-protected"):
        extract_resume_text("locked.pdf", b"%PDF-1.4 fake")


def test_limits_and_unsupported_types():
    with pytest.raises(ResumeError, match="empty"):
        extract_resume_text("resume.txt", b"")
    with pytest.raises(ResumeError, match="larger than"):
        extract_resume_text("resume.txt", b"x" * (MAX_RESUME_BYTES + 1))
    with pytest.raises(ResumeError, match="Unsupported file type"):
        extract_resume_text("resume.png", b"fake image bytes here")
    with pytest.raises(ResumeError, match="Not enough readable text"):
        extract_resume_text("resume.txt", b"short")
    long_text = ("Python SQL machine learning pandas " * 3000).encode("utf-8")
    extracted = extract_resume_text("resume.txt", long_text)
    assert len(extracted) <= MAX_RESUME_CHARS
    assert extracted.endswith("…")


def test_pasted_text_cleaning():
    raw = "  Sourav Pawar\r\n\r\n\r\nSkills:  Python,   SQL  \r\n\r\n"
    cleaned = normalize_resume_text(raw)
    assert cleaned == "Sourav Pawar\n\nSkills: Python, SQL"
    assert clean_resume_text("") == ""
    with pytest.raises(ResumeError, match="empty"):
        normalize_resume_text("   \n\t  ")
