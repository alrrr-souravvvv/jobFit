# Evaluating JobFit

Run these from the project root after installing requirements-dev.txt.

```bash
python -m evaluation.evaluate
python -m scripts.benchmark
python -m scripts.audit_snapshot
```

## Dataset card and protocol

synthetic.json has four fictional candidate profiles, twelve invented roles and 48 developer-assigned judgements. It tests ordering and obvious eligibility conflicts. Its repeated vocabulary, small size and hand-designed cases make it unsuitable for claims about hiring outcomes or the wider market. No model was trained on the grades. LSA uses only the public snapshot. BM25 and the Classic comparison use the job pool. The TF-IDF baseline uses scikit-learn defaults.

The scorecard averages over profiles. P@k divides by k. Recall and AP consider grades 2 or 3 relevant, with zero for an empty relevant set. NDCG uses exponential gain. Only complete pools are accepted. The error arrays identify low grades in the top three and relevant jobs missed in the top five. Indices are zero-based. Comparisons hold input order fixed. The benchmark has no location fields and measures the scorer excluding the UI's region priority.

## Collect independent judgements

Create evaluation/private/ locally. Keep candidate data outside Git. Use anonymised or consented examples only. Copy the structure of synthetic.json into evaluation/private/pool.json. Each profile can omit the grade list for annotation. Include a short plain-text resume and years as a number or null. Every reviewer must grade every job in a given pool. For larger projects split into separate complete pools, for example 50 profiles with 30 jobs each. Include a mix of strong matches, plausible distractors, seniority mismatches and unrelated jobs. Avoid repeated candidates and near-duplicate descriptions across development and test pools.

```bash
python -m evaluation.annotations evaluation/private/pool.json > evaluation/private/blank.csv
python -m evaluation.annotations evaluation/private/pool.json evaluation/private/a.csv evaluation/private/b.csv evaluation/private/resolved.csv > evaluation/private/reviewed.json
python -m evaluation.evaluate evaluation/private/reviewed.json
```

Reviewers fill separate copies of blank.csv, assigning unique reviewer identifiers and recording evidence in notes. Keep original IDs. Grade 0 means unsuitable due to a clear conflict or unrelated work. Grade 1 means weak overlap with essential gaps. Grade 2 means plausible with manageable gaps. Grade 3 means strong alignment with the core tasks and explicit qualifications. Missing information warrants a review note. Do not show reviewers model scores. Resolve disagreements independently and supply those rows in resolved.csv. Omit that argument when both passes agree. The tool prints quadratic weighted kappa and disputed IDs on stderr. Review all disagreements before running the evaluation. Do not tune against the final held-out pool.

## Results

See results/benchmark.json for synthetic ranking and ablations, results/performance.json for timing and results/snapshot.json for inventory. Rebuild after changing the scoring method or snapshot. Add --hybrid to evaluation.evaluate only with a compatible local transformer installed. Repeating the snapshot increases workload size without increasing the number of unique jobs.
