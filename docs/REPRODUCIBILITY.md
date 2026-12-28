# Reproducing a result

The reference setup uses Python 3.11 and the dependency versions in uv.lock. Docker builds with uv 0.7.18 and a Python 3.11 slim base. The base image tag may move. From the LOCUS directory run the following.

```sh
uv sync --locked --extra gcp
uv run ruff check
uv run --locked --extra gcp pytest -q
uv run python -m core.cli validate-playbooks
uv run python -m core.cli selftest
```

The tests include real Ollama investigations. Start Ollama and install the configured model first. Use a clean environment without cloud overrides for this suite. `selftest` calls the selected provider. To exercise the optional dependency set, use `uv run --locked --all-extras python -m pytest -q`. See [connections](CONNECTIONS.md) for separate adapter checks. The optional mutation benchmark `uv run python -m eval.scorecard` writes results; run it in a separate working copy if preserving existing scorecards.

## Isolated evaluation

To check the published artifacts **without Ollama**, run:

```sh
uv run --locked python -m eval.grade_reports eval/results/isolated/cases
uv run --locked python -m eval.grade_reports eval/results/isolated/cases --json
```

Each compact recording includes a `trace` (with its full `snapshot`), recorded `responses` and `approval` sheet. The grader verifies the package and response digests, plan review, references and original isolation markers before scoring. It recomputes the approval view independently. No label file is loaded by the investigation graph. Checksums establish internal consistency, not source authenticity or production efficacy.

For the [25-case regression](../eval/results/isolated/report.md), use a previously unused output directory. Unset `LOCUS_RESPONSE_CACHE` and `LOCUS_CACHE_ONLY`; the CLI rejects active caches rather than silently reusing model responses.

```sh
uv run --locked python -m core.cli run-all --isolated --dir eval/blind --out out/regression-01
uv run --locked python -m eval.grade_reports out/regression-01
uv run --locked python -m eval.grade_reports out/regression-01 --json
```

The JSON mode returns the same audit as the Markdown report. A `null` check has no reference label and is excluded from the denominator. Save a full-run Markdown report beside the incident folders for relative links to resolve. The [submission guide](../SUBMISSION.md) distinguishes compact recordings from fresh reports.

The first command runs the incidents, not the grader. The second validates matching package, trace, responses, isolation, pending review and saved export before comparing against the [separate labels](../eval/blind_truth.json). Do not run it on genuinely unseen incidents: they require independently assigned labels. For one new case, use `run --isolated --incident <path> --out <fresh-folder>`. Record the model digest and any unresolved checks, including disagreements with independent reviewers.

For a stronger test, have a teammate supply an incident from a different workload, with a verified outcome kept outside LOCUS. Preserve negative controls: remove the decisive observation, change identifiers consistently, add an unrelated deployment and move a suspected cause after the failure. A correct response can be to withhold the diagnosis. Never recalculate the reference outcome from the agent's answer.

Docker uses UID 10001. On Linux with an existing user-owned output directory, create a local compose.override.yaml containing `services: {agent: {user: "1000:1000"}}` with your non-root UID and GID substituted. Ensure that user has write access to out/. The root filesystem, incidents and playbooks remain read-only. The Windows Docker Desktop bind mount was exercised with the default UID.

## Saved results

Start Ollama and pull the configured qwen3:4b-instruct model before the suite. Temperature is zero, seed 42, prompt version v4. The trace records cumulative tokens reported by Ollama. Run python -m tools.probe_incident_inputs for the 14 live intake scenarios.

Fresh investigations can differ in retrieval timestamps, wall time and available memory. To recover exactly the reviewed package, run `uv run python -m core.cli replay --trace out/shipment-delay/trace.json`. This is snapshot replay. It checks the package digest, citations and schema, then regenerates the report from the saved data. It does not rerun the model or query current inputs. A digest detects accidental changes, not deliberate replacement of a trace by someone who can write the directory. Keep traces private and use trusted files.

## Evaluation method

The fuzzer creates eleven labeled cases with seed 27, including one injection and one thin-evidence case. The mutation pass uses seed 42 to rename nodes, change error prose, vary log ordering, pad noise and inject unrelated changes. Each original and its mutation run three times with Ollama in temporary directories. The test ground truth stays outside the input. See eval/results for the row-level CSV, SVG and Markdown.

Class accuracy measures structured signal matching. The root score checks the expected component, class, leading change hypothesis and changed field, or a correct low-confidence abstention. Grounding checks are mechanical. The suite intentionally uses structured symptoms aligned with the playbook vocabulary and mostly change-driven failures. It does not estimate performance on arbitrary vendor logs, unseen causes, remote LLMs or real incidents. The calibration chart compares confidence against successful attribution with sparse cases marked unattributed. Variance is the population variance of three trial means.

To refresh exported schemas after model edits run `uv run python -m core.cli export-schemas`. Never edit the generated JSON by hand.

## Incident kit

The historical 174/180 result counts inputs meeting all applicable automated checks in a development review. All 180 produced reports, six missed at least one check and three additional invalid uploads were rejected. That review combined multiple runs with 866 cache hits. It is not a fresh-inference score, an accuracy estimate or the 25-case evaluation above. The generated kit and local run folders are not distributed with the source.

Start the configured local Ollama model. From the repository root, run the first command only if the kit does not exist. The generator refuses to overwrite it.

```sh
uv run python -m eval.incident_kit
uv run python -m eval.run_kit LOCUS-Test-Kit/Evaluation/Run --cache LOCUS-Test-Kit/Evaluation/Replies
uv run python -m eval.review_kit LOCUS-Test-Kit/Evaluation/Run --out LOCUS-Test-Kit/Evaluation
```

Each ZIP goes through the web intake parser, temporary staging, and the production graph. The runner does not exercise HTTP streaming or click review buttons. It isolates incident memory, records exceptions, checks saved artifacts for the kit's privacy markers and leaves decisions pending. Reports live under `Run/case-NNN/case-NNN/`. Never upload the kit root, review files, cache or outputs.

- Append `--cases 7 19 105` to the runner to select incident numbers. The three invalid uploads are always checked.
- Existing `result.json` files, including failures, are skipped on resume. After a code change, use a new destination. The scorer accepts multiple run directories; later results supersede earlier results case by case.
- A new empty cache is required to measure fresh inference. Matching prompt, model digest and options can reuse recorded responses. Cache hits and elapsed seconds are in `results.csv`. Large runs require extra memory and disk space.
- Open `REVIEW.md` for links to the generated HTML reports. The scorer reads the separate answer key only after investigation. It checks declared labels, selected scenario invariants and package validation, not full semantic accuracy. The regression subset additionally uses the original grader's cause terms and full-set recall checks. Expected dependency edges are not necessarily proven causal edges.

The fixtures are synthetic and were used during development. Do not report them as a held-out benchmark. Unresolved findings can be correct for sparse or conflicting input. A pass on the privacy markers is not an exhaustive privacy audit.
