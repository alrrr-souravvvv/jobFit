"""Rule-based evidence. Only public job text is cached."""

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Optional

from .filters import classify_experience, is_india_location
from .skills import extract_skills

PREF = r"preferred|nice to have|optional|desirable|bonus points|good to have"
REQ = r"must have|mandatory|required|minimum qualifications|basic qualifications|essential skills|requirements|qualifications"
YEARS = re.compile(
    r"(?<![\d.,])(?P<lo>\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s*\+?\s*(?:(?:[-–—]|to)\s*(?P<hi>\d{1,2}))?\s*\+?\s*(?:years?|yrs?)\b",
    re.I,
)
SECTIONS = re.compile(
    r"^(?:[•*# -]*)(professional experience|work experience|experience|employment|internships?|technical skills|skills|projects?|education|certifications?|publications?|research|achievements|open.source contributions|summary)\b\s*(?:[:–-]|$)",
    re.I,
)
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
M = r"((?:" + "|".join(MONTHS) + r")[a-z]*\.?\s+)?((?:19|20)\d\d)"
DATES = re.compile(M + r"\s*(?:to|[-–—])\s*(?:" + M + r"|present|current)", re.I)


def candidate(text):
    section = "Unclassified"
    evidence = {}
    months = set()
    today = date.today()
    now = today.year * 12 + today.month - 1
    for line in text.splitlines():
        line = line.strip()
        h = SECTIONS.match(line)
        if h:
            section = h[1].title()
            line = line[h.end() :].strip()
        if re.search("experience|employment|internship", section, re.I):
            for a, b, c, d in DATES.findall(line.lower()):
                start = int(b) * 12 + (MONTHS.index(a[:3]) if a else 0)
                end = int(d) * 12 + (MONTHS.index(c[:3]) if c else 11) if d else now
                if 1950 * 12 <= start <= end:
                    months.update(range(start, min(end, now) + 1))
        for skill in extract_skills(line):
            evidence.setdefault(skill, []).append((section, line[:240]))
    return evidence, round(len(months) / 12, 1) if months else None


@dataclass(frozen=True)
class Requirements:
    required: tuple
    preferred: tuple
    mentioned: tuple
    low: Optional[int]
    high: Optional[int]
    level: str
    reason: str
    education: tuple
    preferred_years: tuple


def experience(title, body):
    minima = []
    optional = []
    for m in YEARS.finditer(body):
        before = body[max(0, m.start() - 65) : m.start()].lower()
        after = body[m.end() : m.end() + 65].lower()
        if (
            re.search(
                r"^(?: of)? (?:warranty|contract|tenure|ago|since|history|old)\b", after
            )
            or re.search(
                r"ago\b|^\s*(old|of age|in business|of history|since|of existence)",
                after,
            )
            or re.search(r"company has|founded|over the (?:last|past)", before)
        ):
            continue
        if not (
            re.search(
                "experience|working|professional|building|developing|expertise|hands.on|minimum|at least|require|preferred",
                before + after,
            )
            or m["hi"]
        ):
            continue
        lo = (
            int(m["lo"])
            if m["lo"].isdigit()
            else "zero one two three four five six seven eight nine ten".split().index(
                m["lo"].lower()
            )
        )
        hi = int(m["hi"]) if m["hi"] else None
        if lo > 45 or (hi is not None and hi < lo):
            continue
        if re.search(PREF, before.split(".")[-1]) or re.search(
            PREF, re.split(r"[.;\n]", after)[0]
        ):
            optional.append(m[0])
        else:
            minima.append((lo, hi, m[0]))
    if minima:
        lo, hi, reason = max(minima, key=lambda x: x[0])
        if (lo <= 1 and classify_experience(title) == "senior") or (
            lo >= 5 and classify_experience(title) == "entry"
        ):
            return (
                None,
                None,
                "unknown",
                "Conflicting title and experience: " + reason,
                tuple(optional),
            )
        return (
            lo,
            hi,
            "entry" if lo <= 1 else "mid" if lo < 5 else "senior",
            reason,
            tuple(optional),
        )
    m = re.search(
        r"no (?:prior )?(?:work )?experience (?:is )?(?:needed|required)|fresh graduates? (?:are )?(?:welcome|eligible)",
        body,
        re.I,
    )
    if m:
        return 0, None, "entry", m[0], tuple(optional)
    level = classify_experience(title)
    if re.search(
        r"\b(?:sde|software engineer) (?:i|1)\b|associate engineer|apprentice|new grad|\bfreshers?\b|graduate trainee",
        title,
        re.I,
    ):
        level = "entry"
    return (
        None,
        None,
        level if level != "mid" else "unknown",
        "Title only" if level != "mid" else "No clear requirement",
        tuple(optional),
    )


