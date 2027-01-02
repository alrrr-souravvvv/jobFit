"""Stable pair scoring. The corpus BM25 baseline is kept separate."""

import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS

from .evidence import public_requirements, requirements


def tokens(text):
    return Counter(
        t
        for t in re.findall(r"[a-z0-9]+(?:\.[a-z0-9]+)*(?:\+\+|#)?|\.net", text.lower())
        if t not in ENGLISH_STOP_WORDS
    )


@lru_cache(maxsize=12000)
def public_tokens(text):
    return tokens(text)


def cosine(a, b):
    def norm(x):
        return math.sqrt(sum((1 + math.log(n)) ** 2 for n in x.values()))

    return min(
        1,
        sum((1 + math.log(a[t])) * (1 + math.log(b[t])) for t in a.keys() & b.keys())
        / ((norm(a) * norm(b)) or 1),
    )


def bm25(query, docs):
    counts = [tokens(x) for x in docs]
    df = Counter(k for d in counts for k in d)
    avg = sum(map(lambda d: sum(d.values()), counts)) / max(1, len(counts)) or 1
    terms = tokens(query)

    def score(d):
        b = 1.2 * (0.25 + 0.75 * sum(d.values()) / avg)
        return sum(
            math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
            * d[t]
            * 2.2
            / (d[t] + b)
            for t in terms
            if t in d
        )

    return [score(d) for d in counts]


@dataclass
class Result:
    score: float
    confidence: str
    missing: list
    preferred_gaps: list
    matched: list
    parts: dict
    conflict: bool

    def label(self):
        return (
            "Insufficient evidence"
            if self.confidence == "Insufficient"
            else f"{self.score:.0f}/100 · {self.confidence} evidence"
        )


def assess(req, skills, years, lexical, semantic=None, applied=()):
    parts = {}
    missing = []
    preferred_gaps = []
    matched = []

    def component(key, value, weight):
        if math.isfinite(value):
            parts[key] = (min(1, max(0, value)), weight)

    groups = req.required + req.preferred + tuple((s,) for s in req.mentioned)
    for name, items, weight, gaps in [
        ("Required", req.required, 35, missing),
        ("Preferred", req.preferred, 15, preferred_gaps),
        ("Mentioned", tuple((s,) for s in req.mentioned), 10, []),
    ]:
        if items:
            hits = 0
            for group in items:
                found = set(group).intersection(skills)
                if found:
                    hits += 1
                    matched.extend(sorted(found))
                else:
                    gaps.append(" or ".join(group))
            component(name, hits / len(items), weight)
    conflict = False
    if years is not None and req.low is not None:
        conflict = years < req.low
        component("Minimum years", float(not conflict), 20)
    if groups:
        component(
            "Project or work context",
            sum(bool(set(g).intersection(applied).intersection(skills)) for g in groups)
            / len(groups),
            10,
        )
    component("Vocabulary", lexical, 15)
    if semantic is not None:
        component("Semantic", semantic, 15)
    n = len(groups)
    confidence = (
        "Insufficient"
        if not n
        else "Limited"
        if n < 3
        else "High"
        if n >= 6 and req.required
        else "Moderate"
    )
    score = (
        100
        * sum(x * w for x, w in parts.values())
        / (sum(w for x, w in parts.values()) or 1)
    )
    return Result(
        score if n else 0, confidence, missing, preferred_gaps, matched, parts, conflict
    )


def applied_skills(evidence):
    return {
        s
        for s, rows in evidence.items()
        if any(
            re.search("project|research|experience|employment|internship", sec, re.I)
            for sec, _ in rows
        )
    }


def pair(
    text,
    title,
    description,
    skills,
    years=None,
    applied=(),
    semantic=None,
    public=False,
):
    req = (public_requirements if public else requirements)(title, description)
    lexical = cosine(
        tokens(text),
        (public_tokens if public else tokens)("\n".join([title, description])),
    )
    return assess(req, skills, years, lexical, semantic, applied)


def priority(result):
    return (
        not result.conflict,
        result.confidence != "Insufficient",
        not result.missing,
        result.confidence != "Limited",
        result.score,
    )


@lru_cache(maxsize=1)
def _model(path):
    if (Path(path) / "model_quint8_avx2.onnx").is_file():
        from .minilm import MiniLM

        return MiniLM(path)
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(
        path, local_files_only=True, trust_remote_code=False, device="cpu"
    )


def semantic(query, documents):
    path = os.getenv("JOBFIT_MODEL_DIR")
    if not path or not Path(path).is_dir():
        raise ValueError("Configure a local model folder")
    model = _model(path)
    q = model.encode([query], normalize_embeddings=True)
    chunks = [
        (i, d[j : j + 650])
        for i, d in enumerate(documents)
        for j in range(0, max(1, len(d)), 600)
    ]
    result = [0.0] * len(documents)
    for start in range(0, len(chunks), 64):
        batch = chunks[start : start + 64]
        vec = model.encode([x for _, x in batch], normalize_embeddings=True)
        for (i, _), v in zip(batch, (vec @ q.T).ravel()):
            result[i] = max(result[i], float(v))
    return result


@lru_cache(maxsize=1)
def _latent_reference():
    """Fit only on the shipped public snapshot, independent of filter selections."""
    import json

    from sklearn.decomposition import TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from threadpoolctl import threadpool_limits

    path = Path(__file__).resolve().parents[1] / "data/jobs_snapshot.json"
    data = json.loads(path.read_text(encoding="utf8"))
    v = TfidfVectorizer(
        stop_words="english", min_df=2, max_features=12000, sublinear_tf=True
    )
    matrix = v.fit_transform(
        [j["title"] + " " + j["description"] for j in data["jobs"]]
    )
    with threadpool_limits(limits=1):
        model = TruncatedSVD(
            n_components=min(64, min(matrix.shape) - 1), random_state=42
        ).fit(matrix)
    return v, model


def latent(query, documents):
    """Latent semantic analysis with no model downloads or external services."""
    from sklearn.preprocessing import normalize

    v, model = _latent_reference()
    vectors = normalize(model.transform(v.transform([query] + documents)))
    return [float(max(0, x)) for x in (vectors[1:] @ vectors[0])]


def semantic_scores(mode, text, docs):
    if mode == "Local transformer":
        return semantic(text, docs)
    if mode == "Offline LSA":
        return latent(text, docs)
    return [None] * len(docs)
