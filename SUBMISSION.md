# LOCUS | Level 1 and Level 2 review

LOCUS investigates an abnormal signal and recommends what an engineer should do next. It has **no remediation executor**. The reviewer can approve, reject or request more evidence. Even approval records a decision only.

**[Presentation](presentation/LOCUS.pdf) · [Design](docs/LOCUS-Design.pdf) · [Live demo](docs/LIVE_DEMO.md) · [AI use and dependencies](docs/USAGE_DECLARATION.md)**

## Review without a running model

In the full submission ZIP, extract the entire project first. Open `out/index.html` for the fresh reports, `out/audit.json` for machine-readable results and `out/report.md` for the scorecard. The archive contains only selected evaluation outputs, not the operator's report history. The source repository intentionally ignores `out/`; its [compact recordings](eval/results/isolated/cases) are an earlier, separately recorded run of the same cases.

| Requirement | What to inspect |
| --- | --- |
| Level 1: observe and detect | Compare [shipment inputs](incidents/shipment-delay) with `package.detection` in the [report](eval/results/reviews/shipment-delay/report.json). A stale dashboard does not establish a physical shipment delay. |
| Investigate and diagnose | Follow `trace.steps` to `package.evidence`, `investigation`, `root_cause` and `summary.confidence`. Support measures evidence strength, not probability. Examine `missing_evidence` when a cause is withheld. |
| Level 2: recommend and assess | Open the [approval sheet](eval/results/reviews/shipment-delay/approval.pdf) or [JSON](eval/results/reviews/shipment-delay/approval.json). Compare before/after, target, impact, risks, validation and rollback. A monitoring or evidence request is not a proposed change. |
| Human decision | Inspect `status`, `readiness`, `decision`, `applied` and `validation_status`. Review is pending; no recovery test or change has run. [Decision handling](ui/app.py) records a separate, revision-bound decision. |

## Nine families

These are known synthetic regression inputs, not nine production deployments. Each example links to the input and a compact recording containing `trace.snapshot`, `responses` and `approval`. The [complete scorecard](eval/results/isolated/report.md) includes all 25 cases, including misses and expected abstentions.

| Family | Input | Recording |
| --- | --- | --- |
| Data pipeline | [dock-47](eval/blind/dock-47) | [Trace and approval](eval/results/isolated/cases/dock-47.json) |
| Schema or contract | [canal-3](eval/blind/canal-3) | [Trace and approval](eval/results/isolated/cases/canal-3.json) |
| SQL or transformation | [azur-6](eval/blind/azur-6) | [Trace and approval](eval/results/isolated/cases/azur-6.json) |
| GCP service | [dune-408](eval/blind/dune-408) | [Trace and approval](eval/results/isolated/cases/dune-408.json) |
| Access or connectivity | [amber-209](eval/blind/amber-209) | [Trace and approval](eval/results/isolated/cases/amber-209.json) |
| Infrastructure or configuration | [cairn-77](eval/blind/cairn-77) | [Trace and approval](eval/results/isolated/cases/cairn-77.json) |
| API or dependency | [cove-79](eval/blind/cove-79) | [Trace and approval](eval/results/isolated/cases/cove-79.json) |
| Source data quality | [briar-15](eval/blind/briar-15) | [Trace and approval](eval/results/isolated/cases/briar-15.json) |
| Framework or application | [cork-82](eval/blind/cork-82) | [Trace and approval](eval/results/isolated/cases/cork-82.json) |

## Recompute the checks

Use Python 3.11 and [uv](https://docs.astral.sh/uv/) at the project root. First installation needs the locked dependencies. Neither command runs inference. Use the first for a source checkout and the second for the extracted full archive.

```sh
uv run --locked python -m eval.grade_reports eval/results/isolated/cases --json
uv run --locked python -m eval.grade_reports out --json
```

The [grader](eval/grade_reports.py) checks the labeled cases only, including digests, citations, completed inference, isolation and the approval boundary. `true` means matched, `false` means missed and `null` means not applicable. Cause matching uses reference terms, not semantic equivalence. A successful command means the audit ran, not that every prediction matched. Paths in `cases[].report` are relative to the audited directory. Remove `--json` for Markdown.

## Run an unseen incident

Start Ollama with `qwen3:4b-instruct` installed. Use a fresh output location and replace `path/to/incident` with an authorized [evidence bundle](docs/BUNDLE.md). Do not put labels, diagnoses or previous reports in the input.

```sh
uv run --locked python -m core.cli selftest
uv run --locked python -m core.cli run --isolated --incident path/to/incident --out out/new-review
```

Open the generated `report.html` and `approval.html`. To demonstrate human review interactively, start `uv run --locked python -m core.cli serve` and upload a fresh case at [the local desk](http://127.0.0.1:8080). Keep the archived cohort pending so it remains auditable. The desk needs no cloud account or Slack credentials. The optional demo Slack profile only notifies.

For a measured case, follow the [SQLite capture and independent verification](docs/LIVE_DEMO.md). It checks this project's dependency inventory, not FedEx data. The archive includes `eval/live-inventory/` and `out/live-inventory/` separately from the 25 synthetic cases. Verify the captured inputs with `uv run --locked python -m tools.live_workload --verify eval/live-inventory`.