@lru_cache(maxsize=12000)
def public_requirements(title, body):
    data = _bundled().get(feature_key(title, body))
    if data:
        return Requirements(
            **{
                k: tuple(tuple(g) if isinstance(g, list) else g for g in v)
                if isinstance(v, list)
                else v
                for k, v in data.items()
            }
        )
    return requirements(title, body)


def requirements(title, body):
    groups = {"required": [], "preferred": [], "mentioned": []}
    category = "mentioned"
    for line in re.split(
        r"[\n;•]|(?<=\.)\s+|,\s*(?=(?:preferred|required|optional)\s*:)",
        body,
        flags=re.I,
    ):
        line = line.strip(" -*")
        if not line:
            continue
        if re.match(r"^(about us|about the company|benefits|perks)\b", line, re.I):
            category = "ignore"
        if re.match(r"^(responsibilities|what you will do|the role)\b", line, re.I):
            category = "mentioned"
        header = re.match(
            r"^(" + PREF + "|" + REQ + r")(?: skills| qualifications)?\s*(?::|$)",
            line,
            re.I,
        )
        if header:
            category = "preferred" if re.match(PREF, header[1], re.I) else "required"
        if category == "ignore" and not re.search(REQ + "|" + PREF, line, re.I):
            continue
        if re.search(r"\b(?:no .{0,45}required|not required)\b", line, re.I):
            continue
        group = (
            "preferred"
            if re.search(PREF, line, re.I)
            else "required"
            if re.search(REQ, line, re.I)
            else category
        )
        for phrase in re.split(r"\s+and\s+|,(?![^,]*\bor\b)", line, flags=re.I):
            skills = tuple(extract_skills(phrase))
            if re.search(r"\bor\b", phrase, re.I) and skills:
                groups[group].append(skills)
            else:
                groups[group].extend((s,) for s in skills)
    req = tuple(dict.fromkeys(groups["required"]))
    seen = {s for g in req for s in g}
    pref = tuple(
        dict.fromkeys(g for g in groups["preferred"] if not seen.intersection(g))
    )
    seen.update(s for g in pref for s in g)
    other = tuple(
        sorted(
            ({s for g in groups["mentioned"] for s in g} | set(extract_skills(title)))
            - seen
        )
    )
    lo, hi, level, why, optional = experience(title, body)
    edu = tuple(
        dict.fromkeys(
            re.findall(
                r"\b(?:bachelor(?:'s)?|master(?:'s)?|ph\.?d|b\.?tech|m\.?tech|(?:class of|batch of|graduating in) 20\d\d|currently enrolled)\b",
                body,
                re.I,
            )
        )
    )
    return Requirements(req, pref, other, lo, hi, level, why, edu, optional)


def early_signal(req):
    if req.level != "entry":
        return None
    if req.low == 0:
        return "Explicit zero minimum"
    if req.low is None:
        return "Entry title only"
    return "One year minimum"


def region(job):
    s = (job.location + "\n" + job.description).lower()
    if re.search(
        r"\b(?:us|usa|united states|uk|eu|europe|canada)[ -]only\b|(?:must (?:reside|be based) in|remote within) (?:the )?(?:us|usa|united states|uk|eu|europe|canada)\b",
        s,
    ):
        return "Restricted"
    if job.remote and re.fullmatch(
        r"(?:remote[ ,·/(-]+)?(?:united states|usa|us|uk|united kingdom|canada|europe|eu)(?:[ ,·/(-]+remote)?\)?",
        job.location.strip(),
        re.I,
    ):
        return "Restricted"
    if is_india_location(job.location) or re.search(
        r"india only|remote within india", s
    ):
        return "India"
    if job.worldwide or "worldwide" in job.location.lower():
        return "Worldwide"
    return "Unclear"


def age(job):
    try:
        return max(0, (date.today() - date.fromisoformat(job.published_at[:10])).days)
    except ValueError:
        return None


def feature_key(title, body):
    import hashlib

    return hashlib.sha256(("v2.3\0" + title + "\0" + body).encode()).hexdigest()


@lru_cache(maxsize=1)
def _bundled():
    import json
    from pathlib import Path

    try:
        return json.loads(
            (Path(__file__).resolve().parents[1] / "data/features.json").read_text(
                encoding="utf8"
            )
        )
    except (OSError, ValueError):
        return {}
