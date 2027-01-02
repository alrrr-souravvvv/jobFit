# JobFit upgrade portfolio notes

Use only contributions you can explain and substantiate.

- Software engineering — Extended an offline Streamlit job search workflow with session-based application tracking, JSON restoration, side-by-side comparison and regression tests.
- ML engineering — Compared lexical baselines and latent semantic analysis with an explainable ranking heuristic on 48 synthetic judgements, including experience and evidence ablations.
- Data engineering — Built a versioned public feature index, source quality reporting and optional live integrations for three additional public boards.

## Historical upstream material

The following text describes the original release. Treat any first-person work or verification claim as historical and verify it before reuse.

# Resume bullets — JobFit

Every bullet and number below matches the code, tests, and bundled snapshot (31 Dec 2026). Pick the ones that fit the role you are applying to, and be ready to explain any number you keep.

## Project line (for the header)

**JobFit — Resume-to-Job Matcher** | Python, Streamlit, scikit-learn, pypdf, pytest
Personal project · [GitHub link if you publish it] · [Month Year]

## Strongest bullets (pick 2–3)

- Built a Streamlit web app that ranks India and remote job listings against an uploaded resume using an explainable 65/35 fit score: evidence-adjusted coverage across an 86-skill alias-matched taxonomy plus scaled TF-IDF cosine similarity (scikit-learn), with every score broken down in the UI.
- Designed a calibrated scoring model that damps thin skill evidence with a coverage-weighted prior, preventing postings that share only one or two boilerplate keywords from outranking genuine matches; covered by unit tests for boundary cases (zero matched skills, two-skill postings, no-skill fallback).
- Integrated 37 keyless public job sources (Greenhouse, Lever, Ashby, Workable, and SmartRecruiters career-board APIs and feeds plus Jobicy, Himalayas, RemoteOK, We Work Remotely, Arbeitnow, Remotive) with concurrent fetching, URL and role deduplication, per-source status reporting, and automatic fallback to a cached snapshot; served Remotive from cache to stay within its ~4 requests/day limit.
- Added two optional keyed India aggregators (Adzuna India and Jooble India — 39 sources total) with `.env`-based credential loading, key redaction in errors, keyed sources excluded from the bundled snapshot, and a local quota guard that counts every request in a persistent ledger and blocks calls before free-tier limits (Jooble 100/day; Adzuna per-minute/daily/weekly/monthly budgets, configurable via env vars), with at most 4 requests per source per refresh and no automatic retries; rendered Adzuna's required linked 116×23 px attribution label on its cards.
- Built local resume parsing for PDF, DOCX, TXT, and MD using pypdf and the standard library, with size, page, and character limits plus clear error handling for damaged, encrypted, or scanned files; built a pasted-JD analysis view showing matched skills, gaps, and score components.
- Wrote 207 pytest tests covering skill extraction, scoring, search filters, source parsers (including keyed Adzuna/Jooble parsers, credential redaction and quota-guard rollover/concurrency cases), snapshot storage, refresh fallback and keyed-source statuses, resume parsing, and HTML components; verified live Adzuna India and Jooble India responses with real keys and ran browser QA at desktop and mobile widths covering keyboard focus, text contrast, and reduced motion.
- Built a responsive, keyboard-accessible interface (Streamlit + custom CSS) with India-aware location and experience filters, remote-only and worldwide-remote toggles, pagination, pre-filled manual search links to seven other job boards (LinkedIn, Naukri, Indeed, Internshala, Unstop, foundit, Google Jobs) without scraping them, and a source-coverage panel that shows exactly which job boards are live, cached, failing, not configured, or live-only.

## Short version (if you only have two lines)

- Built a Streamlit app that scores and ranks 1,374 India and remote job listings against an uploaded resume using a 65/35 skill-coverage and TF-IDF model, with per-score explanations and direct apply links.
- Integrated 37 keyless public job sources plus optional keyed Adzuna India and Jooble India feeds with concurrent fetching, cached fallback, a local quota guard, and a Remotive rate-limit-safe design; wrote 207 pytest tests and ran desktop/mobile browser QA.

