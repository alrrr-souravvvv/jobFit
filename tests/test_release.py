import os

import pytest

from jobfit.evidence import early_signal, region, requirements
from jobfit.extra_boards import BOARDS
from jobfit.models import Job
from jobfit.ranking import semantic


def test_boards():
    assert len({s.key for s in BOARDS}) == 7
    assert not any(s.requires_key for s in BOARDS)


@pytest.mark.parametrize(
    "title,body,result",
    [
        ("Engineer", "0 to 2 years of experience", "Explicit zero minimum"),
        ("Freshers", "", "Entry title only"),
        ("Engineer", "1 year of experience", "One year minimum"),
        ("Senior Engineer", "0-1 years of experience", None),
        ("Developer", "", None),
    ],
)
def test_early(title, body, result):
    assert early_signal(requirements(title, body)) == result


@pytest.mark.parametrize(
    "loc", ["Remote - US", "Canada", "United States (Remote)", "EU"]
)
def test_region(loc):
    assert (
        region(Job("1", "test", "Dev", "Company", loc, "", "", remote=True))
        == "Restricted"
    )


@pytest.mark.skipif(not os.getenv("JOBFIT_MODEL_DIR"), reason="Optional local model")
def test_local_inference():
    q = "Python data analysis and statistics"
    other = "Retail sales assistant"
    one = semantic(q, [q])[0]
    two = semantic(q, [other, q])
    assert one > 0.99 and two[0] < two[1] and one == pytest.approx(two[1], abs=1e-5)
