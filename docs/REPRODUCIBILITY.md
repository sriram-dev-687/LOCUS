# Reproducing a result

The reference setup uses Python 3.11 and the dependency versions in uv.lock. Docker builds with uv 0.7.18 and a Python 3.11 slim base. The base image tag may move. From the LOCUS directory run the following.

```sh
uv sync --locked
uv run ruff check
uv run pytest -q
uv run python -m core.cli validate-playbooks
uv run python -m core.cli selftest
uv run python -m eval.scorecard
```

Docker uses UID 10001. On Linux with an existing user-owned output directory, create a local compose.override.yaml containing `services: {agent: {user: "1000:1000"}}` with your non-root UID and GID substituted. Ensure that user has write access to out/. The root filesystem, incidents and playbooks remain read-only. The Windows Docker Desktop bind mount was exercised with the default UID.

## Saved results

Select mock mode explicitly when your environment already contains LLM_API_KEY. On PowerShell set `$env:LLM_PROVIDER = "mock"`. The default seed is 42, temperature zero and prompt version v1. Versioned role instructions are in core/llm.py. The trace records ordered reads, evidence IDs, mined templates, paired fields, selected playbook version, hypothesis transitions, retries, model roles, token counts and elapsed seconds. Mock tokens approximate whitespace-separated input and output units.

Fresh investigations can differ in retrieval timestamps, wall time and available memory. To recover exactly the reviewed package, run `uv run python -m core.cli replay --trace out/shipment-delay/trace.json`. This is snapshot replay. It checks the package digest, citations and schema, then regenerates the report from the saved data. It does not rerun the model or query current inputs. A digest detects accidental changes, not deliberate replacement of a trace by someone who can write the directory. Keep traces private and use trusted files.

## Evaluation method

The fuzzer creates eleven labeled cases with seed 27, including one injection and one thin-evidence case. The mutation pass uses seed 42 to rename nodes, change error prose, vary log ordering, pad noise and inject unrelated changes. Each original and its mutation run three times with the offline provider in temporary directories. The test ground truth stays outside the input. See eval/results for the row-level CSV, SVG and Markdown.

Class accuracy measures structured signal matching. The root score checks the expected component, class, leading change hypothesis and changed field, or a correct low-confidence abstention. Grounding checks are mechanical. The suite intentionally uses structured symptoms aligned with the playbook vocabulary and mostly change-driven failures. It does not estimate performance on arbitrary vendor logs, unseen causes, remote LLMs or real incidents. The calibration chart compares confidence against successful attribution with sparse cases marked unattributed. Variance is the population variance of three trial means.

To refresh exported schemas after model edits run `uv run python -m core.cli export-schemas`. Never edit the generated JSON by hand.

