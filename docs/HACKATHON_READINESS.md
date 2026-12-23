# Historical planning notes | IITM FedEx SMART Center Hackathon

> **Archive, not the current operating guide.** The pre-Ollama baseline, proposed work and input limitations below describe development history. For the submission use the [current README](../README.md), [interfaces](INTERFACES.md), [fresh regression results](../eval/results/isolated/report.md) and [usage declaration](USAGE_DECLARATION.md). The current runtime has no simulated model fallback.

Research checked 22 December 2026, IST. The recommendations below are for our team. The [IIT Madras listing on Unstop](https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058) is the public source for the event rules and dates.

## How the incident reaches us

**Expect to start from a symptom. Build so LOCUS can find the evidence itself.** The organizer describes one abnormal signal from a live data platform, with the agent investigating independently. Judges will inspect the code and run unseen incidents. The public brief names the kinds of evidence the agent should investigate. It leaves their delivery mechanism open. [Problem and rules](https://api.unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058)

There are three separate questions.

1. **What do we submit?** For Level 1 the listing requests links to the repository and presentation, plus a demonstration of the working detection and diagnosis workflow to qualify. Prepare a synthetic demonstration now. Whether every team also receives a common dataset is unconfirmed.
2. **What starts an investigation?** A symptom such as a late table, failing job, unexpected metric or access error. The team should be able to start a run without selecting a playbook, naming a culprit or supplying a known-good answer.
3. **Where does the evidence live?** Files, a preconfigured environment, or read-only services could each satisfy the brief. I found no public sample payload, directory specification, tool schema, judge command, scoring weights, runtime limit, network policy or mandated model. The mention of a live platform does not establish that teams will get production credentials. Confirm any newer team-only instructions before fixing the interface.

### Schedule and deliverables

| Milestone | Published timing in IST | What to have ready |
| --- | --- | --- |
| Registration | Ends 22 Dec 2026 at 11:59 pm | Confirm the team of 2–4 is registered. |
| Level 1 | 17–24 Dec 2026, closes 11:59 pm on the 24th | Repository and presentation links. Demonstrate detection, investigation and a justified diagnosis. |
| Level 2 | 25–29 Dec 2026, closes 11:59 pm on the 29th | Qualifiers submit both levels, including proposed remediation, impact, risks, validation, rollback and a human decision. Prepare a live demo. |
| Onsite finals | 5 Jan 2027 at IIT Madras | The finals problem statement is released at the venue. Keep the input adapter replaceable. |

The listing uses “Final Stage” for Level 2 and lists a separate onsite round. The venue announcement applies to that round. The hidden-case schedule is unspecified. [Stages and timelines](https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058) · [Registration deadline](https://api.unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058)

Across the event, prepare a one-command setup with README, machine-readable JSON and a readable engineer report, a design document of at most four pages, per-incident reasoning traces, a live demo and a usage declaration. Include model versions, prompts, seeds, configuration, tool and token totals, external services and dependency attribution. Preserve build history and observe the event build window and licensing rules. Keep all investigated systems read-only, mask sensitive data, treat evidence as untrusted, and stop at human review even when the proposal is approved. [Deliverables and rules](https://api.unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058)

## Rehearsal scenario

This example comes from [our synthetic fixture](../incidents/shipment-delay), using our own field names. Imagine the judge starts with just this symptom.

```json
{"timestamp":"2026-12-01T10:10:00Z","component":"shipments","category":"freshness","status":"firing","delay_minutes":48}
```

A good investigation would proceed as follows.

1. Find the freshness policy and independent observations. The [local policy](../org_context.yaml) allows 30 minutes. The [metric](../incidents/shipment-delay/metrics.json) shows 48 minutes at 10:09 UTC. The delay exceeds the limit by 18 minutes. Explain the affected dashboard and severity using retrieved context.
2. Find the dependency from shipments to normalize. Our [fixture alert](../incidents/shipment-delay/alert.json) supplies this link. The example above deliberately omits it. A real adapter may have to retrieve a DAG, table lineage or SQL to recover the edge.
3. Compare the [last successful run with the failed run](../incidents/shipment-delay/run_history.json). The 09:00 run used an integer parcel identifier. The 10:00 failed run received a string. Check the [09:40 change](../incidents/shipment-delay/change_history.json) and the [10:00:01 consumer error](../incidents/shipment-delay/logs/events.json). Check competing explanations such as a source-quality shift or permissions change.
4. Report the chain from incompatible field type through failed normalization to delayed shipments. Link each claim to the retrieved records. If the link or run evidence cannot be established, report the observed delay, missing checks and uncertainty. An alert alone cannot prove a schema regression.
5. For Level 2, propose a backward-compatible field migration. Identify consumers at risk, test both input versions and freshness recovery, explain how the engineer could restore the prior contract, and stop for review.

## Input paths worth preparing

These are engineering priorities based on the brief and current code. None is a promised organizer format.

| Possible handoff | How LOCUS should respond |
| --- | --- |
| One signal plus a mounted evidence directory | Resolve the affected resource and time window, find relevant records and preserve source paths. This is the quickest end-to-end path to rehearse. |
| Single JSON export with nested alert, runs and logs | Identify known containers, normalize each record type and preserve original JSON pointers. Never silently treat the entire export as one alert. |
| Case ID or event plus read-only tools | Resolve the ID to an alert, then use scoped read methods. Add a provider when the organizer specifies authentication, request and pagination rules. Keep an offline fixture for rehearsal. |
| Ticket, text log or sparse alert only | Extract candidate observations with quoted source locations. Separate an unsupported input from an investigated case with incomplete evidence. Flag missing scope, status or time. |
| Multiple alerts, duplicates or irrelevant events | Use an explicit trigger when supplied. Otherwise group by dependency and time, deduplicate, and report independent groups separately. Preserve all group outcomes in batch mode. |

## Historical baseline before the Ollama migration

The following table and gaps describe the original implementation. The live probe now requires Ollama and checks the new behavior. See [current intake](BUNDLE.md).

The [bundle layout](BUNDLE.md) is our design choice. The [browser](../ui/templates/intake.js) supports pasted JSON, a single JSON upload and a folder. A single ordinary JSON file can be renamed automatically. [Server intake](../ui/intake.py) expects specific folder paths and limits uploads to 64 files and 10 MiB of content. Raw ZIP and CSV imports are outside that flow. [Connector mapping](../connectors/mapping.yaml) handles source paths, while the UI validates its own allowlist first. Changing the YAML alone cannot accommodate a new browser format or field semantics.

[Session](../core/graph.py) constructs a FileBundle directly and initially reads alerts, metrics, run history, changes, logs and commits. Configuration and repository snapshots can be read through the connector, but arbitrary snapshots are not automatically compared as run fields. [Live integrations](DESIGN.md) are extension points. A real endpoint integration needs a provider selection mechanism and tested read methods.

### Fourteen offline checks

From the repository root run `uv run python -m tools.probe_incident_inputs`. The [probe](../tools/probe_incident_inputs.py) uses temporary inputs and separate output directories, the previous offline simulator and one synthetic case. These are observations of the investigation engine as of 22 December. They do not measure hidden-case accuracy, browser behavior or Ollama quality. Scores measure rule support, not probabilities.

| Variation | Observed result | Interpretation |
| --- | --- | --- |
| Full baseline | Contract regression at normalize, 0.84 | Reference case |
| Alert in a top-level array | Same, 0.84 | Single-element arrays work |
| Different service names | Contract regression at transform_orders, 0.84 | Consistent renaming preserved diagnosis |
| Remove category from error log | Found normalize, cause unresolved, 0.35 | Schema diff and change still present, classification too dependent on labels |
| Move change to 10:05 after failure | Cause unresolved, 0.27 | Correctly withheld the unsupported causal claim |
| Firing alert alone | Marked real, cause unresolved, 0.12 | Needs independent confirmation |
| Resolved alert alone | Marked false, cause unresolved, 0.12 | Resolution alone cannot establish whether an earlier failure was real |
| Wrap alert in an alerts object | Marked real, component unknown, 0.12 | Unrecognized envelope silently accepted |
| Alternative time, state, dependency and category keys | Found shipments, cause unresolved, 0.12 | Field mapping lost supporting context |
| Remove upstream edge | Found shipments, cause unresolved, 0.12 | Failed to connect the upstream evidence |
| Description alone | Marked real, component unknown, 0.12 | Missing status can count as a real signal |
| Rename folder's alert file | Rejected, missing alert source | Default directory contract requires the configured path |
| Logs directory alone | Rejected, missing alert source | Needs a trigger extraction step if logs are supplied alone |
| Healthy unrelated alert first | Marked false for unrelated service, 0.12 | Real second incident skipped |

[Correlation](../core/correlate.py) starts with the first alert's connected group. An unrecognized status can count as real when no explicit false-alarm flag exists. [Playbook selection](../core/playbooks.py) uses a small set of structured signal fields. Changing the model alone cannot restore discarded relationships or guarantee that the right playbook becomes a candidate. The [existing scorecard](../eval/results/scorecard.md) covers a different synthetic suite.

## Build order before Level 1

1. **Normalize and validate input once for both UI and CLI.** Resolve the trigger, component, UTC time, status and available sources. Retain masked source paths and row or JSON pointers. Flag unsupported shapes before diagnosis. Do not let uploaded files set trusted mappings. Pass when the same records under equivalent wrappers and aliases give equivalent findings.
2. **Recover relationships and use evidence without class labels.** Derive links from explicit DAG edges, SQL, run IDs and trace IDs. Use time proximity to narrow candidates. Require independent evidence for causation. Let observed schema differences and relevant changes nominate hypotheses, then verify them against errors and timing. Retest the unlabelled log and the later change together.
3. **Separate detection from root-cause certainty.** Distinguish a verified incident, a false alarm, a recovered incident and insufficient information. Preserve the required real/false decision when evidence supports it. Handle independent groups so input order never hides a failure. Show missing evidence and the next read that would resolve uncertainty.
4. **Rehearse actual inference and submission.** Run a fresh, previously unseen case with a tested model. Display the actual provider and any fallback. Verify Ollama usage in the report. The home page replay is a walkthrough. Show a fresh run, evidence references, competing explanations, severity, confidence, usage totals and the saved report. Test a cold startup and prepare a degraded-mode demo if the model is unavailable.
5. **Keep live access replaceable.** Inject a read-only connector behind the existing gateway and test it on recorded samples. Prioritize a specific external connector as soon as the organizers supply a contract. Avoid spending the remaining Level 1 time guessing cloud credentials or building every integration.

### Blind rehearsal checklist

Have a teammate prepare cases without showing the developer the answer. Keep expected labels outside the evidence directory. The failure families come from the [organizer brief](https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058). The checks below are suggested tests.

| Failure family | What to distinguish |
| --- | --- |
| Pipeline | Scheduler missed a run versus an upstream task failure |
| Schema or data contract | Incompatible field type versus a harmless added column |
| SQL or transformation | Changed query behavior versus malformed input |
| GCP | Service degradation versus local configuration drift |
| Access or connectivity | Permission denial versus timeout or name-resolution failure |
| Infrastructure or configuration | Resource exhaustion versus a changed runtime setting |
| API or dependency | Quota response versus upstream outage |
| Source data quality | Null spike, duplicates or volume change versus stale ingestion |
| Framework or application | Regression in a deployed revision versus a data-dependent exception |
| Unfamiliar domain | Generic checks, bounded uncertainty and specific missing evidence |

Include a false alarm, a recovered run, an irrelevant recent deployment, out-of-order records, conflicting evidence, a secret canary and an instruction hidden in a log. Evaluate detection, first affected component, causal accuracy or justified abstention, citation validity, sensitive-data exposure, attempted writes and elapsed time separately. These are internal checks. No official scoring weights were found.

## Clarification to request in the organizer channel

> For Level 1, should teams demonstrate self-generated incidents, or will you supply a common sample? For hidden cases, what starts the run and how will we access logs, metrics, run history, lineage and changes? Could you share one redacted example, the expected command or API and output format, and any time, model or network restrictions?

The [listing](https://unstop.com/hackathons/shaastra-fedex-hackathon-2027-iit-madras-1866058) points teams to its WhatsApp group for updates. This analysis covers public instructions and the local repository. Private participant updates remain unverified.
