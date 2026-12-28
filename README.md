<p align="center">
  <img src="docs/assets/locus-dark.png" width="100%" alt="LOCUS investigates. You decide. Read-only incident intelligence with cited evidence and human review.">
</p>

<p align="center">
  <a href="SUBMISSION.md">Level 1 &amp; 2 review guide</a> &nbsp; / &nbsp;
  <a href="#run-locus">Run locally</a> &nbsp; / &nbsp;
  <a href="docs/CONNECTIONS.md">Connections</a> &nbsp; / &nbsp;
  <a href="#inspect-the-evidence">Inspect the evidence</a> &nbsp; / &nbsp;
  <a href="#evaluate-a-new-incident">Evaluate a new incident</a> &nbsp; / &nbsp;
  <a href="presentation/LOCUS.pdf">Presentation</a> &nbsp; / &nbsp;
  <a href="docs/LOCUS-Design.pdf">Design PDF</a> &nbsp; / &nbsp;
  <a href="docs/USAGE_DECLARATION.md">Usage declaration</a>
</p>

# The job succeeded. Two records never arrived.

Nine arrivals were in the source manifest. Seven reached dispatch. The sync job reported **success**, and a recent configuration change looked suspicious. Should the engineer roll it back?

**LOCUS found the gap between two page requests.** The first ended at ID `604`. The second asked for arrivals *later than* `08:00:12`, skipping `605` and `606` in the same second. The configuration change? It changed the print orientation of the dispatch sheet.

LOCUS is a read-only incident investigator for data platforms. Give it a symptom and access to evidence. It traces dependencies, tests competing explanations and prepares a proposal for an engineer. If it cannot establish a cause, the report says **Cause unresolved** and lists the missing checks.

**[Open the approval PDF](eval/results/reviews/harbor-27/approval.pdf) · [Inspect the seven inputs](incidents/harbor-27) · [Trace the diagnosis](eval/results/reviews/harbor-27/report.json) · [Reproduce the live demo](docs/LIVE_DEMO.md)**

Harbor 27 is a controlled example used during development, not a hidden benchmark. The answer and recorded output are not in the input folder.

## What would you approve?

**Don't roll back the print setting.** Review a reader change instead. The time-only cursor reproduces all recorded pages; advancing by time **and** ID over the frozen manifest reaches all nine distinct IDs in three pages. This is an in-memory calculation, not a production query or a successful recovery.

| Engineering decision | Evidence and conditions |
| --- | --- |
| Impact | 7/9 arrivals committed. Validation failed and publication was blocked. Customer count and revenue loss are unknown. |
| Risk | Replaying from the previous timestamp inclusively could duplicate already committed arrivals. |
| Validation | In isolation, resume after `604` at the boundary. Require `605` next, all nine IDs exactly once, and no extra writes on a second pass. |
| Rollback | Preserve the output, reader revision and matching checkpoint. If validation fails, stop the trial, restore the pair and isolate the new output. |
| Decision | **Conditional proposal, never applied.** Approval records the engineer's decision. There is no executor. |

### Inspect three complete investigations

| Input | Engineering question | Approval | Evidence, trace and replies |
| --- | --- | --- | --- |
| [Harbor 27](incidents/harbor-27) · synthetic | Where did two records disappear? | [PDF](eval/results/reviews/harbor-27/approval.pdf) / [JSON](eval/results/reviews/harbor-27/approval.json) | [Combined export](eval/results/reviews/harbor-27/report.json) |
| [Shipment delay](incidents/shipment-delay) · synthetic | Can the old reader accept the new field type? | [PDF](eval/results/reviews/shipment-delay/approval.pdf) / [JSON](eval/results/reviews/shipment-delay/approval.json) | [Combined export](eval/results/reviews/shipment-delay/report.json) |
| [Local SQLite workload](tools/LIVE_WORKLOAD.md) · measured | Why was one storage estimate incomplete even though later jobs succeeded? | [PDF](eval/results/reviews/inventory-03/approval.pdf) / [JSON](eval/results/reviews/inventory-03/approval.json) | [Combined export](eval/results/reviews/inventory-03/report.json) |

Each example directory has a self-contained `report.html` for local inspection. All three used live local inference without history, organization-specific policy or cached replies. The SQLite input exposed a correlation bug during development; the corrected run is a reproducible regression, **not** a held-out result.

