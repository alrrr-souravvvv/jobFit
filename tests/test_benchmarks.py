import pytest

from evaluation.metrics import extraction, metrics
from jobfit.evidence import requirements
from jobfit.ranking import cosine, latent, semantic_scores, tokens
from jobfit.skills import (
    SKILL_PATTERNS,
    SKILL_SPECS,
    extract_skills,
    normalize_for_matching,
)
from jobfit.storage import load_snapshot


def test_metrics():
    assert metrics([0, 2, 3])["MRR"] == 0.5
    assert metrics([3, 2, 1, 0, 0])["P@5"] == 0.4
    assert metrics([3, 2, 1, 0])["NDCG@10"] == 1
    assert metrics([0, 0])["AP"] == 0
    with pytest.raises(ValueError):
        metrics([None])
    assert extraction(["a", "b"], ["b", "c"])["f1"] == 0.5


def test_lexical():
    assert cosine(tokens("C++ C#"), tokens("C++ C#")) == pytest.approx(1)
    assert cosine(tokens(""), tokens("SQL")) == 0
    assert semantic_scores("Off", "", ["", ""]) == [None, None]


def test_lsa():
    resume = "Python SQL data analyst"
    assert latent(resume, [resume])[0] == pytest.approx(1, abs=1e-5)
    assert latent(resume, [resume, "React"])[0] == pytest.approx(1, abs=1e-5)


def test_alias_fast_path():
    examples = [j.description for j in load_snapshot().jobs[::175]]
    examples += [" | ".join(spec.aliases) for spec in SKILL_SPECS]
    for text in examples:
        clean = normalize_for_matching(text)
        old = {
            s: len(p.findall(clean))
            for s, p in SKILL_PATTERNS.items()
            if p.search(clean)
        }
        assert extract_skills(text) == old


def test_experience_override():
    assert (
        requirements("Software Engineer", "Minimum 7 years experience").level
        == "senior"
    )
    assert requirements("SDE I", "").level == "entry"
    assert requirements("Engineer", "").level == "unknown"


def test_annotations():
    from evaluation.annotations import merge

    data = {"jobs": [["Engineer", "Python"]], "profiles": [["Python", 1]]}
    a = {("0", "0"): ("A", 1)}
    b = {("0", "0"): ("B", 3)}
    with pytest.raises(ValueError):
        merge(data, a, a)
    with pytest.raises(ValueError):
        merge(data, a, b)
    assert merge(data, a, b, b)["profiles"][0][2] == [3]
