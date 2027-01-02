# JobFit

[Current release guide, optional MiniLM installation and verification](docs/RELEASE.md)

**Upgrade guide** · [Installation, GitHub upload and demo](docs/UPGRADE.md) · [Evaluation](evaluation/README.md) · [Verification and limitations](docs/implementation/FINAL_AUDIT.md)

Choose **Classic** for the original workflow or **Evidence v2** for editable skills, years, requirement-aware ranking, offline latent semantic analysis, job comparison and seven optional additional boards. Use **Saved jobs** to track applications and export or restore JSON. The original snapshot and Classic scorer remain available. The original tabs are now labelled Find jobs, Match JD and Guide.

![Evidence search](docs/screenshots/evidence-1366.png)

## Classic workflow

**Resume-to-role matching for India and remote roles.** Upload a resume, filter for India or remote, and see open jobs ranked by the skills you can prove — with a plain-English reason behind every score and a direct link to the original posting. You can also paste a single job description to see matched skills, gaps, and the exact numbers behind the fit score.

JobFit is a local [Streamlit](https://streamlit.io/) app for students and early-career engineers targeting AI/ML or software roles in India. It is **not** an auto-apply bot, **not** an ATS scanner, and has no accounts, database, or paid APIs. Two optional free keyed sources (Adzuna India and Jooble India) stay off unless you add your own API keys to a local `.env` file.

![Find jobs tab](docs/screenshots/find-jobs.png)

## Quick start

Requirements: Python 3.9+ (built and tested on Python 3.9.6).

```bash
cd jobfit
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Open the URL Streamlit prints (default <http://localhost:8501>). The app loads instantly from the bundled snapshot and makes **no job-board requests** until you press **Find live jobs now**.

- Streamlit's first-run email prompt and usage stats are disabled in `.streamlit/config.toml` (`server.showEmailPrompt = false`, `browser.gatherUsageStats = false`). JobFit never asks for an email.
- To use a different port: `.venv/bin/streamlit run app.py --server.port 8533`.

### Optional: enable Adzuna India and Jooble India (keyed sources)

The app works fully without keys. If you want two extra India job feeds on live refresh:

1. Get a free Adzuna `app_id` + `app_key` at <https://developer.adzuna.com/signup> (no payment details).
2. Get a free Jooble key at <https://in.jooble.org/api/about> — request it on the **India** domain; Jooble keys are country-specific (free plan: 100 requests/day per key).
3. Copy `.env.example` to `.env` in the project root and fill in the values:

```bash
cp .env.example .env
# then edit .env:
# ADZUNA_APP_ID=...
# ADZUNA_APP_KEY=...
# JOOBLE_API_KEY=...
```

4. Reload the app page in your browser (no server restart needed — `.env` is re-read on each page load and refresh), then press **Find live jobs now**. Restart Streamlit if you later move keys into shell `export`s.

Notes:

- `.env` is gitignored and read only on this machine. Values already exported in your shell override `.env`.
- Keys are never rendered in the page, written to logs, or stored in `data/jobs_snapshot.json`. Error messages redact configured key values.
- Keyed sources are fetched **only** when you press **Find live jobs now** — never on page load — and are never part of the bundled snapshot.
- **Local quota guard:** every keyed request is counted in `.jobfit_usage.json` (gitignored; counts only, never keys). JobFit refuses a request that would exceed its conservative budgets — **Jooble 100/day; Adzuna 20/minute, 200/day, 900/week, 2,400/month** — and shows a `Local quota guard: …` message in the source panel instead. Keyed requests are never retried automatically, so each refresh spends at most 4 requests per source (one per active role keyword). The Adzuna limits for your plan are shown in your Adzuna account; lower (or raise) the budgets with `JOOBLE_DAILY_LIMIT`, `ADZUNA_PER_MINUTE_LIMIT`, `ADZUNA_DAILY_LIMIT`, `ADZUNA_WEEKLY_LIMIT`, `ADZUNA_MONTHLY_LIMIT` in `.env`.
- With no keys, the source panel shows **Keys missing** (`Not configured`) for both sources and nothing changes in the keyless flow.

## What you can do

### 1. Find jobs

- **Resume input:** upload a PDF, DOCX, TXT, or MD file (up to 5 MB, 8 PDF pages, 40,000 characters) or paste the text. Parsing happens locally in memory with `pypdf` and the standard library.
- **Filters:**
  - **Role keywords** — up to 4 queries, comma/semicolon/newline separated. A job must match at least one. Intent words such as "internship", "remote", or "fresher" are ignored when matching role text; use the experience and remote filters for those.
  - **Location** — India-aware: recognises Indian cities, states, union territories, and common aliases. Defaults to `India`.
  - **Experience level** — Entry + mid-level (default), Entry, Mid-level, Senior, or Any. Inferred from the job **title only**.
  - **Remote only** — keeps roles the source marks as remote.
  - **Include worldwide remote roles** — adds roles open worldwide when you filter by a country or city; disabled for empty, Remote, or Worldwide locations.
- **Ranked cards:** fit score ring and band, matched skills, location, source, posted date, and a **Why this score & full description** expander with the raw numbers. 12 jobs per page.
- **Apply links:** every card links to the original posting on the source site (new tab, `rel="noopener noreferrer"`). JobFit never submits applications.
- **Optional keyed sources (Adzuna India, Jooble India):** live refresh queries each active role keyword (up to 4) with your current location, using at most 4 requests per source per refresh, and stops locally before the free-tier budgets are exceeded (see the quota guard above). Adzuna cards carry the linked **Adzuna** label its terms require (116×23 px minimum, pointing to <https://www.adzuna.in/>). Both sources are off unless `.env` has their keys, and nothing from them is stored in the snapshot.
- **Other board search links:** for each active role keyword (up to 4), pre-filled search links open LinkedIn, Naukri, Indeed India, Internshala (internships for entry searches, jobs otherwise), Unstop, foundit, and Google Jobs in a new tab. JobFit never requests those sites — the links exist so you can check roles the public feeds miss.
- **Source status panel:** lists all 39 sources in four groups with status (live, cached, fallback, failed, keys missing / not configured, live only, skipped), job counts, and any fetch error.
- **No resume yet?** The snapshot pool is shown newest-first with an "Add resume" prompt so you can still browse before uploading.

### 2. Match a job description

Paste a single job description (40–20,000 characters) to compare it against your active resume.

- Fit score + band, skill evidence, wording similarity, matched skills ("On your resume"), and gaps ("In the description, not on your resume").
- A **stale notice** appears if the description or your resume changes after analysing.
- The Analyze button stays disabled until a resume is loaded, and the app explains why; a clear inline error appears if the description is too short. The text box stops at 20,000 characters (analysis also truncates to that limit).
- Nothing in this tab leaves the local app.

![Match a job description tab](docs/screenshots/jd-match.png)

### 3. How it works

An in-app page explaining where jobs come from, how the snapshot/refresh works, what the score is and isn't, the limits below, and data/attribution. [Mobile view](docs/screenshots/mobile-jd-match.png).

## How Classic matching works

Skill extraction uses a curated taxonomy of **86 technical skills** with lowercase aliases, matched as whole words (case-insensitive). A skill mentioned 1, 2, or 3+ times in a posting gets weight 1.0, 1.5, or 2.0 respectively.

```
text_score   = min(1, tfidf_cosine(resume, job) × 12)
raw_coverage = matched_skill_weight / total_skill_weight
skill_score  = (matched_skill_weight + 4 × raw_coverage × text_score) / (total_skill_weight + 4)
fit          = round(100 × (0.65 × skill_score + 0.35 × text_score))
```

- **TF-IDF:** scikit-learn unigrams + bigrams, English stop words, sublinear TF, cosine similarity between the resume and `title + tags + description`.
- **Why ×12:** raw cosines between a one-page resume and a long posting are small (typically below 0.10), so wording is scaled before being compared with skill evidence. It is capped at 100%.
- **Classic prior limitation** — When the wording signal reaches 1, the adjustment equals raw coverage. Sparse postings may receive full credit. Evidence v2 exposes limited support separately.
- **No recognised skills in a posting:** the score falls back to raw TF-IDF cosine only, unscaled.
- **Job text limit:** descriptions are capped at 5,000 characters.
- **Sort order:** fit score desc, skill coverage desc, wording similarity desc, published date desc, title asc.

| Band | Fit score |
| --- | --- |
| Strong match | 75–100 |
| Good match | 55–74 |
| Partial match | 35–54 |
| Low match | 0–34 |

This is a prioritisation heuristic, not an ATS score. Every card's "Why this score" section shows the raw coverage, adjusted skill evidence, cosine, scaled wording score, and final fit so you can audit any number yourself. JobFit never invents skills: gaps are listed as gaps.

## Job sources and coverage

Snapshot built **31 December 2026, 08:49 UTC** from **37 keyless public sources** — **1,374 unique jobs** after deduplication. The source registry has **39 sources** in total: those 37 plus **2 optional keyed India aggregators** (Adzuna India and Jooble India) that are fetched only during a live refresh when their API keys are configured and are **never** stored in the snapshot.

| Group | What it covers | Sources | Snapshot jobs |
| --- | --- | --- | --- |
| India company boards | India-focused companies on Greenhouse, Lever, Ashby, Workable, and SmartRecruiters | 19 | 567 |
| Global companies hiring in India | Global companies on Greenhouse, Workable, and SmartRecruiters; reduced to India-located or worldwide roles | 12 | 216 |
| India job boards (optional keys) | Adzuna India and Jooble India — live refresh only when API keys are configured | 2 | 0 (never stored in the snapshot) |
| Global remote boards | Remote-first job boards | 6 | 591 |
| **Total** | | **39** (37 keyless + 2 keyed) | **1,374** |

**The 39 sources:**

- **India company boards (19):** Greenhouse · Groww, Sigmoid, Glance, Observe.AI, InMobi, Turing; Lever · Meesho, Zeta, CRED, Paytm; Ashby · Sarvam AI, Atlan; Workable · Innovaccer, Weekday AI, Digitals AI, Raydar; SmartRecruiters · Swiggy, ixigo, Freshworks.
- **Global companies hiring in India (12):** Greenhouse · Twilio, GitLab, Elastic, Celonis, Deliveroo; Workable · Mercari India; SmartRecruiters · NielsenIQ, Nagarro, SIXT, Tieto, SAP, Sia.
- **India job boards — optional keys (2):** [Adzuna India](https://www.adzuna.in/) (free `app_id` + `app_key` from [developer.adzuna.com/signup](https://developer.adzuna.com/signup)), [Jooble India](https://in.jooble.org/) (free India-domain key from [in.jooble.org/api/about](https://in.jooble.org/api/about); 100 requests/day). See [Optional: enable Adzuna India and Jooble India](#optional-enable-adzuna-india-and-jooble-india-keyed-sources).
- **Global remote boards (6):** [Jobicy](https://jobicy.com/), [Himalayas](https://himalayas.app/), [RemoteOK](https://remoteok.com/), [We Work Remotely](https://weworkremotely.com/), [Arbeitnow](https://www.arbeitnow.com/), [Remotive](https://remotive.com/).

**Snapshot composition:** 783 roles located in India, 357 flagged remote, 30 open worldwide. Experience inferred from titles: 785 senior, 531 mid, 58 entry. All 1,374 jobs have an apply URL; 1,373 have a description.

> **Coverage is a curated list, not the whole market.** India coverage is limited to public ATS career-board APIs and official job feeds (Greenhouse, Lever, Ashby, SmartRecruiters, Workable), public remote boards, and — only when you add your own free API keys — Adzuna India and Jooble India. It is **not** a complete picture of the India job market, and entry-level roles are a small share of what these boards carry (58 of 1,374 in the snapshot). LinkedIn, Naukri, Indeed, Internshala, and Unstop are not scraped (login-walled / terms of service) — JobFit offers pre-filled manual search links to them instead and never requests those sites server-side. No paid job API is used. For internships, also check Internshala, LinkedIn, Naukri, and company career pages directly.

### Snapshot and live refresh

- On load, the app reads `data/jobs_snapshot.json`. This is why the first view is instant and works offline. No job board or keyed API is called on page load.
- **Find live jobs now** fetches the **36 keyless live sources** concurrently (8 workers, two attempts, 5 s connect / 15 s read timeouts; about 10–11 seconds in practice), plus **Adzuna India and Jooble India** when their keys are configured and at least one role keyword is active (36–38 sources total). It falls back to cached jobs for any source that fails, re-deduplicates, and shows the result in the source status panel.
- **Keyed sources** (`requires_key=True`) are never stored in the snapshot and are skipped by `scripts/refresh_snapshot.py`. What you see in the source panel:
  - **Keys missing / Not configured** — `ADZUNA_APP_ID` + `ADZUNA_APP_KEY` and/or `JOOBLE_API_KEY` are not set; no request is made.
  - **Live only** — keys are set, and the source will be fetched the next time you press **Find live jobs now**.
  - **No keywords / Skipped** — keys are set but the role-keyword filter is empty. Add a role keyword to include it.
  - Each keyed source makes **at most 4 requests per refresh** (one per active role keyword) and sends your active location, falling back to `India` for empty, Remote, or Worldwide locations.
  - **Local quota guard:** before each keyed request, JobFit checks `.jobfit_usage.json` against conservative budgets and blocks the call if it would exceed them (Jooble 100/day; Adzuna 20/minute, 200/day, 900/week, 2,400/month by default — configurable in `.env`). Blocked calls show `Local quota guard: …` as a failed source row and send **no** network request. Keyed requests are sent once, with no automatic retry, so the ledger matches what was actually sent.
  - Jooble's free plan allows **100 requests/day** per key (resets midnight UTC). If Jooble still returns `429` (for example because another app shares the key), it is shown as a failed source with a quota message and is **not retried**; 401/403 errors show a secret-free hint to check the key names.
- **Remotive** allows roughly **4 API requests per day**. The app always serves Remotive from the snapshot and never calls its API during live refresh. Only the manual snapshot refresh script calls it.
- Deduplication removes repeated canonical URLs and repeated `(company, title, location)` roles, keeping the first occurrence in priority order: India company boards → global companies hiring in India → India job boards (optional keys) → global remote boards.

Rebuild the snapshot manually when you want fresh data:

```bash
# Full refresh: calls all 37 keyless sources including Remotive (use sparingly)
.venv/bin/python scripts/refresh_snapshot.py

# Skip Remotive and carry its previous cached jobs over (36 live sources)
.venv/bin/python scripts/refresh_snapshot.py --skip-rate-limited
```

The snapshot script never calls Adzuna or Jooble (keyed sources are live-refresh only and excluded from `data/jobs_snapshot.json`).
Options: `--path PATH` (or `$JOBFIT_SNAPSHOT_PATH`), `--max-workers N`.

## Privacy

- Your resume is processed **in memory** for the current Streamlit session only. It is not written to disk, not saved to a database, and not sent to any job board or third party.
- Uploaded files travel only from your browser to the Streamlit server running on `localhost`.
- Removing the resume in the sidebar clears it from the session.
- **Optional API keys:** `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `JOOBLE_API_KEY` are read from your shell environment or the gitignored `.env` file on this machine. They are never rendered in the page, written to logs, or saved in `data/jobs_snapshot.json`; error messages pass through a redaction step. `.env.example` contains only empty placeholders. Live refresh sends Adzuna/Jooble only your role keywords and location — never your resume. The local quota ledger `.jobfit_usage.json` (gitignored) stores request counts and time windows only — never key values. (Adzuna's own API returns apply URLs containing your `app_id` as a `utm_source` tracking parameter; that is a public app identifier required by Adzuna, not the secret `app_key`.)
- No accounts, no analytics, no telemetry (`browser.gatherUsageStats = false`), no email prompt.

## Limits worth knowing

- **Curated coverage, not the whole market** — see the coverage note above. Adding companies means editing `SOURCE_SPECS` in `jobfit/sources.py`.
- **Keyed sources are optional and quota-limited** — Adzuna's free tier is intended for personal job search/evaluation and returns short descriptions (snippets); full descriptions and derived statistics require a commercial licence. Adzuna's terms say your exact plan limits are shown in your account; the free tier is commonly reported as 25 requests/minute, 250/day, 1,000/week and 2,500/month. Jooble's free plan allows 100 requests/day for an India key (from `in.jooble.org`, resets midnight UTC). Each refresh spends at most 4 requests per source, one per role keyword, and **the local quota guard blocks requests before these limits** — Jooble 100/day; Adzuna 20/minute, 200/day, 900/week, 2,400/month by default, adjustable in `.env` (`JOOBLE_DAILY_LIMIT`, `ADZUNA_PER_MINUTE_LIMIT`, `ADZUNA_DAILY_LIMIT`, `ADZUNA_WEEKLY_LIMIT`, `ADZUNA_MONTHLY_LIMIT`). The guard counts requests in `.jobfit_usage.json` on this machine only; keyed calls are not retried automatically. A quota or auth failure still appears as a failed source in the panel if the provider returns 401/403/429 (for example when another app uses the same key).
- **Aggregator listings are pointers** — Adzuna and Jooble results link back to their own listing pages (`www.adzuna.in/details/...` tracking redirects and `in.jooble.org/desc/...` listing pages) and may duplicate roles already found on company boards; duplicates are merged in favour of direct company boards. Jooble listings flagged `expired` are skipped.
- **Experience is inferred from titles** — senior/lead/manager/architect count as senior; intern/junior/graduate/trainee as entry; everything else is mid. A "Senior" requirement written only in the description will not be detected.
- **Location is text-based** — Indian cities/states/aliases and worldwide phrases are recognised in the location string; a role listed only as "Remote" may be remote anywhere or from a specific country.
- **Listings change hourly** — a role can close or age out after a refresh; always confirm details on the original posting.
- **Scoring is a heuristic** — the score knows nothing about your projects, interviews, or visa status, and TF-IDF can be fooled by shared jargon. Use it to prioritise reading, not as a verdict.
- **Resume parsing limitations** — scanned/image PDFs have no extractable text (the app asks you to paste text instead); PDFs are read up to page 8; files are capped at 5 MB and 40,000 extracted characters.
- **No auto-apply, no login, no database** — intentionally out of scope for this MVP.

## Tests and verification

```bash
.venv/bin/pytest
```

**247 tests passed on Python 3.12 with MiniLM in the upgrade verification, including all 207 original tests** (pytest 8.4.2). The suite covers:

- skill extraction and alias edge cases (whole-word matching, "Git / GitHub", "Artificial Intelligence")
- fit-score math, prior damping, no-skill fallback, ranking order, and band thresholds
- filters: role-query matching, experience classification, India-aware location matching, remote and worldwide flags
- source parsing/normalisation for every platform — including Workable markdown feeds, SmartRecruiters postings and detail sections, inactive-posting skips, and partial-detail fallbacks — plus deduplication and per-source error capture
- **keyed sources:** `.env` parsing (quotes, `export`, comments, malformed lines), environment-over-file precedence, credential checks, secret redaction, Adzuna/Jooble parsers and fetch flow with mocked HTTP (per-role requests, ≤4 role queries, location fallback to India, Jooble POST body, `.NET` 7-digit timestamps, expired-job skips, partial results kept, key-free error messages including 401/403/429 hints, no automatic retries so every request is counted), and snapshot specs excluding keyed sources
- **local quota guard (`jobfit/quota.py`):** per-window counting (Adzuna minute/day/week/month, Jooble day), independent window rollover, blocking before a request is sent, env/.env limit overrides with invalid-value fallback, corrupt-ledger recovery, concurrent calls never exceeding the limit, no credential values in the ledger, and keyed fetchers making zero network calls once the budget is spent
- snapshot storage round-trip and validation (including optional attribution fields and legacy snapshots without them)
- service orchestration: initial snapshot outcome, live refresh, cached fallback, rate-limited carry-over, keyed statuses (`Not configured`, `Live only`, `Skipped`) and filter-context hand-off
- resume extraction: PDF/DOCX/TXT/MD, size/page/character limits, broken and encrypted files
- UI orchestration: filter defaults/parsing, pagination, JD validation, stale-signature logic, pre-filled board deep links (location, remote-only, experience and empty-query variants)
- component HTML: escaping, heading markup, card/source/board-link/JD/empty/error output, the linked Adzuna attribution label (safe URL/label required), and keyed status pills/rows

**Original upstream browser QA, retained as historical context** was run with Playwright (headless Chrome) on 1 Jan 2027 at 1440×900 and 390×844.

*Unconfigured (no `.env`) on the real app:*

- Snapshot load: 1,374 jobs, 39 sources in four groups (19 / 12 / 2 / 6), hero “36 fetchable live + 2 keyed + 1 cached”, pills `37 cached` + `2 not configured`, expander `39 sources · 0 live · 37 cached · 0 failed · 2 not configured`; the optional group shows two `KEYS MISSING` rows naming `ADZUNA_APP_ID`/`ADZUNA_APP_KEY` and `JOOBLE_API_KEY`
- **Live refresh through the UI:** completed in 11.0 s with 36 live, 1 cached (Remotive), 2 not configured, 0 failed; pool 1,375; the browser network log showed only `localhost:8533` (plus Streamlit's own Material Symbols font from `fonts.gstatic.com`) — no request was made to Adzuna, Jooble, or any job board
- **With resume uploaded:** 217 matching roles, top card Data Scientist (Sigmoid, 63 Good); README screenshot regenerated (`docs/screenshots/find-jobs.png`)
- How it works tab: updated source list (39 sources, optional keyed group), keyed-source `.env` instructions, quota and attribution notes
- 0 console errors or warnings, no horizontal overflow, single `<h1>`

*With real Adzuna/Jooble keys in `.env` (1 Jan 2027):*

- Both live APIs answered: **Adzuna India 45 jobs** (3.9 s direct; 5.8 s in the UI refresh) and **Jooble India 48 jobs** (0.7 s direct; 0.8 s in the UI refresh)
- Page load with keys present, no server restart after editing `.env`: pills `37 cached` + `2 live only`; optional group shows two `LIVE ONLY` rows
- **Find live jobs now** with role keyword `Machine Learning Engineer`: 12.5 s → `38 live · 1 cached · 0 failed`; keyed group `2/2 live · 93 jobs`; pool 1,468 jobs; 90 matching roles
- Adzuna cards carried the linked Adzuna label measured **116 × 23 px** at 1440×900 and 390×844 (`href="https://www.adzuna.in/"`, `target="_blank"`, `rel="noopener noreferrer"`); Jooble cards had none; apply links pointed to `www.adzuna.in/details/...` and `in.jooble.org/desc/...`; 0 console errors, no horizontal overflow, browser network only `localhost:8533` + `fonts.gstatic.com`
- `ADZUNA_APP_KEY` and `JOOBLE_API_KEY` appeared nowhere in the page, server logs, or snapshot; `ADZUNA_APP_ID` appeared only inside Adzuna's own returned apply URLs (`utm_source=...`), a public tracking identifier required by Adzuna
- **Quota guard in the UI:** a temporary server started with `ADZUNA_DAILY_LIMIT=1` and `JOOBLE_DAILY_LIMIT=1` (the ledger already held 4 Adzuna and 3 Jooble requests from the checks above) produced `36 live · 1 cached · 2 failed`; both keyed rows showed `Local quota guard: … daily limit reached …` with 0.0 s, the ledger counts stayed unchanged, and no keyed request was sent

*Keyed path (local QA wrapper in gitignored `.qa/`: fake env keys + fixture Adzuna/Jooble payloads substituted for the two fetchers so the real APIs were not called):*

- Initial view with keys present: pills `37 cached` + `2 live only`; optional group shows two `LIVE ONLY` rows (“fetched only when you press Find live jobs now”)
- After entering role keyword `QA Adzuna Fixture` and pressing **Find live jobs now**: 9.5 s, 38 live (36 keyless + 2 keyed), 1 cached, 0 failed; pool 1,379 (1,375 + 4 fixtures); 4 matching roles
- Keyed fetchers received the active context: `role_queries=["QA Adzuna Fixture"]`, `location="India"`
- **Adzuna attribution label:** measured **116 × 23 px** on both 1440×900 and 390×844, text `Adzuna`, `href="https://www.adzuna.in/"`, `target="_blank"`, `rel="noopener noreferrer"`; Jooble cards had no attribution label; apply links pointed to the Adzuna redirect and `in.jooble.org/jdp/...`
- No horizontal overflow at 390 px (390 = 390); fake keys never appeared in the DOM or server logs; network only `localhost:8534` + `fonts.gstatic.com`; 0 console errors
- Reduced motion (`prefers-reduced-motion: reduce`): card/attribution/apply/summary transition and animation durations collapse to 1e-06 s, `scroll-behavior: auto`; attribution link matches `:focus-visible` with a 2 px accent outline (3 px offset)

Earlier QA passes (steps 1–5) covered resume upload for PDF/TXT/DOCX, broken-PDF errors, the paste flow and Remove resume; JD analysis, stale notice and validation error; filters, empty state with suggestions, Reset filters, Remote only and pagination; 28 pre-filled board deep links with keyboard focus and reduced motion; the expanded Workable/SmartRecruiters source list. Unchanged parts of the code were not re-tested in the latest pass.

**Not verified:** Safari/Firefox, real-device mobile browsers, a real screen-reader pass (VoiceOver/NVDA), clicking the Adzuna/Jooble apply links through to their final destination in a logged-in browser, and full end-to-end rendering of every outbound board destination in a logged-in browser — LinkedIn, Naukri, Indeed, foundit, and Google Jobs block headless Chrome/curl, so their URL formats were verified by research and HTTP checks, while Unstop and Internshala loaded with the search term pre-filled during URL verification. The screenshot fixtures live in the gitignored `.qa/` folder; README screenshots live in `docs/screenshots/`.

## Original project structure and updated test count

```
app.py                      Streamlit entry point, session state, page wiring
jobfit/
  models.py                 Job, MatchResult, RankedJob, Snapshot dataclasses
  text.py                   HTML stripping, mojibake repair, truncation
  skills.py                 86-skill taxonomy and alias extraction
  matcher.py                Fit score, ranking, explanation numbers
  filters.py                Search filters, location/experience/query matching
  config.py                 Optional .env loader, credential checks, secret redaction
  quota.py                  Local quota guard for keyed sources (.jobfit_usage.json ledger, env-configurable budgets)
  sources.py                39 source specs (37 keyless + 2 optional keyed), fetchers, parsers, deduplication
  storage.py                Snapshot load/save/validation
  service.py                Snapshot + live refresh orchestration, keyed-source statuses
  resume.py                 Resume text extraction and limits
  ui.py                     Pure UI orchestration: defaults, pagination, JD validation, board deep links
  components.py             Pure HTML builders for every card and panel
assets/style.css            Theme tokens, layout, and Streamlit overrides
.env.example                Template for the optional Adzuna/Jooble keys (copy to .env; .env is gitignored)
.streamlit/config.toml      Theme, upload cap, telemetry and email prompt off
scripts/refresh_snapshot.py Manual snapshot build (keyless sources only; the only caller of Remotive)
data/jobs_snapshot.json     Bundled snapshot (1,374 jobs, 31 Dec 2026; never contains keyed-source jobs)
tests/                      247 pytest tests
docs/screenshots/           README screenshots
RESUME_BULLETS.md           Resume bullet suggestions grounded in this project
```

## Troubleshooting

- **Streamlit asks for an email?** It should not — `server.showEmailPrompt = false` in `.streamlit/config.toml` disables Streamlit's own first-run prompt. Restart the process after changing the config. JobFit itself never asks for an email.
- **Port already in use:** `.venv/bin/streamlit run app.py --server.port 8533`.
- **Source panel says "0 live · 37 cached" at start:** expected — everything initially comes from the bundled snapshot, and the two optional sources show `Not configured` (or `Live only` once their keys are set). "Live" starts counting after **Find live jobs now**.
- **Live refresh takes ~10 seconds:** it is fetching 36–38 public APIs concurrently (the slower 10–20 s only when keyed sources are enabled); the current snapshot stays visible until the refresh finishes.
- **Sources show "Keys missing" / "Not configured":** add `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and/or `JOOBLE_API_KEY` to `.env` (copy `.env.example`) and reload the page — `.env` is re-read on each page load, so no restart is needed for `.env` edits. Then press **Find live jobs now**. Jooble keys are country-specific — request the key on `in.jooble.org`. If keys are present but role keywords are empty, the source shows `No keywords` / `Skipped` instead.
- **Keyed source shows "Local quota guard: … limit reached":** the local budget for that window is used up and JobFit blocked the request before sending it (Jooble 100/day; Adzuna 20/minute, 200/day, 900/week, 2,400/month by default). Wait for the reset stated in the message (Jooble resets at 00:00 UTC), or adjust `JOOBLE_DAILY_LIMIT` / `ADZUNA_*_LIMIT` in `.env` if your plan allows more. Delete `.jobfit_usage.json` only if you intentionally want to reset the local counters.
- **Keyed source shows "HTTP 401" or "HTTP 403":** the key is invalid or missing for that market — check the `.env` values and reload. **"HTTP 429":** the provider says your quota or rate limit is exhausted (Jooble: 100 requests/day, resets midnight UTC; Adzuna: rate limit) — maybe another app uses the same key. Each refresh uses at most 4 requests per keyed source; keyed requests are never retried automatically.
- **"No roles match these filters right now":** widen the experience band, clear the location or role keywords, or press **Reset filters**. The empty state lists the closest alternatives.
- **`ModuleNotFoundError`:** run the app with the virtualenv interpreter (`.venv/bin/streamlit run app.py`) after `.venv/bin/pip install -r requirements.txt`.

## Attribution and source terms

- Every listing belongs to its original source. JobFit names the source on each card and links **View & apply** to the original posting on the source site. JobFit is not affiliated with any job board or company.
- Greenhouse, Lever, and Ashby listings come from their public job-board APIs for individual companies.
- **SmartRecruiters** listings come from its public postings API (`api.smartrecruiters.com`), and **Workable** listings from the official `apply.workable.com/{token}/jobs.md` markdown feeds; each card links to the original posting/apply page.
- **Remotive:** at most ~4 requests/day; the app serves Remotive from the snapshot and never calls its API on refresh.
- **Adzuna India (optional, keyed):** listings come from the Adzuna India Search API (`api.adzuna.com/v1/api/jobs/in/search/1`) using your own free `app_id`/`app_key`; descriptions are short snippets. Per Adzuna's terms, every displayed Adzuna advert carries a linked **“Adzuna”** label at least 116×23 px pointing to <https://www.adzuna.in/>. Adzuna listings are fetched on demand only, are never stored in the snapshot, and are not derived statistics; full descriptions or commercial use need a licence from Adzuna.
- **Jooble India (optional, keyed):** listings come from the Jooble India REST API (`in.jooble.org/api/{key}`) using your own India-domain key from <https://in.jooble.org/api/about>. Free plan: 100 requests/day; JobFit sends at most 4 requests per refresh (one per role keyword), never retries keyed requests automatically (including HTTP 429), enforces the local quota guard before sending, and never stores Jooble jobs in the snapshot. Apply links open Jooble's listing page on `in.jooble.org` (the live API returns `/desc/...` URLs).
- **Jobicy:** application buttons link to the original Jobicy job URL; **Arbeitnow** is Germany-heavy and links back to the original Arbeitnow job page.
- No paid job API is used; Adzuna and Jooble are optional free-tier sources that stay off until you add your own keys.
- JobFit does not scrape LinkedIn, Naukri, Indeed, Internshala, Unstop, or any login-walled site. The "Search this role on other boards" links are plain outbound links opened in your browser; the server never requests those sites.

## Resume bullets

See [`RESUME_BULLETS.md`](RESUME_BULLETS.md) for ready-to-use resume bullets, short versions, and a list of claims to avoid.