## Run LOCUS

Install [uv](https://docs.astral.sh/uv/), Python 3.11 and [Ollama](https://ollama.com/). Start Ollama and download the model once with `ollama pull qwen3:4b-instruct`. From the repository root, one command installs the locked environment and starts the desk:

```sh
uv run --locked python -m core.cli serve
```

Open **[127.0.0.1:8080](http://127.0.0.1:8080)**. Select **New investigation → Existing → harbor-27 → Investigate**. To demonstrate an upload instead, select the seven-file folder or ZIP its contents and choose **Upload**. Do not include reports or reviewer notes. **Watch replay** is a guided example, not a live investigation.

No model available? Open the saved [engineer report](eval/results/reviews/shipment-delay/report.html) locally or read its [JSON export](eval/results/reviews/shipment-delay/report.json) on GitHub. A missing model is reported as unavailable, never replaced by a canned diagnosis.

**Container alternative:** `docker compose up --build` uses a host Ollama service reachable from Docker. The container runs as a non-root user with a read-only filesystem, read-only incident and playbook mounts, and writable output storage. See [setup and reproduction](docs/REPRODUCIBILITY.md) for permissions.

## Optional connections

**Keep Ollama for the default setup.** To change the model, choose `LLM_PROVIDER` and `LLM_MODEL` in the process environment. For a private `.env`, use `uv run --locked --env-file .env python -m core.cli serve`. No automatic provider fallback. A remote model receives masked evidence; use only approved deployments.

| Need | Connection |
| --- | --- |
| Model inference | [Provider settings](docs/CONNECTIONS.md#choose-one-model): native Ollama, OpenAI-compatible endpoints, OpenAI, Azure, Groq, OpenRouter, Gemini, Vertex AI, Bedrock or LangChain |
| Evidence from a live system | [Read profiles](docs/CONNECTIONS.md#read-live-systems): Airflow, BigQuery metadata, GitHub, GitLab, Prometheus, Grafana, Kubernetes and Marquez. Cloud Logging retains its own CLI. |
| Alerts and agent tools | [Separate authenticated listeners](docs/CONNECTIONS.md#agent-and-event-listeners): HTTP/SSE MCP and bounded JSON/NDJSON telemetry, including OTLP logs, Alertmanager and Pub/Sub |
| Human review | [Automatic Slack notices](docs/SLACK_DEMO.md) with no links or buttons; separate [interactive Slack, Teams and read-only A2A options](docs/CONNECTIONS.md#human-decisions-and-handoff) |

Validate the [example profiles](connections.example.yaml) without contacting a service:

```sh
uv run --locked python -m core.cli check-connections connections.example.yaml
```

Use only the entries you need, with your own resource IDs, read-only permissions and endpoints. Follow the [connection guide](docs/CONNECTIONS.md) before enabling transfers. Local protocol checks are not certification of cloud access or compatibility with every server.

## Inspect the evidence

In Harbor's **Evidence** section, enter `08:00:12` in **Filter by name, ID or file**. Compare the three matching records. Clear the filter to check the write totals.

| Question | Evidence to open | What it rules in or out |
| --- | --- | --- |
| Did the source have the missing records? | [Manifest](incidents/harbor-27/logs/manifest.jsonl) | `604`, `605` and `606` share a timestamp. All nine existed. |
| Where did the gap appear? | [Reader requests](incidents/harbor-27/logs/reader.jsonl) | Page one ends at `604`; page two starts at `607`. The strict time comparison skips the tie. |
| Did a later filter drop them? | [Reader totals](incidents/harbor-27/logs/reader.jsonl) and [destination IDs](incidents/harbor-27/logs/reconcile.jsonl) | Seven received, zero discarded, seven committed. The records were absent before writing. |
| What was affected? | [Run history](incidents/harbor-27/run_history.json) | Validation failed and publication was blocked. Dashboard field impact is unknown. |

**Proposed, not applied:** resume with the ordered pair `(arrival_time, arrival_id)`. After human review, replay the affected snapshot without duplicating records and verify that every source ID appears exactly once. The report's **84%** is a rule-based evidence score, not a probability of correctness.

## What the agent does

```mermaid
flowchart LR
  A[Observe and detect] --> B[Investigate]
  B --> C[Diagnose]
  C -->|Missing evidence and budget left| B
  C -->|Supported or unresolved| D[Recommend]
  D --> E[Package]
  E --> H[Human review]
```

| Stage | Decision | Implementation |
| --- | --- | --- |
| Observe | Is this a failure, a recovery, a false alarm or an unsupported signal? Separate unrelated events and look upstream. | [Discovery](connectors/discovery.py), [correlation](core/correlate.py) |
| Investigate | What would be true if each explanation were correct? Compare runs, schema, logs, metrics, deployments and dependency edges. | [Hypotheses](core/hypotheses.py), [predicates](core/predicates.py) |
| Diagnose | Does the evidence explain the mechanism, or only locate a symptom? Check rival explanations, timestamps, exact quotes and record hashes. | [Reconciliation](core/reconciliation.py), [causal paths](core/reasoning.py), [verifier](core/verifier.py) |
| Recommend | Check the proposed target against structured records. A separate constrained model pass can reject the plan. A digest binds an accepted review to the exact proposed change, safeguards and recovery steps. | [Recovery plans](core/recovery.py), [approval checks](core/approval.py) |
| Package | Can another person review the evidence, reproduce the report and make an independent decision? | [Workflow](core/graph.py), [export](core/export.py), [review](ui/app.py) |

The local model chooses among constrained options. Python checks predictions against retrieved records; the model cannot call arbitrary tools. A dependency edge is not automatically a cause. A separate critic pass uses the **same model**, not a second independent model. A rejected explanation cannot earn confidence just by accumulating citations.

## Nine failure families

The [IITM FedEx SMART Center brief](https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058) names nine families and permits unfamiliar failures. These are investigation paths, not nine claims of universal accuracy.

| Family | Evidence question | Playbook |
| --- | --- | --- |
| Data pipeline | Was a schedule missed, or did an upstream task fail first? | [Pipeline](playbooks/pipeline.yaml) |
| Schema or contract | Which field changed between the last good run and the failure? | [Contract](playbooks/contract.yaml) |
| SQL or transformation | Did a query revision or an input change affect the result? | [SQL](playbooks/sql.yaml) |
| GCP service | Do regional signals and service configuration agree? | [GCP](playbooks/gcp.yaml) |
| Access or connectivity | Did the identity lose permission, or did the request fail to connect? | [Access](playbooks/auth.yaml) |
| Infrastructure or configuration | Does measured pressure support an exhaustion claim? | [Infrastructure](playbooks/infra.yaml) |
| API or dependency | Is there evidence of a quota, a failing dependency or a retired route? | [API](playbooks/api.yaml) |
| Source data quality | Can manifests, counts and IDs explain the discrepancy? | [Quality](playbooks/quality.yaml) |
| Framework or application | Do stack frames and deployed revisions implicate a particular change? | [Application](playbooks/application.yaml) |

For unfamiliar signals the [fallback](playbooks/_fallback.yaml) tests general explanations. A new class can reuse existing checks through [another YAML playbook](docs/ADD_A_FAILURE_CLASS.md). New evidence semantics may require a new parser or predicate.

## Evaluate a new incident

Provide a non-sensitive directory, single file or ZIP. Include only evidence: alerts, logs, measurements, comparable runs, changes and optional snapshots. Do not give LOCUS an answer key or a playbook name. Use a fresh output path **outside the input tree**.

```sh
uv run --locked python -m core.cli selftest
uv run --locked python -m core.cli run --isolated --incident incidents/harbor-27 --out out/review-01
```

Replace `incidents/harbor-27` with your own path. `--isolated` refuses an existing report ID and configured response caches, skips previous-incident lookups and the bundled organization policy, and marks the trace. It does not guarantee that a known test is unseen. Check `usage.inference`, `usage.cache_hits`, `ingestion_gaps` and `root_cause.missing_evidence` before scoring a run. For normal desk use, replace the sample SLA and dashboard mapping in [org_context.yaml](org_context.yaml) with your own trusted policy.

| Input | How to use it |
| --- | --- |
| File, folder, ZIP or pasted text | [Bundle formats and field aliases](docs/BUNDLE.md). Browser uploads: up to 64 files, 10 MiB expanded. |
| Web application or stream processor | [POST a finite NDJSON window](docs/LIVE_INPUTS.md) to `/events/{name}`. Read progress and the final report URL. |
| Cloud Run | [Optional Cloud Logging reader](docs/LIVE_INPUTS.md#google-cloud-run-via-cloud-logging) with operator-selected project, region, service and time window. Requires authorized ADC. |
| Mounted evidence or organizer export | [CLI and HTTP reference](docs/INTERFACES.md). No external organizer API contract is assumed. |

## Results you can reproduce

The [isolated regression](eval/results/isolated/report.md) ran **25 known synthetic incidents** across all nine families with Qwen3 4B Instruct. It used **zero cached replies and zero history reads**. The [grader](eval/grade_reports.py) reads saved reports after investigation; expected labels live outside the evidence directories.

| Check | Matched | Interpretation |
| --- | ---: | --- |
| Failure family | 25/25 | Classification, not root-cause accuracy |
| First affected component | 20/20 | Only cases with a labeled component |
| Cause terms, family and component | 17/20 | Three expected diagnoses were withheld |
| Attribute or abstain | 22/25 | Includes five cases where withholding was expected |
| Remedy type | 21/25 | Checks category, not whether a proposed change would work |

One SQL case and one access case lacked paired runs and change history. In a contract case, the critic rejected the explanation. All three count as misses. In a [fourth case](eval/results/isolated/cases/quay-19.json) the rate-limit diagnosis matched, but the proposal reviewer flagged a missing safeguard. The expected remedy was withheld. **These results do not estimate performance on hidden or production incidents.**

**15 conditional proposals, 3 monitoring plans and 7 evidence requests.** All 25 handoffs remained pending. Each linked recording contains the masked package inside `trace.snapshot`, the tool and model steps, responses and the approval sheet. To verify them without inference:

```sh
uv run --locked python -m eval.grade_reports eval/results/isolated/cases
uv run --locked python -m eval.grade_reports eval/results/isolated/cases --json
```

The JSON audit reports applicable denominators and per-incident checks, including misses. The [review guide](SUBMISSION.md) maps each family to its input and recording and explains how to check the fresh full reports in the submission archive.

For new local model results:

```sh
uv run --locked python -m core.cli run-all --isolated --dir eval/blind --out out/regression-01
uv run --locked python -m eval.grade_reports out/regression-01
```

Despite its directory name, `eval/blind` is now a regression set. The [historical incident kit](docs/REPRODUCIBILITY.md#incident-kit) and mutation tests are separate experiments. Never mix their results with fresh inference.

## Review and export

Open `report.html` in the incident output folder or use the investigation desk. **Export Report JSON** downloads `LOCUS-<id>.json` with the validated `package`, ordered `trace` and recorded `responses`. The three originals remain available. [Snapshot replay](docs/FRAMEWORK.md#replay-semantics) checks the saved package and renders it again without asking the model to diagnose it twice.

**Approval JSON** exports the decision sheet with its record hashes. **Print / PDF** opens a standalone printable version. Diagnosis confidence and readiness are different: a well-supported cause can still result in a withheld change. Validation is a proposed checklist, never a completed production test.

The graph ends at `AWAITING_HUMAN_DECISION`. An engineer can **approve**, **reject** or **request more investigation**. A decision applies only to the displayed proposal, monitoring plan or evidence request. A requested deeper read archives the mounted report; for temporary uploads, supply an updated bundle to start a linked review. **Even approval cannot restart a job, deploy code or change permissions.**

## Operating boundaries

- The [gateway](core/gateway.py) exposes 14 named read methods. LOCUS writes local reports, locks and review records, not changes to the investigated system.
- The [ledger](core/ledger.py) masks recognized secrets and flags suspect instructions. Detection is heuristic. Limit access to inputs, exports and traces; never commit operational data.
- The desk is for a trusted local operator, not a public multi-tenant service. Origin checks are not authentication. Cloud Logging support is bounded and needs verification in your own project; there is no continuous hosted collector.
- Cloud services, incoming webhooks and message delivery are opt-in. Remote access requires deployment-specific validation, authentication and transport controls. No connector executes remediation.

**[Framework walkthrough](docs/FRAMEWORK.md) · [Design](docs/DESIGN.md) · [Run the checks](docs/REPRODUCIBILITY.md) · [Model and AI-use disclosure](docs/USAGE_DECLARATION.md) · [Third-party credits](docs/ATTRIBUTION.md)**
