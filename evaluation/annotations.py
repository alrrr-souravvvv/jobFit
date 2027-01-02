"""Create blank review sheets and reconcile two complete independent passes."""

import csv
import json
import sys
from pathlib import Path

from sklearn.metrics import cohen_kappa_score


def rows(data):
    for i, profile in enumerate(data["profiles"]):
        for j, (title, body) in enumerate(data["jobs"]):
            yield (str(i), str(j)), [profile[0], profile[1], title, body]


def template(data, out):
    writer = csv.writer(out)
    writer.writerow(
        [
            "candidate",
            "job",
            "resume",
            "years",
            "title",
            "description",
            "reviewer",
            "grade",
            "notes",
        ]
    )
    for ids, values in rows(data):
        writer.writerow([*ids, *values, "", "", ""])


def read_sheet(file):
    grades = {}
    with open(file, encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["candidate"], row["job"]
            if (
                key in grades
                or not row["reviewer"].strip()
                or row["grade"] not in ("0", "1", "2", "3")
            ):
                raise ValueError("Incomplete or repeated review: " + str(key))
            grades[key] = row["reviewer"], int(row["grade"])
    return grades


def merge(data, first, second, resolutions=None):
    keys = [k for k, _ in rows(data)]
    if set(first) != set(keys) or set(second) != set(keys):
        raise ValueError("Missing or unexpected pairs")
    if any(first[k][0] == second[k][0] for k in keys):
        raise ValueError("Reviewers must differ")
    a, b = ([sheet[k][1] for k in keys] for sheet in (first, second))
    disagreement = [k for k in keys if first[k][1] != second[k][1]]
    kappa = (
        cohen_kappa_score(a, b, labels=[0, 1, 2, 3], weights="quadratic")
        if len(set(a + b)) > 1
        else None
    )
    print("Weighted kappa", kappa, "Disagreements", disagreement, file=sys.stderr)
    if disagreement and not resolutions:
        raise ValueError("Provide an adjudication sheet for disagreements")
    grades = dict(first)
    for k in disagreement:
        grades[k] = resolutions[k]
    return dict(
        kind="reviewed pool",
        jobs=data["jobs"],
        profiles=[
            [p[0], p[1], [grades[str(i), str(j)][1] for j in range(len(data["jobs"]))]]
            for i, p in enumerate(data["profiles"])
        ],
    )


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    if len(sys.argv) == 2:
        template(data, sys.stdout)
    else:
        print(json.dumps(merge(data, *(read_sheet(p) for p in sys.argv[2:]))))
