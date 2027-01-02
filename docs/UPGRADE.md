# Install and try the upgrade

Extract the archive into an empty directory. The project root contains app.py. Use Python 3.12 for the tested setup.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest
python -m streamlit run app.py
```

On Windows PowerShell use `.\.venv\Scripts\Activate.ps1` in place of the source command. For just the app use requirements.txt. The first installation needs the Python packages. The bundled jobs and both base scoring paths run offline after installation.

## GitHub

Use a new branch based on the original project. Compare later upstream edits before overwriting files. Copy the extracted **contents** to the repository root, including hidden .github, .streamlit, .gitignore, .dockerignore and .env.example. Keep any local .env private. Avoid nesting another project directory inside the repo. Inspect your changes, run tests and open a pull request. The ZIP contains no Git history. If GitHub's browser uploader skips dotfiles or rejects a workflow, use GitHub Desktop or Git locally. Keep the original branch until you verify the change.

## One-minute demonstration

1. Start in Classic and browse the snapshot. Switch to Evidence v2.
2. In the sidebar paste the following fictional resume, then choose Use pasted text.

```text
Projects
Built a Python and SQL reporting service with Docker.
Experience
Jan 2025 - Dec 2025 Backend intern building FastAPI services.
```

3. Review profile and correct the years if appropriate. Search India with the keywords blank and experience set to All. Filter for known gaps or uncertain regions as needed.
4. Open Match JD. Try “Required: Python or Java and SQL. Preferred: Docker. Minimum 2 years of experience.” Verify the difference between skill coverage and years.
5. Compare two roles, save one, edit its status in Saved jobs and export. Restore the JSON in a fresh session. Notes and original links are included, so keep exports private. Feedback is separate and uses opaque job identifiers.
6. In Refine evidence search try Offline LSA. Check the explanation. Optional extra boards use their own button and last only for the session.

## Architecture and engineering choices

```mermaid
flowchart TD
    A[Public boards] --> B[Source adapters]
    B --> C[Deduplicate and filter]
    D[Bundled snapshot] --> C
    C --> E[Public job features]
    F[Resume] --> G[Session profile]
    G --> H[Evidence v2]
    E --> H
    I[Optional semantic signal] --> H
    H --> J[Compare and save]
    C --> K[Classic]
    F --> K
```

Classic retains its original TF-IDF calculation. Its wording signal reaches full strength at a raw cosine of 1/12. At that point the thin-evidence adjustment vanishes. The fitted vocabulary can vary with the search pool. Classic is retained as a baseline.

Evidence v2 computes cosine on log-scaled term counts using only the pair. It uses the title and description, excluding tags. Paste the identical title and description to reproduce the score. Missing signals are omitted. Weights are 35 for required groups, 15 preferred, 10 mentioned, 20 minimum years, 10 skill mentions in project/work/research sections, 15 vocabulary and optionally 15 semantic similarity. Divide by the sum of included weights. These are engineering choices pending validation. Manual skills change coverage, while the original resume still drives vocabulary and semantic features. Year-only ranges count inclusive calendar months. Overlapping months count once.

The confidence label counts distinct detected skill groups. Zero suppresses the numerical score. One or two gives Limited. Six or more with required skills gives High. Other cases give Moderate. A high label indicates more evidence and does not establish proficiency. Ranking checks region restrictions, minimum experience conflicts, insufficient evidence, required gaps and limited evidence before numerical score and freshness. Age uses the published date when available. A cached listing can close at any time.

The public feature index is optional. Run `python -m scripts.audit_snapshot --build` after changing the bundled snapshot. Bump feature_key's version for rule or taxonomy changes. Missing features are computed on demand. Restart the process after changing the snapshot or models. No shared cache holds a fitted resume. The tracker uses session state and deliberate JSON export instead of a shared user database.

Offline LSA fits 64 latent dimensions on the shipped public corpus when selected. For the tested ONNX route see [Release](RELEASE.md). The alternative SentenceTransformer route needs requirements-ml.txt and JOBFIT_MODEL_DIR pointing to a previously downloaded compatible SentenceTransformer directory, such as all-MiniLM-L6-v2. The code requests local files only. It takes the maximum similarity over overlapping job chunks. Long resumes can be truncated by the model. The app falls back to base scoring if the model fails. Optional embeddings are recomputed on reruns and may be slow.

## Container

```bash
docker build -t jobfit .
docker run --rm -p 127.0.0.1:8501:8501 jobfit
```

The recipe excludes secrets and optional models. A remote deployment sends uploaded content to the hosting server. The local privacy description applies only when running locally.

## Interview discussion

* Why keep Classic? It reproduces existing decisions and enables an ablation baseline.
* Why use a pair-local vocabulary score? A change in unrelated jobs cannot alter the same text pair. Rare terms lose corpus-specific weighting.
* Why can a lower score rank higher? Explicit conflicts and missing requirements take precedence.
* Why separate ranking evaluation from unit tests? Unit tests verify calculations. Independent judgements are needed to measure relevance.
* What is the next experiment? Freeze candidate and job splits, collect blind grades, compare eligibility mistakes and NDCG, then calibrate only on a separate development set.
