# Release candidate · 1 January 2027

The project root contains app.py. Extract this ZIP, then copy the contents into a review branch. Include .streamlit, .github, .dockerignore, .env.example and .gitignore. GitHub Desktop or Git preserves hidden paths more reliably than a drag-and-drop upload. No account, credentials or model files are required for the basic app.

## Fast start

Use Python 3.12. On Windows use the Python executable inside .venv/Scripts after creating the virtual environment.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest
python -m streamlit run app.py
```

Classic remains the default. In Evidence v2, clear the role keywords to browse the whole selected region. Open Refine evidence search and choose an early-career signal. Entry titles without an explicit minimum are separated from listings that say zero or one year. Confirm the wording on the source page. A blank result can reflect a real shortage of suitable vacancies.

The 39 original sources are unchanged. Seven additional boards load only on request. Captured responses from those boards yielded 192 India or worldwide rows before cross-board deduplication, including six possible entry rows. These figures include nontechnical roles. They are not a promise of live availability. See evaluation/results/boards.json. Extra rows are not redistributed in the bundled snapshot.

## Optional CPU transformer

The tested path uses quantized MiniLM from [sentence-transformers/all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2). Use Python 3.12 on x86-64 with AVX2. This separate opt-in installation downloads a tokenizer and approximately 22 MB of weights once and verifies the tested file digests. The application performs inference locally. Neither the model nor its weights are bundled.

```bash
python -m pip install -r requirements-onnx.txt
python -m scripts.setup_minilm
export JOBFIT_MODEL_DIR="$PWD/.models/minilm"
python -m pytest tests/test_release.py
python -m evaluation.evaluate --hybrid
python -m streamlit run app.py
```

In PowerShell use `$env:JOBFIT_MODEL_DIR = "$PWD/.models/minilm"`. Choose Local transformer in Refine evidence search. Begin with a small filtered pool. Inference is CPU-only and reruns can be slow. The resume is truncated at 256 tokens, while descriptions use overlapping chunks. Scores are averaged with existing signals. The older SentenceTransformer directory option is still supported but was not exercised. Offline LSA needs no additional installation.

## Evaluation

Run `python -m evaluation.field_check` to reproduce the additional retrieval diagnostic on the shipped snapshot. It samples up to 15 non-overlapping examples from each of five job-title families using seed 42. It ranks descriptions without supplying their titles to the scorer. A positive is a matching title family, which is only a proxy. Descriptions can repeat titles. The five hand-written probes retrieved 21 same-family postings among 25 top-five slots on a pool of 62. This is not a human assessment of job fit. See evaluation/results/field.json.

In the 48-judgement synthetic benchmark the transformer alone achieved NDCG@10 of 0.9365. Evidence with and without the transformer each reached 0.9882. Keep the lighter path unless a larger independent evaluation demonstrates a gain. See evaluation/results/transformer.json and evaluation/README.md for the blinded grading procedure.

## Release gates

Check all three Actions jobs after pushing the branch. The offline job runs the test matrix. The container job builds and starts the app with an offline AppTest and an HTTP health check. The embeddings job needs network access to fetch the pinned model. If the model provider changes the files, the installer stops. Review the changes before updating any digests.

Independent candidate relevance labels, a larger usable fresher pool, hosted CI, Docker runtime verification and real application outcome validation remain open. No 9/10 claim is supported by these checks alone.

## Local verification record

* Clean archive extraction on Python 3.12.16 with the quantized MiniLM backend enabled yielded 247 passed and 91% jobfit statement coverage.
* Python 3.10.22 without a model yielded 246 passed, one optional inference test skipped and 90% jobfit statement coverage.
* Ruff lint and formatting checks passed on the workflow targets. Chromium rendered Evidence v2 at widths 390, 768, 1366 and 1920 with no document-width overflow. This is a viewport smoke test, not a full accessibility review.
* These local checks exclude GitHub-hosted execution, Docker and authenticated live provider calls. No credentials are included.
