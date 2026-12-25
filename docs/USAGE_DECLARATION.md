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

The [regression scorecard](../eval/results/isolated/report.md) reports a separate cohort. Counts are the recorded inference and tool counters, not all development, preflight or test calls.

### Historical example
- The [saved shipment package](../eval/results/demo/shipment-delay/package.json) records digest `0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0`, 3,461 input and 94 output tokens, 20 read calls and no cache hits. Its [combined export](../eval/results/demo/shipment-delay/report.json) includes five recorded replies. These are per-investigation counters, not totals for development, setup, preflight or all model processes.
- For any new run inspect `package.usage` in the export, including model digest, token counts, tool calls, duration, cache hits and inference status. Historical evaluation runs with cache hits reused recorded replies. Use `--isolated` for fresh evaluation.

## Inputs and services

Sample alerts, test credentials and labels are synthetic. The 25 [regression cases](../eval/blind_notes.md) were originally written with separate AI assistance, not by a human teammate. The team has since used these cases and Harbor 27 in development. None is an unseen benchmark. The landing page replay is illustrative, not a model run.

Default inference uses Ollama on the local host. Package installation and initial model download need network access. The optional [GCP CLI](LIVE_INPUTS.md) uses ADC and Google Cloud Logging. It is not triggered by a browser upload. Organizer tool responses are read from a local export directory. Do not put private data in sample bundles. Restrict access to reports and traces; masking can miss sensitive material. See [third-party credits](ATTRIBUTION.md).