## Tech stack line

Python, Streamlit, scikit-learn (TF-IDF, cosine similarity), pypdf, requests, pytest, Playwright (manual browser QA), HTML/CSS

## Numbers you should be able to explain in an interview

| Fact | Value |
| --- | --- |
| Fit score | 65% evidence-adjusted skill coverage + 35% scaled TF-IDF wording similarity |
| Wording scale | TF-IDF cosine × 12, capped at 100% |
| Evidence prior | 4 units, damped by raw skill coverage so zero matched skills earns no skill credit |
| Skill taxonomy | 86 technical skills, whole-word alias matching, mention weights 1.0 / 1.5 / 2.0 |
| Snapshot | 1,374 unique jobs, built 31 Dec 2026 08:49 UTC |
| Sources | 39 total: 37 keyless in the snapshot (19 India company boards, 12 global companies hiring in India, 6 global remote boards) + 2 optional keyed live-only India aggregators (Adzuna India, Jooble India) |
| Snapshot mix | 783 India-located roles, 357 marked remote, 30 open worldwide; 785 senior / 531 mid / 58 entry by title |
| Live refresh | 36 keyless sources + up to 2 keyed sources when configured, 8 workers, per-source cached fallback, ~10–11 s keyless (11.0 s measured; 12.5 s with both real keyed sources) |
| Keyed sources | Adzuna India: own `app_id` + `app_key`, snippets only, linked “Adzuna” label ≥116×23 px; 45 jobs returned on the verification call. Jooble India: own India-domain key, free plan 100 requests/day, ≤4 requests per refresh, no automatic retries; 48 jobs returned on the verification call. Live refresh only; never stored in the snapshot |
| Quota guard | `.jobfit_usage.json` ledger (counts only); defaults Jooble 100/day, Adzuna 20/min · 200/day · 900/week · 2,400/month; env-overridable; blocks before sending; verified in UI with lowered limits → 0 keyed requests |
| Remotive | Served from the snapshot in the app; only the manual snapshot script calls its API (~4 requests/day limit) |
| Tests | 207 pytest tests passing |
| Resume limits | 5 MB, 8 PDF pages, 40,000 extracted characters; PDF/DOCX/TXT/MD |

## Honest framing

- **Say "heuristic priority score", not "ATS score".** The README and UI say this explicitly; it knows nothing about projects, interviews, or an employer's actual ATS.
- **Say "TF-IDF + skill taxonomy", not "AI/LLM-powered".** No model or LLM is used for matching.
- **Say "live refresh on demand with a bundled snapshot", not "real-time job feed".** The bundled snapshot was built from 36 live keyless source calls (Remotive carried over from cache); the page starts from the snapshot and refreshes only when the user clicks.
- **Say "37 curated keyless sources in the snapshot plus 2 optional keyed India aggregators", not "all India jobs".** India coverage is limited to public ATS career boards and official feeds, remote boards, and — when keys are configured — Adzuna India and Jooble India; the snapshot had 58 entry-level roles out of 1,374, which is why the app links out to Internshala, LinkedIn, Naukri, and other boards instead of pretending to cover them.
- **Say "verified with real Adzuna India and Jooble India API keys on 1 Jan 2027 (45 and 48 jobs on the test searches) and covered by mocked-HTTP unit tests", not "continuously monitored integration".** Live calls depend on your own free keys in `.env` and on their daily/monthly quotas; the local guard keeps usage below conservative budgets.

## Do not claim (unless it becomes true later)

- Scraping or covering LinkedIn, Naukri, Indeed, Internshala, or Unstop (the app only opens pre-filled manual search links)
- Guaranteed Adzuna free-plan limits across all accounts (Adzuna shows the exact limits for your plan in your account; the guard uses conservative defaults and env overrides)
- A deployed public URL, real users, or usage numbers — deployment was not part of this build
- "Real-time" updates or a scheduled refresh
- Auto-apply, accounts, login, or a database
- ATS compatibility scoring or resume rewriting
- "100% accurate" matching or "thousands of jobs" (the snapshot has 1,374)
