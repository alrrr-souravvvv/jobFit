"""Complete judgement pools only. Grades 2 and 3 count as relevant."""

from math import log2


def metrics(grades):
    if not grades or any(g not in range(4) for g in grades):
        raise ValueError("All grades must be 0-3")
    ranks = [i for i, g in enumerate(grades, 1) if g >= 2]

    def dcg(gs):
        return sum((2**g - 1) / log2(i + 2) for i, g in enumerate(gs))

    out = {
        "MRR": 1 / ranks[0] if ranks else 0,
        "AP": sum(i / r for i, r in enumerate(ranks, 1)) / len(ranks) if ranks else 0,
    }
    for k in (1, 5, 10):
        hits = sum(r <= k for r in ranks)
        out[f"P@{k}"] = hits / k
        out[f"R@{k}"] = hits / max(1, len(ranks))
        out[f"NDCG@{k}"] = dcg(grades[:k]) / (
            dcg(sorted(grades, reverse=True)[:k]) or 1
        )
    return out


def extraction(expected, found):
    hits = len(set(expected) & set(found))
    p = hits / max(1, len(set(found)))
    r = hits / max(1, len(set(expected)))
    return dict(precision=p, recall=r, f1=2 * p * r / (p + r) if p + r else 0)
