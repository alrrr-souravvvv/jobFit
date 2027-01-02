# Previous upgrade verification

This historical report covers the 236-test base. See [current release](../RELEASE.md) for later work and outstanding gates.

# Release verification and remaining work

Base commit 7e26f42c9ee99db7f26395fab25d47df45283863. The archive is a complete source tree. All 207 original tests were kept. On Python 3.12.16 with requirements-dev.txt, the expanded suite passed 236 tests from a clean extraction. Statement coverage of jobfit was 91% with pytest-cov. Top-level app.py is outside that denominator. This is an implementation review, without an independent second reviewer.

## Regression matrix

| Work | Verification | Follow-up |
|---|---|---|
| Classic | Original tests, upload parser fixtures, source tests and snapshot compatibility | Live keyed services were not exercised |
| Evidence | Pair invariance, dates, alternatives, sparse inputs, region and unknown cases | Validate rules with real annotated resumes |
| Search | AppTest pasted a resume, saved and cleared jobs, switched back and removed the resume | More cross-device interaction testing |
| Presentation | Chromium at widths 390, 768, 1366 and 1920 showed no document-width overflow | Screenshots sample the initial view only |
| Inventory | 1,374 bundled jobs from 371 companies, same original snapshot | Rebuild regularly and verify availability |
| Additional feeds | Public payloads from Rubrik, Stripe and Databricks parsed with the existing India-aware adapter. Fallback covered with fixtures | Availability and current vacancies vary |
| Ranking | Synthetic grades, BM25, TF-IDF, overlap, Jaccard, Classic, Evidence, offline LSA and ablations | Human judgements and calibration outstanding |
| Distribution | Local lint, source archive, Dockerfile and Actions workflow | Docker, hosted CI and optional transformer were not run |

## What changed

Description-aware rules classified 85 possible entry roles, 269 mid, 763 senior and 257 unknown. The 58 Classic entry labels remain reproducible. These counts cover all occupations and countries. They do not represent confirmed fresher opportunities. The first pass had 104 entry roles before reviewing contradictory titles and contract durations. 517 postings had dates older than 30 days at assessment. Age does not prove closure. The deduplication rules found no further exact-rule duplicates in the shipped pool. That is not a measurement of residual duplication.

Baseline Classic timing for 100 / 1,000 / 5,000 / 10,000 rows was 2.27 / 21.37 / 121.75 / 232.12 seconds in one run. The initial timing process used the host scikit-learn environment. The final pinned environment measured 0.47 / 4.31 seconds for Classic at 100 / 1,000. These are indicative timings from a shared CPU with different dependency environments. Avoid claiming a controlled speedup. Evidence pair scoring for 1,000 rows took about 0.31 seconds on first pass and 0.06 seconds warm. Repeated workloads above 1,374 reuse jobs. See evaluation/results/performance.json. These exclude UI rendering, filtering and sorting for the Evidence path.

Synthetic NDCG@10 was 0.9136 for Classic and 0.9882 for Evidence. Removing years reduced the latter to 0.9567. Adding LSA or removing section context made no difference on these examples. The tiny designed pool cannot establish superiority. The optional semantic signal remains off by default.

## Limits and next experiments

* Collect independent judgements with evaluation/annotations.py. Report uncertainty and subgroup performance before claiming a 9/10 rating. No real-world match accuracy has been established.
* The 300-role early-career target is unmet. New feeds are live only. No refresh rewrote the shipped original snapshot.
* Requirement parsing is English and rule-based. Nested alternatives, conflicting skill-specific years, degree equivalence, jurisdiction and timezone eligibility need manual review. A project mention is evidence of context only. The original 86-skill taxonomy remains limited.
* The tracker is session-based with deliberate export and import. No automatic historical database, scheduled expiry checks, persistent embedding index, trained ranking model or cross-encoder is included.
* BM25 is an evaluation baseline. Scores use heuristic weights. There is no validated probability calibration, held-out human test set or independent review. Semantic transformer support requires local weights.
* Verify the Docker build and Actions matrix externally. Use a separate branch to review the changes. No repository push or deployment was performed.
