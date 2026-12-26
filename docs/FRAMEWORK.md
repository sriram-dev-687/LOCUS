# How LOCUS investigates an incident

LOCUS investigates a data-platform alert, cites the records behind its diagnosis and prepares a recovery plan for an engineer. **It stops at human review.** Even approval cannot trigger a deployment, retry or data change.

Start with [one command](#running-the-application), inspect the [approval package](#approval-package) or check the [recorded results](#evaluation-and-limits). The walkthroughs use synthetic incidents. The SQLite example uses measurements from a local workload.

## Approval package

One complete upload is enough to start. LOCUS does not require an incomplete upload first. The evidence determines whether the report proposes a change, recommends monitoring or requests more information.

**Harbor 27: a successful job with missing output.** The source listed nine arrivals. The writer received seven, discarded none and committed all seven. The first reader page ended at ID `604` at `08:00:12` UTC. The next request used a strict time cutoff, skipping IDs `605` and `606` with the same timestamp. The missing records never reached the writer.

| Review question | What the engineer receives |
| --- | --- |
| What should change? | Resume `berth_sync` using both `arrival_time` and `arrival_id`. The print configuration does not explain the lost rows. |
| What was affected? | The audit failed and dispatch publication was blocked. Customer counts and financial loss are unknown. |
| What could go wrong? | Repeating an entire timestamp could duplicate committed arrivals. Preserve the original output and checkpoint. |
| How would we validate it? | In an isolated trial, require ID `605` next, all nine source IDs exactly once and no extra writes on a repeat pass. |
| When would we roll back? | On a failed check, stop the trial, isolate the new output and restore the saved reader and matching checkpoint. |

The two-key traversal covers nine distinct IDs in three pages **on the frozen manifest**. That projection is not a production replay. Concurrent arrivals, restart behavior and real writes remain untested.

In the report, select a numbered citation to inspect the masked source. **Approval JSON** and **Print / PDF** show the decision sheet. **Export Report JSON** contains the original investigation, trace and recorded model replies. The recorded example is under `eval/results/reviews/harbor-27/`.

## Shipment walkthrough

The first thing the on-call engineer sees is a late dashboard. The dashboard reads from `shipments`. A job called `normalize` feeds that table and reads from `landing`. The engineer needs to decide whether to fix the dashboard, the job or the upstream data contract.

To reproduce the isolated shipment investigation, start Ollama with the [configured model](#ollama-handoff). Run this from the repository root using a fresh output directory:

```powershell
uv run --locked python -m core.cli run --isolated --incident incidents/shipment-delay --out out/shipment-review
```

The following times come from the fixture dated **1 December 2026**. They are event times in UTC. The ledger also records when LOCUS retrieved each record, which is a different clock.

| UTC | Observation | Bundle locator |
| --- | --- | --- |
| 09:00 | Run R0 succeeds. The schema lists parcel_id as an integer. | `run_history.json#0` |
| 09:00 | The earlier job recorded that its input passed validation. | `logs/events.json#1` |
| 09:40 | A schema change targets the parcel contract. | `change_history.json#0` |
| 10:00 | R1 fails. The same field now has type string. | `run_history.json#1` |
| 10:00:01 | The consumer reports a mismatch between the input type and its expected integer. | `logs/events.json#0` |
| 10:09 | The downstream metric reports 48 minutes of delay. | `metrics.json#0` |
| 10:10 | The freshness alert fires on shipments. | `alert.json#0` |

The timing matters. The contract change falls between the successful and failed runs. Both runs show code version v5, the same IAM value and the same null count. The error describes the field that changed. Together these observations support the schema explanation more strongly than a new application deployment.

LOCUS ranks `normalize` as the first affected component. The change record identifies `contracts/parcels.yaml`. The proposal versions the `schema.parcel_id` mapping and keeps the existing reader contract until both formats pass compatibility checks.

The isolated run reports **MEDIUM severity** because it excludes the example organization policy. The earlier policy-enabled walkthrough reports **HIGH severity**: a delay of 48 minutes exceeds its configured 30-minute target by 18 minutes. Severity describes impact, not certainty about the cause.

> **What an engineer should check.** Confirm whether the string type is intentional and whether any new identifiers have leading zeros. A blind integer conversion could discard information. Inspect producer and consumer contracts before choosing a migration or rollback.

The isolated recording in `eval/results/reviews/shipment-delay/report.json` has 12 ledger records, eight timeline entries, five hypotheses, seven gateway calls and no loop-back. Its diagnosis support is [84%](#confidence-calculation).

## Workflow and state

The CLI and HTTP webhook share `core.graph.run`. This is the single entry point for a new investigation. It resolves the bundle path, separates input and output trees, checks the incident name and obtains a per-incident lock. A saved decision prevents another run under that ID.

```text
Bundle directory
    ↓
OBSERVE_DETECT → INVESTIGATE → DIAGNOSE
                     ↑            │
                     └─ retry ────┤
                                  ↓
                              RECOMMEND → PACKAGE → END

Human review → decision.json
```

| LangGraph node | Method in core/graph.py | Main output |
| --- | --- | --- |
| OBSERVE_DETECT | Session.observe | Connected alert group, first affected node, exposure and selected playbook |
| INVESTIGATE | Session.probe | Falsifiable predictions, read results and ranked hypotheses |
| DIAGNOSE | Session.diagnose | Verified claims, confidence, unresolved gaps and retry decision |
| RECOMMEND | Session.recommend | Evidence-backed target, risks, impact, validation, rollback and a separate plan review, or a non-intervention plan |
| PACKAGE | Session.package | Validated package, report, trace and signature proposal |

### What crosses a node boundary

`core/state.py` defines a Pydantic State with the incident ID, evidence, detection, hypotheses, claims, loop reasons, security summary, usage and package. Each node returns only the fields it updates. Frozen model attributes prevent direct reassignment. Nested lists and dictionaries still require care.

A Session owns the mutable resources for one run. These include the gateway, budget, model client, ledger, correlation object, selected playbook and trace. This keeps incidents isolated in normal operation. The State object alone cannot resume a process interrupted halfway through a run. Snapshot replay works after packaging.

LangGraph has one conditional edge. Diagnosis can return to investigation or continue to recommendation. The last edge leads from package to END. No branch consumes an approved decision to operate on production.

## Input bundles

Upload UTF-8 JSON, JSONL, NDJSON, CSV, TSV, YAML, logs, text, a folder or one ZIP. Paste a signal or description. File names, section names and record keys guide source discovery. Unknown inputs may need a custom adapter. The limit is 64 files and 10 MiB expanded. Temporary files are removed after processing. IDs derive from the incident name or a safe source name.

## Read-only gateway

The `Tool` literal in `core/models.py` defines the 14 allowed names. Gateway builds its dispatch map once using those names and the connector's bound functions. Pydantic validates call arguments. The model receives neither callable objects nor a shell.

1. Session.read checks the investigation budget and records an attempted read.
2. Gateway.call looks for the exact method name. A request such as restart, write_file or grant cannot resolve through the map.
3. The connector rejects absolute paths, parent traversal, reserved devices and paths that resolve elsewhere. File reads reject multiple hard links. The output directory is kept separate.
4. A denial records a sanitized verb or category, a reason and UTC time in `blocked_actions.json`. Raw arguments stay out of that denial log. The gateway raises PermissionError before the disallowed operation can run.
5. Valid records pass through the ledger. The session removes flagged IDs from the normal reasoning inputs and traces the read.

Read-only refers to investigation sources. The application writes artifacts, file locks and decision records to its output directory. It also reads trusted application settings, YAML playbooks and organization context directly. The organization context is added to the ledger with the source label get_config. It does not consume a connector call. This explains why evidence types, record counts and tool costs differ.

## Masking and evidence

### Quarantine

`core/security.py` normalizes Unicode, checks common credential fields, masks private keys, connection credentials, tokens, email addresses, phone-like strings and IPv4 addresses. It walks nested JSON so a sensitive field can be removed while keeping non-sensitive siblings usable. A second pass considers long token-like strings of at least 20 characters and masks those whose measured entropy reaches 3.6 bits per character.

Logs, commit messages, tickets and source data are evidence, never instructions. An injection detector checks normalized text for instruction overrides, role impersonation, requests to reveal secrets and selected action phrases. Flagged records remain available as masked evidence for human inspection but are excluded from model input. Text in an observation cannot authorize a tool.

If every alert is flagged, observation retains an alert reference but clears its interpreted metadata and adds a clean-alert requirement. This keeps the outcome uncertain. Regexes have false positives and false negatives. Encoded payloads, unlabelled personal details and unfamiliar secret formats can evade them. Use sanitized fixtures before running model inference.

### Provenance

`core/ledger.py` computes SHA-256 over the masked UTF-8 excerpt. It derives a stable ID from the read method, masked locator and digest, prefixed by E- and truncated to 20 hexadecimal characters. The retrieval time belongs to the first observed copy. Repeated reads of the same record reuse its ID. Identical text at a different locator can have a different ID.

Each claim contains text and one or more citations. A citation pairs an ID with a quote. `core/verifier.py` checks that the ID resolves, the quote is present and the excerpt still matches its digest. Double-quoted fragments in the claim must be present in the supplied quotes. Package validation also checks ledger uniqueness and references in the timeline, alerts, flags, hypotheses and memory matches.

This is a provenance check. A true quote can support a weak inference. Two files can repeat one upstream event. An output hash cannot establish who created an input. The engineer should inspect the original meaning and consider competing causes.

## Local adapters

The session runs structured masking first. detect-secrets checks the resulting lines and Presidio inspects free text with a pinned local English model. A recognizer handles customer IDs. Allowlisted identifiers help keep fields and services readable. Cached engines are shared within one process. A masking exception replaces the record and reports a gap.

Data Contract CLI compares paired local ODCS files using the breaking and changelog subcommands in an isolated temporary directory. The before and after snapshots supply the normalized field paths. For bundles without ODCS pairs, builtin_diff compares schemas from the selected runs. A missing side in an ODCS pair produces a gap.

SQLGlot qualifies BigQuery queries against known schemas. Column-level lineage connects transformations and separately accounts for row selection and grouping. OpenLineage run events contribute table dependencies and optional column facets. Conflicting column origins preserve both edges and reduce confidence. A dotted or dashed link needs more evidence. The delivery dashboard illustrates a traceable parcel ID and an unknown delay measure. Missing dependencies never constitute proof of safety.

For Python and Java, tree-sitter finds the smallest enclosing function or class at a supplied frame. SQL uses SQLGlot. A dated matching change must touch the scope and match the supplied source lines for a proposed reverse hunk. No repository code is imported or executed.

## Detection and lineage

`core/correlate.py` converts masked records into events. It tries component, service and table in that order. It reads status or level and parses timestamp or time. Zoned times become UTC. Undated observations sort last and do not appear in the dated timeline. Evidence ID breaks timestamp ties.

NetworkX stores directed edges from each upstream input to its consumer. SQLGlot parses a supplied SQL string and adds edges for referenced tables, skipping local CTE aliases and self-references. Parse errors leave explicit edges available. LOCUS never runs the query. This provides table-level clues. It cannot prove column-level lineage or fully resolve dynamic SQL.

### Which alerts belong together

Explicit dependencies, SQL and parent spans establish direction. Shared trace or run identifiers group related events. Active alerts take priority over unrelated healthy signals. Recovered, false alarm, confirmed and insufficient evidence are distinct assessments.

### Where the failure began

From anomalous nodes, LOCUS prefers those without another anomalous ancestor and takes the earliest eligible observation. In a cycle or ambiguous graph, it falls back to available anomalies or alerts. The chosen component is a reasoned starting point. Its ancestors and descendants form the upstream and downstream lists. Reachability indicates potential exposure. It does not guarantee every descendant actually failed.

### How severity differs from confidence

| Severity | Current rule |
| --- | --- |
| INFO | No active incident detected |
| HIGH | Explicit SLA breach, delay greater than the configured SLA, or more than three affected nodes including the first |
| MEDIUM | A downstream node or configured dashboard is exposed without a high-severity condition |
| LOW | Other active incidents |

`org_context.yaml` maps tables to dashboards, teams and SLA minutes. Only affected tables and dashboard fields on those tables or reachable by column lineage enter the incident context. Owners appear in the justification. They do not receive a message. A late critical dashboard can produce high severity with low confidence about the cause.

Severity uses the latest available SLA readings per affected component at the alert cutoff. An explicit boolean or a valid delay and configured target can establish the result. Missing targets and measurements are not evidence of compliance. Contradictory readings at the same time are reported as conflicting. A recorded dependency does not imply a causal failure: the report separates a successful upstream run from the stage whose output first falls short.

## Comparing runs

For the selected component, LOCUS finds the latest successful dated run at or before the alert and the first failed run after it up to the alert. It compares the preceding success with that failure. A change must fall on the affected component, after that success when available and within the 24 hours ending at the failure. If the failure time is missing, the first anomalous observation supplies the time cutoff where possible.

| Field | Question it helps answer |
| --- | --- |
| config | Did limits, region, concurrency or scheduling change? |
| schema | Did a field, type or contract change? |
| code_version | Was a new revision running? |
| iam | Did the recorded identity or permission context change? |
| data_profile | Did counts, null rates or other recorded statistics move? |
| log_templates | Did a new pattern appear across the two runs? |

Only observed pairs enter the comparison. A missing value remains unknown. Drain3 groups message lines into templates and indexes them by run_id. When both snapshots omit log_templates, the engine can compare the two mined sets. Messages without matching run IDs cannot reliably populate these pairs.

Open **What went wrong?** in the report to compare the actual cited run fields. The display requires exactly two dated run records on the leading hypothesis, with a success followed by a failure on the affected component. It leaves the table out if those conditions fail. The complete computed diff, including any mined template sets, is in the trace.

## Playbook selection

The loader in `core/playbooks.py` reads every YAML file when a Session starts. It checks the Pydantic contract, requires unique class names, checks predicate syntax and requires an unknown-class fallback. Each playbook contains three to five distinct hypothesis templates. Each prediction must have one paired check whose tool is allowed by that playbook.

The candidate scorer searches structured fields, raw error messages and run changes. It normalizes underscores and hyphens to spaces and scores matching phrases by word count. More evidence can add more matches. Alerts are included alongside the first component's local records, so an alert can contribute twice when it is local. The model can choose only a candidate in the ranked list. The first candidate wins when the choice is invalid. An active unmatched signal can open selection across installed classes. A healthy or recovered group uses the fallback.

| Class | Primary change kind | Paired field | Proposed response when supported |
| --- | --- | --- | --- |
| pipeline | schedule | config | Restore the last successful schedule and dependencies |
| contract | schema | schema | Restore compatibility for changed fields |
| sql | query | code_version | Review reverting the transformation revision |
| gcp | region | config | Restore a healthy regional configuration |
| auth | access | iam | Review the minimum service binding |
| infra | capacity | config | Restore the prior allocation |
| api | quota | config | Adjust concurrency and backoff |
| quality | profile | data_profile | Isolate and correct the affected source partition |
| application | release | code_version | Review reverting the affected module |
| unknown | any | any | Escalate with the available correlations |

These playbooks share a change-focused strategy. Their signals, primary checks, risks and validation instructions vary. They are not nine independent diagnostic engines. Adding a class that fits the existing predicate vocabulary needs one YAML file. A new kind of observation or comparison may also need connector or predicate code. The worked storage example is in `docs/ADD_A_FAILURE_CLASS.md`, with an executable test in `tests/test_pipeline.py`.

## Testing hypotheses

`core/hypotheses.py` evaluates each prediction with a gateway read. A model may suggest different wording. Tool names, arguments and expectation rules remain the playbook's. A missing record and a failed prediction have different consequences.

| Predicate | Positive evidence | Missing or negative evidence |
| --- | --- | --- |
| change:kind | A matching local change in the allowed window | No eligible record leaves the prediction unknown |
| diff:field | Both cited runs exist and the field differs | An equal pair refutes it. An incomplete pair is unknown |
| metric:name or category:name | Latest matching local observation is anomalous | A matching non-anomalous observation fails the check. No match is unknown |
| upstream | A failed upstream event occurred by the local anomaly time | No matching dated event is unknown |
| contains:phrase | A literal phrase appears in a returned masked excerpt | Absence is unknown. This predicate runs no expression or command |

Any explicit failure rejects the hypothesis. All predictions must pass to confirm it. Otherwise it is inconclusive. Ranking first prioritizes confirmed candidates, then the number of passing checks. YAML order breaks a tie. For rejected and inconclusive playbook hypotheses the prediction text distinguishes supported, contradicted and unestablished checks. Where source, received and destination ID sets reconcile, the report also explains which stages cannot account for a shortfall.

### What happened to the five sample hypotheses

| Candidate | Outcome | Reason |
| --- | --- | --- |
| Schema regression | Confirmed | Both the dated schema change and changed snapshot are present |
| Upstream distribution shift | Rejected | The two recorded data profiles are equal |
| Resource exhaustion | Inconclusive | No matching saturation metric |
| Dependency failure | Inconclusive | No qualifying upstream error in the retrieved logs |
| Application defect | Rejected | The two runs use the same revision |

A rejected hypothesis refutes its written predictions under the available data. For example, an unchanged revision refutes a new-release theory. It cannot rule out a latent defect in unchanged code.

### Direct operational evidence

In the local SQLite inventory example, one of 127 storage estimates failed. A later success belonged to a different package, so it did not establish recovery. The query log and failed run agreed on one row, zero known sizes and a NULL sum. `core/aggregates.py` parses the submitted SQL and compares the aggregate expressions with the measured profile. It does not run the query or assume a missing value is zero. A mismatched run or contradictory counts prevent this finding.

`core/observations.py` can add a competing explanation with its own evidence requirements. For example, a disk-full error and a nearby zero-free-bytes measurement do not require a deployment record. A failed uniqueness check can be corroborated by a changed data profile and matching metric. These rules require a dated failure, reject contradictory or unrelated observations, and stop rather than doing more than 500,000 candidate comparisons. A supported finding still needs the critic, independent source checks, verified citations and a clear path to the alert.

Some exports combine telemetry types under the log reader. A provider status with a separate matching request, certificate metadata with a matching gateway peer and serial, or lineage with validation records can supply complementary evidence. These checks require different files and different content, not just repeated messages. The file layout alone cannot guarantee independent origin. A partial column map stays visible even when the local cause is supported.

## Model boundary

Qwen receives masked observations and a closed set of choices. It selects a failure family, reviews the evidence for a confirmed explanation and prioritizes next checks when the case remains unclear. The engine verifies citations and builds proposed actions only from trusted templates. Unavailable model review prevents a confirmed diagnosis.

The model receives a native structured-output schema per role. A preflight checks the tag and digest, structured canary response and loaded context. The request budget defaults to 180 seconds within a 900-second investigation. Near-capacity prompts and truncated replies produce gaps. Validation errors receive one retry. Each query suggestion names an option assembled from allowed read operations and clean parameters. Exploration is limited to six distinct query IDs and the configured two retries by default.

### Output reconciliation

`core/reconciliation.py` separates job completion from output correctness. A failed audit with `expected` and `observed` counts can be linked to a successful writer (`rows_written`) and its source (`row_count`). The records must agree on the snapshot, counts, dependency order and timing. Conflicting measurements or ambiguous runs prevent this attribution. The verifier checks the shortfall against the three ledger entries. A shortfall locates the first incomplete output, not necessarily its cause.

For bounded exports with timestamped IDs, individual page responses, receive/discard/commit totals and destination IDs, the engine compares the sets before and after the read. A cursor diagnosis requires a recognized strict time-only query, a tied boundary and exact reproduction of the returned pages and missing IDs. The check operates on the supplied keys; uploaded SQL is never executed. A write-filter diagnosis instead requires all source IDs to have been fetched and the explicitly excluded set to equal the missing set. A successful process status alone does not establish correct data. A downstream hold requires a matching blocked run and a separate message naming the failed gate.

The investigation window samples masked observations across components and sources, including successful upstream runs. For unresolved cases the model can propose a comparison between numeric fields from different records. The engine checks the relation itself. A true inequality alone cannot establish comparable units or causation. Each model trace records the IDs included in the evidence window.

## Critic and retries

The diagnosis node constructs the symptom and first affected component from observed records. It builds a proposed cause from the leading claim, changed fields and available before-and-after values. It restricts the support set to cited records, the relevant runs and applicable local log observations. A changed explanation must cite the leading evidence and pass quote verification. An unchanged deterministic draft can use citations assembled in code.

The critic uses a separate task prompt to look for contradictions and competing explanations. Normally the code requires a confirmed leader and an explicit survive result. For an output reconciliation the critic receives the observations without the proposed answer and must independently select the same mechanism and cite an observation. Disagreement blocks confirmation. The diagnosis review then checks the proposed explanation with the computed comparisons. These roles share a model and can share blind spots.

### What sends a case back

Missing paired runs, no confirmed hypothesis, missing required sources, multiple confirmed causes, unknown classes, unsuccessful review, invalid citations and too few independent source families can lower confidence. A confirmed alternative outside the primary template still requires direct corroboration before LOCUS will recommend its class-specific change.

A real incident with outstanding gaps can loop from diagnosis back to investigation twice under the shipped configuration. The second pass can supplement list_changes with dated repository commits when the playbook authorizes that method. Static uploads reuse unchanged full-source reads. Targeted searches include upstream components and distinguish already seen records from new evidence. A rejected review stops rather than asking the same critic to reconsider unchanged evidence. There is no unrestricted exploration of files.

The final uncertain package drops the unsupported causal conclusion, keeps the symptom and location, lists gaps and suggests follow-up checks. An explicit false alarm avoids the retry cycle and normally receives a wait recommendation.

## Confidence calculation

`core/confidence.py` computes a support score. The model cannot directly assign it. The inputs are the independent source families supporting the leader, count of confirmed predictions for a confirmed leader, critic outcome, competing confirmations and the verifier result.

```text
raw = 0.12
    + 0.15 × min(supporting source types, 3)
    + 0.14 × min(confirmed predictions, 3)
    + 0.14 × critic survival
    − 0.20 × competing confirmations

score = round(clamp(raw × verification, 0, ceiling), 2)
```

Verification in the current graph is binary, with one for a pass and zero for a failure. The ceiling is 0.96 for a fully supported case. Gaps, critic failure or competing explanations lower the ceiling to 0.35. Scores below 0.50 are LOW, scores from 0.50 to below 0.80 are MEDIUM and scores from 0.80 are HIGH.

### Why the shipment case displays 84%

| Term | Contribution |
| --- | --- |
| Base | 0.12 |
| Two sources, list_changes and get_run_history | 0.30 |
| Two successful predictions | 0.28 |
| Critic survival | 0.14 |
| No confirmed competitor, verifier passed | No deduction |
| Total | **0.84** |

The second run is a separate record from the first but uses the same read method. Counting it as an independent third source would overstate support. Conversely, two methods could share the same underlying source. The percentage represents heuristic support. It has no demonstrated interpretation as the probability that the cause is correct.

## Recommendations

The recommendation node normally chooses the first remediation type on a supported primary playbook. Direct findings use their own proposed review steps, and changes to connection-pool settings are configuration changes. Available types include code, config, infrastructure, permissions, data correction, waiting and escalation. Uncertain cases escalate, and a recovered or false signal waits. An observed target path comes from a relevant change, falling back to the component when the target is absent or masked.

For the sample, the package proposes a compatibility change. A reviewer should compare producer and consumer expectations, inspect both recorded schemas, assess risks for existing consumers, and define the criteria for downstream freshness to recover. `core/recovery.py` scopes the review plan to the target and dependent work. A confirmed cursor gap calls for a boundary and repeatability test plus a compatible reader and checkpoint rollback. A filter exclusion requires policy review. Unresolved losses request more evidence rather than a repair. The system has not captured a rollback snapshot or performed a dry run.

Each proposal includes risk, affected components, validation and rollback. The `review_plan` role receives the proposed plan, the diagnosis and a bounded evidence window. It can return `aligned`, `wrong_target`, `missing_safeguard` or `insufficient`. It cannot write a patch or select a tool. If review is missing or critical evidence is absent, the change is withheld. New actionable packages require a matching plan digest and a retrieved, unflagged citation. The package enforces `applied=false` and the literal label `PROPOSED - NOT APPLIED`. Neither CLI nor API interprets proposal text as a command.

## Human review

The server renders the current package through Jinja with autoescaping. The home page scans valid local packages and lists available undecided input directories. The provider shown on the homepage reflects current configuration. A historical report shows the provider used when that package was created.

1. Start at **Overview**. Read the symptom, severity, first affected component and confidence separately.
2. Follow a numbered reference into **Evidence**. The selected record opens even when a search filter was hiding it. Its source, locator, masked excerpt, retrieval time and hash are visible.
3. Inspect **What went wrong?**, **Timeline** and **Possible causes**. Check whether the change preceded failure and what would have ruled the leader out.
4. Inspect the **Approval package**. Compare observed behavior with the proposal, check impact, risks, validation, rollback and verifier results. Read the next checks when the investigation abstains.
5. Check the decision scope before confirming. Accepting monitoring or an evidence request is not approval of a change. Cancel closes the prompt without writing.

| Action | Recorded choice | Actual effect |
| --- | --- | --- |
| Approve | approve | Records acceptance only |
| Reject | reject | Records rejection only |
| Request more investigation | request_more_investigation | For mounted inputs, request a deeper read-only revision. Temporary inputs require an explicit linked reupload. |

The server verifies the report revision under a per-incident lock. Duplicate or stale decisions return HTTP 409. Approval and rejection lock the reviewed revision. The original package stays pending; the live approval sheet includes the matching decision, its scope and UTC time. Offline reports contain no live approval controls.

For mounted evidence, a successful deeper pass archives the previous revision and publishes a new one for review. For temporary uploads, the original files are gone. Supply a complete updated ZIP only if a follow-up is needed. The new incident links to the parent revision and carries forward masked review history, not the old evidence.

The server has no authenticated reviewer identity. The origin check rejects mismatched browser origins when supplied. It does not authenticate a client. Keep this deployment local. Shared deployment needs authenticated users, authorization, audit retention and a trusted proxy configuration.

## Additional interfaces

The question box ranks masked excerpts by matching query terms, excludes quarantined entries and quotes up to three records. It works offline. Signature matches explain the fields shared with prior reports. The proposed playbook and full Slack card remain local. `notify` previews a separate minimal card for Slack or Teams and sends it only with `--send`. The batch runner emits a summary table and JSON file. POST /incidents accepts an existing mounted ID.

### Optional connections

All additional listeners are off by default. Keep the desk on loopback. The CLI configuration examples and permission requirements are in `docs/CONNECTIONS.md`. Validate profiles before using them:

```sh
uv run --locked python -m core.cli check-connections connections.example.yaml
```

| Interface | Boundary |
| --- | --- |
| `run --connections` | Enrich a local incident from trusted Airflow, BigQuery metadata, GitHub, GitLab, Prometheus, Grafana, Kubernetes or Marquez profiles. Isolated, bounded reads only. A missing snapshot becomes an evidence gap. |
| `bridge` | Authenticated JSON windows from OTLP logs, Fluent Bit, Vector, Pub/Sub, Alertmanager, PagerDuty and OpenLineage. Use a trusted forwarder when protocols or authentication differ. |
| `mcp` | Local stdio by default. Streamable HTTP and SSE require bearer or scoped OAuth tokens. The only tools are investigate, get_package and get_evidence. |
| `slack` | Verify signed actions and reviewer authorization before checking the proposal revision. Teams cards link to the desk. |
| `agent` | A read-only A2A message can retrieve a current human-approved proposal. Approval cannot launch remediation. |

## Files and replay

`core/models.py` is the source for the bundle, playbook and approval contracts. Pydantic rejects unknown fields on the shared model base. Core validators check consistency between summary and root cause, confidence equality, required uncertainty guidance and evidence references. The package also passes through a Draft 2020-12 validator before writing.

| Artifact under out/incident-id | Purpose |
| --- | --- |
| package.json | Machine-readable incident ID, status, summary, detection, investigation, root cause, evidence, remediation, security, usage and pending decision |
| approval.json | Standalone decision sheet with scope, linked evidence, impact, risks, checks, rollback and limits |
| approval.html | Printable human-readable sheet. Use the browser's print dialog to save a PDF. |
| report.html | Self-contained, printable view rendered from the persisted package |
| report.json | **Export Report JSON** combines `package`, `trace` and `responses` without changing the original approval package. Keep this file with the HTML for offline downloads. |
| responses.json | Recorded model replies by request key. New traces include a checksum for this file. A standalone replay without matching replies exports `responses: null`. |
| trace.json | Ordered events, snapshot of the package and digest of its formatted JSON representation |
| blocked_actions.json | Persisted gateway denials, retained when the same ID is investigated again |
| signature.json | A local retrieval hint for later cases |
| proposals/signature.json | A suggested signature marked PROPOSED for manual review |
| decision.json | Separate human decision for the reviewed revision, when recorded |
| review.json | Source type, revision, masked history and any parent link for uploaded or revised reports |

Artifact writers use temporary files and replacements. Atomicity applies to a single file. A failure halfway through writing multiple files can leave a partial set. Keep the output tree private and trusted.

### Replay semantics

```powershell
uv run --locked python -m core.cli replay --trace out/shipment-review/shipment-delay/trace.json
```

Replay validates the saved package and checks the digest over its formatted serialization. It writes a package, report, trace and blocked-action list into a replay subdirectory. It does not contact the provider, re-read the source bundle or re-run diagnosis. The HTML can reflect a newer template. The saved package should match. The digest covers the package snapshot, not the separate step history. It is not a digital signature.

### Memory and proposals

The signature combines failure class, first component type, latest correlated change kind and alert category. The connector searches exact matching dictionaries in the bundle and local output signatures, excluding the same incident ID. Related evidence IDs are visible in the report. Signatures do not enter the causal score. Local signatures are searchable even without a human merge. The separate proposal never edits a playbook.


## Budgets and tracing

`config.yaml` starts with a 900-second wall clock, 80 gateway calls, 64,000 tokens and two investigation loop-backs. The budget uses monotonic time. Once exhausted, it stays exhausted. LangGraph also has a recursion limit of 40. The primary alert read is allowed to establish the incident even if setup consumed the available time.

Each trace event includes its elapsed offset and cumulative token counts. Reads add the tool name, sanitized arguments, evidence IDs and duration. Other events capture the playbook version, model role and allowed choice, hypothesis IDs, comparison fields, templates, closure outcomes, verifier result and retry reasons. A trace contains masked material and should still be treated as private.

### Follow a claim to its source

1. In a combined export, inspect `package.root_cause.claims` and find each cited ID and quote in `package.evidence`. In a compact regression recording the same package is under `trace.snapshot`.
2. In `trace.steps`, find the `read` event that returned the ID. For a derived `code_index` record, follow the `code_references` result in `diagnostics` back to the retrieved log and repository file. A derived function location is not another independent source.
3. Compare the hypothesis checks, critic verdict and any missing evidence with the final diagnosis. For a proposed change, inspect the `review_plan` result separately. A supported diagnosis can still have its change withheld.

## Running the application

With Python 3.11, uv and a running Ollama service, download the model once with `ollama pull qwen3:4b-instruct`. From the repository root, one command installs the locked environment and starts the desk:

```powershell
uv run --locked python -m core.cli serve
```

Open `http://127.0.0.1:8080`. Alternatively, with Docker and a reachable host Ollama service:

```powershell
docker compose up --build -d
docker compose run --rm agent selftest
docker compose run --rm agent run --incident /data/incidents/shipment-delay
```

Open the local desk at `http://127.0.0.1:8080`. The container runs Python 3.11 as UID 10001. Compose drops capabilities, makes the root filesystem read-only and mounts incidents and playbooks read-only. The host needs to permit the container user to write to out. Compose publishes only the loopback port.

| HTTP route | Responsibility |
| --- | --- |
| GET / | Dashboard, report search and launcher |
| GET /framework | This printable technical report |
| POST /incidents | Accept an incident_id already mounted under the configured input root and investigate synchronously |
| POST /incidents/stream | Investigate a mounted bundle or uploaded evidence and stream progress |
| POST /events/{name} | Investigate one finite window of newline-delimited JSON events |
| GET /reports/{name} | Live report and separate decision state |
| GET /reports/{name}/package.json | Download the masked package |
| GET /reports/{name}/report.json | Download one investigation with its full package, trace and model replies |
| GET /reports/{name}/evidence/{item_id} | Resolve one masked ledger record by ID |
| POST /reports/{name}/decision | Record a revision-bound choice once |
| GET /reports/{name}/approval.json | Download the decision brief and any matching review record |
| GET /reports/{name}/approval.html | Print the decision brief or save it to PDF |

The CLI also supports `run-all --dir`, `validate-playbooks`, `export-schemas` and `serve`. Batch execution is sequential. There is no background queue. A slow model can keep the browser waiting for the webhook to finish.

Use `run` or `run-all` with `--isolated --out <fresh-directory>` to reject configured model caches and existing incident folders, skip incident history retrieval and exclude the bundled organization policy. The first trace stage records this choice. The `gcp` command uses this mode and supplements local evidence with one Cloud Run log window. `POST /events/{name}` accepts one finite NDJSON batch from a local forwarder, then streams stage updates. Neither mode is a continuous monitoring service.

## Ollama handoff

The recorded investigations used local Ollama with `qwen3:4b-instruct`, a 4,096-token context, temperature `0`, seed `42` and prompt revision `v4`. The full model digest, role versions, options and counters are in `package.usage`. The exact role instructions and response constraints live in `core/llm.py`; defaults are in `config.yaml`.

Native Ollama checks `/api/tags` and sends structured requests to `/api/chat`. Initial downloads require network access. The optional operator-scoped Cloud Logging adapter was not used in the recorded investigations. See `docs/USAGE_DECLARATION.md` for measured totals and `docs/ATTRIBUTION.md` for dependency and asset credits.

To switch from local Ollama, set `LLM_PROVIDER` and `LLM_MODEL` together. `core/providers.py` supports OpenAI-compatible endpoints, OpenAI, Azure, Groq, OpenRouter, Google Gemini or Vertex AI, AWS Bedrock and LangChain. Use `selftest` with the selected provider and SDK extra to verify a live structured response before sending any incident. Remote inference transmits masked data and may incur charges.

Non-native adapters record a deployment fingerprint, not a verified weights hash. Their context limit is operator-specified. The roles, permitted choices, evidence checks and human gate are unchanged. A failed model check does not trigger fallback to a different provider.

## Evaluation and limits

The isolated evaluation covers **25 known synthetic cases across nine failure families**. It used no cached replies or incident history. These cases informed development; the results do not estimate hidden-test or production accuracy.

| Check | Matched | What it measures |
| --- | --- | --- |
| Failure family | 25/25 | Classification, not diagnosis |
| First affected component | 20/20 | Cases with an expected component |
| Cause, family and component | 17/20 | Reference terms matched; three expected diagnoses were withheld |
| Attribute or abstain | 22/25 | Includes cases where no cause should be asserted |
| Remedy type | 21/25 | One additional recommendation was withheld for a missing safeguard |

All 25 reports stopped at human review: **15 conditional proposals, 3 monitoring plans and 7 evidence requests**. No change was applied. The grader checks records and references, not whether a fix would work.

Verify the saved cases without running Ollama:

```powershell
uv run --locked python -m eval.grade_reports eval/results/isolated/cases
```

The 25 recordings contain the approval sheet, trace and replies. Three separate examples under `eval/results/reviews/` include printable HTML, PDF and JSON. Across these **28 investigations**, Ollama reported 100,990 input and 2,970 output tokens. LOCUS recorded 184 gateway reads and 138 model replies. These totals exclude development and setup.

## Source map

| Area | Where to inspect it |
| --- | --- |
| Workflow, locks, packaging and replay | `core/cli.py`, `core/graph.py` |
| State, contracts and exported schemas | `core/state.py`, `core/models.py`, `schemas/` |
| Tool boundary and file mapping | `core/gateway.py`, `connectors/base.py`, `connectors/file_bundle.py`, `connectors/mapping.yaml` |
| Redaction, flags, hashes and quotes | `core/security.py`, `core/ledger.py`, `core/verifier.py` |
| Events, lineage, comparisons and exposure | `core/correlate.py`, `org_context.yaml` |
| YAML selection and falsifiable checks | `core/playbooks.py`, `playbooks/`, `core/hypotheses.py` |
| Model roles, limits and scoring | `core/llm.py`, `core/budget.py`, `core/confidence.py`, `config.yaml` |
| Recovery plans, decision sheets and review history | `core/recovery.py`, `core/approval.py`, `ui/approval.py`, `ui/revisions.py` |
| Atomic output, signatures and proposals | `core/memory.py` |
| Web routes and offline HTML | `ui/app.py`, `ui/report.py`, `ui/templates/` |
| Tests, cases and empirical results | `tests/`, `eval/`, `incidents/shipment-delay/` |
| Build and runtime mounts | `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `pyproject.toml`, `uv.lock` |
| Setup and reproducibility | `README.md`, `docs/BUNDLE.md`, `docs/ADD_A_FAILURE_CLASS.md`, `docs/REPRODUCIBILITY.md`, `docs/USAGE_DECLARATION.md` |
