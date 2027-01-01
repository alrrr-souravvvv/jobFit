"""Text-cleaning helpers used across parsing, sources, and matching."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import List

_SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}
_BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "br",
    "dd",
    "div",
    "dl",
    "dt",
    "figcaption",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}
_WS_RE = re.compile(r"\s+")

# Bytes 0x80-0x9F as Windows-1252 displays them (used to repair double-encoded
# text such as "Itâ€™s" or "Â benefits" from upstream feeds).
_CP1252_BYTE_FOR_CHAR = {
    "\u20ac": 0x80,
    "\u201a": 0x82,
    "\u0192": 0x83,
    "\u201e": 0x84,
    "\u2026": 0x85,
    "\u2020": 0x86,
    "\u2021": 0x87,
    "\u02c6": 0x88,
    "\u2030": 0x89,
    "\u0160": 0x8A,
    "\u2039": 0x8B,
    "\u0152": 0x8C,
    "\u017d": 0x8E,
    "\u2018": 0x91,
    "\u2019": 0x92,
    "\u201c": 0x93,
    "\u201d": 0x94,
    "\u2022": 0x95,
    "\u2013": 0x96,
    "\u2014": 0x97,
    "\u02dc": 0x98,
    "\u2122": 0x99,
    "\u0161": 0x9A,
    "\u203a": 0x9B,
    "\u0153": 0x9C,
    "\u017e": 0x9E,
    "\u0178": 0x9F,
}


def _lead_byte(char: str) -> int:
    """Return the byte value if ``char`` can start a UTF-8 mojibake run, else -1."""
    code = ord(char)
    return code if 0xC2 <= code <= 0xF4 else -1


def _continuation_byte(char: str) -> int:
    """Return the byte value if ``char`` can continue a UTF-8 mojibake run, else -1."""
    code = ord(char)
    if 0x80 <= code <= 0xBF:
        return code
    return _CP1252_BYTE_FOR_CHAR.get(char, -1)


def repair_mojibake(text: str) -> str:
    """Repair UTF-8 text that was mistakenly decoded as Latin-1/Windows-1252.

    Only sequences that re-decode as valid UTF-8 are changed, so ordinary
    accented text, bullets, and symbols stay untouched.
    """
    if not text:
        return ""
    value = str(text)
    if not any(_lead_byte(ch) >= 0 for ch in value):
        return value

    out: List[str] = []
    index = 0
    length = len(value)
    while index < length:
        lead = _lead_byte(value[index])
        if lead < 0:
            out.append(value[index])
            index += 1
            continue
        needed = 1 if lead <= 0xDF else 2 if lead <= 0xEF else 3
        sequence = [lead]
        cursor = index + 1
        while cursor < length and len(sequence) <= needed:
            continuation = _continuation_byte(value[cursor])
            if continuation < 0:
                break
            sequence.append(continuation)
            cursor += 1
        if len(sequence) == needed + 1:
            try:
                decoded = bytes(sequence).decode("utf-8")
            except UnicodeDecodeError:
                decoded = ""
            if decoded and not any(0x80 <= ord(ch) <= 0x9F for ch in decoded):
                out.append(decoded)
                index = cursor
                continue
        out.append(value[index])
        index += 1
    return "".join(out)


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: object) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "li":
            self.parts.append("\n• ")
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: object) -> None:
        if not self._skip_depth and tag.lower() in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if not self._skip_depth and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def normalize_whitespace(text: str) -> str:
    """Collapse all whitespace (including newlines and NBSP) to single spaces."""
    if not text:
        return ""
    return _WS_RE.sub(" ", str(text).replace("\xa0", " ")).strip()


def tidy_multiline(text: str) -> str:
    """Normalize line endings and spacing while preserving paragraph breaks."""
    if not text:
        return ""
    value = str(text).replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in value.split("\n")]
    cleaned: List[str] = []
    previous_blank = False
    for line in lines:
        if line:
            cleaned.append(line)
            previous_blank = False
        elif not previous_blank:
            cleaned.append("")
            previous_blank = True
    return "\n".join(cleaned).strip()


def strip_html(raw: str) -> str:
    """Convert HTML (including escaped HTML) into readable plain text."""
    if not raw:
        return ""
    decoded = html.unescape(str(raw))
    parser = _HTMLTextExtractor()
    try:
        parser.feed(decoded)
        parser.close()
        text = "".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]+>", " ", decoded)
    return tidy_multiline(html.unescape(text))


def truncate(text: str, limit: int, suffix: str = "…") -> str:
    """Truncate text to at most ``limit`` characters."""
    value = text or ""
    if len(value) <= limit:
        return value
    if limit <= len(suffix):
        return value[:limit]
    return value[: limit - len(suffix)].rstrip() + suffix
