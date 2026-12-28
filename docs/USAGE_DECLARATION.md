# Usage declaration

OpenAI Codex and Devin assisted with code, synthetic examples, tests, evaluation and documentation. The [public brief](https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058) informed the design. No private organizer dataset or production endpoint contract was provided. Keep Git history for review; this declaration does not certify external originality or eligibility.

Python dependencies are listed in pyproject.toml and resolved in uv.lock. The runtime uses LangGraph for orchestration, Pydantic and JSON Schema for contracts, PyYAML for playbooks, NetworkX and SQLGlot for lineage, Drain3 for log mining, FastAPI and Jinja for the local interface, and HTTPX for Ollama requests. Pytest and Ruff support local verification. Docker Compose packages the demo.

## Model and measured usage

- Default: `qwen3:4b-instruct` via local Ollama; `qwen3:0.6b` was also used for development comparisons. See [role prompts and output constraints](../core/llm.py) and [configuration](../config.yaml). Defaults: prompt revision `v4`, seed `42`, temperature `0`, context `4096`. A generation seed is not a diagnosis.
- The [three engineering reviews](../eval/results/reviews) used the same Qwen digest as the historical shipment package below. All were isolated with zero cache hits. The separate proposal critic uses the same local model with a different prompt. No external inference or production access was used for these runs.

| Recorded review | Input tokens | Output tokens | Tool reads | Model replies |
| --- | ---: | ---: | ---: | ---: |
| [Harbor 27](../eval/results/reviews/harbor-27/report.json) | 8,424 | 130 | 6 | 5 |
| [Shipment delay](../eval/results/reviews/shipment-delay/report.json) | 4,287 | 132 | 7 | 5 |
| [SQLite inventory](../eval/results/reviews/inventory-03/report.json) | 3,589 | 136 | 6 | 5 |
| Total for these three runs | 16,300 | 398 | 19 | 15 |

### Totals for the original repository recordings

| Cohort | Input tokens | Output tokens | Tool reads | Model replies |
| --- | ---: | ---: | ---: | ---: |
| [25 isolated regression cases](../eval/results/isolated/report.md) | 84,690 | 2,572 | 165 | 123 |
| Three engineering reviews | 16,300 | 398 | 19 | 15 |
| **28 investigations** | **100,990** | **2,970** | **184** | **138** |

These 103,960 tokens are the sum of the recorded input and output counters. All 28 investigations used the same model digest, prompt revision and settings listed here, with zero cache hits. Each tool call is a read through the evidence gateway. Each reply is a saved model response, not a tool call. The totals exclude setup, preflight, development, historical runs and tests. They are not a project-wide billing estimate.

To audit a run, inspect `usage` in the package and `trace.steps` in the corresponding export. The [compact recordings](../eval/results/isolated/cases) store the package once under `trace.snapshot`. The [offline audit instructions](REPRODUCIBILITY.md#isolated-evaluation) require no model server.

The full submission archive also includes a separate local rerun of the same 25 inputs and a measured SQLite capture. They are **not** included in the original totals above. See `out/audit.json` for the rerun's model, digest, usage and per-case checks; see `out/live-inventory/package.json` for the measured run's usage. These are repeated evaluations, not additional independent benchmark examples. [Review instructions](../SUBMISSION.md).

### Historical example
- The [saved shipment package](../eval/results/demo/shipment-delay/package.json) records digest `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`, 3,461 input and 94 output tokens, 20 read calls and no cache hits. Its [combined export](../eval/results/demo/shipment-delay/report.json) includes five recorded replies. These are per-investigation counters, not totals for development, setup, preflight or all model processes.
- For any new run inspect `package.usage` in the export, including model digest, token counts, tool calls, duration, cache hits and inference status. Historical evaluation runs with cache hits reused recorded replies. Use `--isolated` for fresh evaluation.

## Inputs and services

Sample alerts, test credentials and labels are synthetic. The 25 [regression cases](../eval/blind_notes.md) were originally written with separate AI assistance, not by a human teammate. The team has since used these cases and Harbor 27 in development. None is an unseen benchmark. The landing page replay is illustrative, not a model run.

Default inference uses Ollama on the local host. Package installation and initial model download need network access. The optional [GCP CLI](LIVE_INPUTS.md) uses ADC and Google Cloud Logging. It is not triggered by a browser upload. Organizer tool responses are read from a local export directory. Do not put private data in sample bundles. Restrict access to reports and traces; masking can miss sensitive material. See [third-party credits](ATTRIBUTION.md).

### Optional integrations and separate compatibility checks

The [connection guide](CONNECTIONS.md) lists opt-in hosted model endpoints, telemetry, read-only APIs and human notification services. None contributed to the 28 recorded investigations. After those recordings, a local shipment run through Ollama's OpenAI-compatible API and another through LangChain's Ollama backend each reported 4,287 input and 132 output tokens. These development checks used the installed `qwen3:4b-instruct` model, not hosted providers. They are not additional benchmark cases.

When using a non-native transport, declare the selected `usage.model`, `model_version`, service, deployment and region as applicable. `usage.digest` then identifies configuration, not weights. `usage.seed` is the configured seed; `usage.options.seed_sent` indicates whether the adapter sent it. The local context guard is not a server attestation. Record each run's token and tool counters separately. Source-profile HTTP requests are not separate gateway calls. Review provider retention and pricing before sending evidence. Model credentials are not part of the report.
