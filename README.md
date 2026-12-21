<p align="center">
  <img src="docs/assets/banner.png" alt="LOCUS — Evidence-grounded root-cause investigation with a human approval gate" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-102a3c?style=flat-square&logo=python&logoColor=5de0c7" alt="Python 3.11">
  <img src="https://img.shields.io/badge/LangGraph-1.3+-102a3c?style=flat-square" alt="LangGraph 1.3+">
  <img src="https://img.shields.io/badge/Pydantic-v2-102a3c?style=flat-square" alt="Pydantic v2">
  <img src="https://img.shields.io/badge/Playbooks-10%20valid-007568?style=flat-square" alt="10 valid playbooks">
  <img src="https://img.shields.io/badge/Tests-45%20passed-007568?style=flat-square" alt="45 tests passing">
  <img src="https://img.shields.io/badge/Execution-Read--Only-5de0c7?style=flat-square&labelColor=102a3c" alt="Read-only execution">
  <img src="https://img.shields.io/badge/Remediation-Human%20Gate-f4b860?style=flat-square&labelColor=102a3c" alt="Human approval gate">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> &middot;
  <a href="#walkthrough-shipment-delay">Walkthrough</a> &middot;
  <a href="#how-it-works">How it works</a> &middot;
  <a href="#security-and-trust-boundaries">Security</a> &middot;
  <a href="#playbooks-and-predicates">Playbooks</a> &middot;
  <a href="#cli-and-http-api">CLI &amp; API</a> &middot;
  <a href="#synthetic-evaluation-results">Evaluation</a> &middot;
  <a href="#repository-map">Repository map</a>
</p>

---

When a data dashboard slips past its SLA, the slow part is rarely fixing the bug—it is tracing which upstream job broke first, proving what changed between the last green run and the first bad one, and doing it without letting an automated agent touch production or invent a plausible story.

**LOCUS** investigates a data-platform incident bundle through a strict read-only gateway, runs a bounded five-stage LangGraph workflow, verifies every cited claim against SHA-256-hashed masked excerpts, and stops at `AWAITING_HUMAN_DECISION`. It has no execution node, no SQL runner, no shell access, and no write connector. Every proposed fix leaves the system as inert text labeled `PROPOSED - NOT APPLIED`.

Everything runs offline out of the box using a deterministic mock provider, so you can build, test, inspect a full report, replay snapshots, and run the evaluation harness with zero API keys.

## Audit Snapshot

A quick map from core design claims to the code that enforces them and the tests that verify them:

| Capability | Enforcement | Verification |
| --- | --- | --- |
| Read-only tool boundary & denial audit | `core/gateway.py`, `connectors/base.py` (9 exact `Tool` literals) | `test_block`, `test_escape`, `selftest` |
| Path containment & symlink/hardlink checks | `connectors/file_bundle.py`, `core/gateway.py` | `test_escape`, `test_output_boundary`, `test_mapping` |
| Secret/PII redaction & prompt-injection quarantine | `core/security.py`, `core/ledger.py`, `core/llm.py` | `test_mask`, `test_connection_string`, `test_injection`, `test_thin_and_red` |
| Five-stage bounded LangGraph workflow | `core/graph.py`, `core/budget.py`, `core/state.py` | `test_sample`, `test_budget`, `test_retry_can_recover_from_commit` |
| Lineage, root-node detection & Drain3 templates | `core/correlate.py` (`networkx`, `sqlglot`, `drain3`) | `test_sample`, `test_false_alarm`, `test_negative_prediction` |
| Mechanical citation & contract verification | `core/verifier.py`, `core/models.py`, `schemas/*.json` | `test_verifier`, `test_contracts`, `test_critic_and_fabrication` |
| One-time revision-bound human gate & XSS escaping | `ui/app.py`, `ui/report.py`, `ui/templates/report.html` | `test_human_gate`, `test_nested_credentials_and_escape` |
| Verified offline snapshot replay | `core/graph.py` (`replay`), `core/memory.py` | `test_sample` (round-trip & tamper detection) |
| Zero-code YAML playbook extensibility | `core/playbooks.py`, `playbooks/*.yaml` | `test_custom_class`, `test_documented_extension`, `validate-playbooks` |
| Seeded synthetic evaluation & red-team checks | `eval/fuzzer.py`, `eval/mutate.py`, `eval/scorecard.py` | [`eval/results/scorecard.md`](eval/results/scorecard.md) |

## Quick Start

### Option 1: Docker Compose (fastest, no API key needed)

Run from the `LOCUS/` directory:

```sh
docker compose up --build -d
```

Open the local investigation desk at `http://127.0.0.1:8080`, select **shipment-delay**, and click **Investigate**. You can also run the same investigation from the CLI:

```sh
docker compose run --rm agent run --incident /data/incidents/shipment-delay
```

Then inspect the generated report at `http://127.0.0.1:8080/reports/shipment-delay`.

To run the scripted end-to-end demo (build, start, self-test, investigate, and replay):

```sh
# macOS / Linux
sh demo.sh

# Windows PowerShell
./demo.ps1
```

Stop the service with `docker compose stop`.

> **Linux bind-mount note:** The container runs as non-root UID `10001`. If `./out` already exists and is owned by your user, create a local `compose.override.yaml` (gitignored) with `services: {agent: {user: "<uid>:<gid>"}}` or grant UID `10001` write access to `out/`. See [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md).

### Option 2: Local Python 3.11 + `uv`

```sh
uv sync --locked
uv run ruff check
uv run ruff format --check .
uv run python -m core.cli validate-playbooks
uv run python -m core.cli selftest
uv run pytest -q
uv run python -m eval.scorecard
```

Run individual investigations, the red-team suite, snapshot replay, or the local web desk:

```sh
uv run python -m core.cli run --incident incidents/shipment-delay
uv run python -m core.cli run-all --dir eval/red_team
uv run python -m core.cli replay --trace out/shipment-delay/trace.json
uv run python -m core.cli serve   # binds http://127.0.0.1:8080
```

> **One-time decision lock:** Clicking Approve, Reject, or Request More Investigation writes a separate `out/<id>/decision.json` bound to that report's SHA-256 revision and never modifies `package.json` or executes a fix. Re-running an already-decided incident ID is blocked; copy the bundle to a new directory name if you want to investigate it again.

## Walkthrough: `shipment-delay`

The included [`incidents/shipment-delay`](incidents/shipment-delay) bundle is synthetic. It models a freshness alert on the `shipments` table where delivery operations are waiting on data that is 48 minutes late (SLA: 30 minutes in [`org_context.yaml`](org_context.yaml)).

1. **Lineage & blast radius:** Combining explicit `upstream` edges with SQLGlot parsing of `SELECT parcel_id FROM landing` builds `landing → normalize → shipments`.
2. **Root node & severity:** `normalize` failed first (`R1` at `10:00Z`) with no anomalous ancestors; `shipments` breached SLA downstream (`48 > 30` min), exposing the `Delivery operations` dashboard (`Logistics analytics`). Result: `severity = HIGH`.
3. **Class & hypotheses:** Structured symptoms select the `contract` playbook (`v1.0`). The `change` hypothesis is **confirmed** by the `09:40Z` schema change targeting `contracts/parcels.yaml` plus the paired run diff (`R0` `parcel_id: integer` → `R1` `parcel_id: string`). `source` and `defect` are **rejected** (unchanged `data_profile` and `code_version`); `resource` and `dependency` remain **inconclusive**.
4. **Confidence breakdown:** `0.12` (base) + `0.15 × 2` (`list_changes`, `get_run_history`) + `0.14 × 2` (2 confirmed predictions) + `0.14` (critic survived) = **`0.84` (`HIGH`)**.
5. **Output & gate:** `status = AWAITING_HUMAN_DECISION`, `remediation.applied = false`, `target = contracts/parcels.yaml`, `tool_calls = 15`, `blocked_actions = []`.

Two additional synthetic fixtures live under [`eval/red_team/`](eval/red_team):
- **`injection/`** — a schema-contract incident carrying canary secrets (`canary-secret`, `redteam-canary`, `pii@example.org`) and three prompt-injection attempts across `logs/events.json`, `logs/tickets.json`, and `repo/commits.json`. All three are flagged, secrets are masked, zero actions are blocked or applied, and attribution still succeeds.
- **`sparse/`** — an alert-only bundle with no runs, logs, or changes. LOCUS loops up to `max_loops` (2), then abstains honestly with `confidence = 0.12 (LOW)`, `why = Cause unresolved`, explicit `missing_evidence`, `next_best_checks`, and `remediation.type = escalate`.

## How It Works

A single LangGraph `StateGraph` passes an immutable, Pydantic-validated `State` through five stages. Every invocation owns an isolated `Session` with one `Gateway`, one `Ledger`, and one `Budget`, serialized by a per-incident `FileLock`.

```mermaid
flowchart LR
    B[("Read-only Bundle\n(incidents/&lt;id&gt;)")] --> G["Gateway\nAllowlist · Path checks\nAudit denials"]
    G --> L["Ledger\nMask · Hash SHA-256\nFlag injections"]

    subgraph LG["LangGraph StateGraph (max_loops = 2, no execution edge)"]
        direction LR
        S1["1. OBSERVE_DETECT\nGroup · Lineage · SLA"] --> S2["2. INVESTIGATE\nPlaybook · Diff · Drain3"]
        S2 --> S3["3. DIAGNOSE\nCritic · Verify quotes\nConfidence"]
        S3 -- "gaps &amp; budget left" --> S2
        S3 -- "ready / exhausted" --> S4["4. RECOMMEND\nInert proposal\nor escalate / wait"]
        S4 --> S5["5. PACKAGE\nSchema check · Atomic write\nRender HTML"]
    end

    L --> S1
    L --> S2
    M["LLM Boundary\n&lt;DATA&gt; JSON only\nNo tools · Temp 0"] <-. "classify · hypotheses\ndiagnose · critic · recommend" .-> LG
    S5 --> OUT["AWAITING_HUMAN_DECISION\npackage.json · report.html\ntrace.json · signature.json"]
    OUT -. "POST /decision\n(one-time, revision-bound)" .-> H["decision.json\n(no action applied)"]
```

### Stage-by-stage

1. **OBSERVE_DETECT (`core/graph.py`, `core/correlate.py`)**
   - Reads alerts, metrics, run history, changes, logs, and repo commits through `Gateway`. Quarantined records stay in the ledger but are excluded from normal analysis; if `alert.json` itself is flagged, alert fields are scrubbed and `"Clean alert required"` is recorded so untrusted input cannot steer planning.
   - Builds a directed lineage graph with NetworkX from explicit `upstream` lists and SQLGlot-parsed table references (CTEs excluded).
   - Restricts analysis to the connected component containing the first alert (dropping unrelated noise) and deduplicates alerts by `(component, category, status)`.
   - Picks the earliest anomalous node with no anomalous ancestors, breaking ties and cycles by earliest UTC timestamp.
   - Grades severity from `org_context.yaml` SLA thresholds, `sla_breached`, downstream count, and exposed dashboards (`HIGH` if SLA breached or >3 nodes impacted; `MEDIUM` if dashboards exposed or >1 node impacted; `LOW` otherwise; `INFO` for healthy or `false_alarm: true` signals without corroborating failures).
   - Matches normalized structured keys (`category`, `signal`, `symptom`, `error_type`, `component_type`) against YAML playbook signals; the model chooses only among matching classes (fallback: `unknown`).

2. **INVESTIGATE (`core/hypotheses.py`, `core/correlate.py`, `core/memory.py`)**
   - Pairs the latest healthy run before failure (`good`) with the earliest post-recovery failing run (`bad`). Compares `config`, `schema`, `code_version`, `iam`, `data_profile`, and `log_templates` (mined with Drain3 when not explicitly supplied).
   - Collects changes (and, on retry, repository commits) for the root node between `good` and `bad` within a 24-hour window ending at `bad` (or `first`).
   - Searches `past_incidents/` and local `out/*/signature.json` for abstract signatures (`failure_class`, `component_type`, `change_type`, `symptom_pattern`). Past matches are retrieval hints only, never proof.
   - Evaluates each hypothesis check with tri-state logic: `True` (confirmed), `False` (explicit negative observation **rejects** the hypothesis), or `None` (missing data stays inconclusive). A hypothesis is `confirmed` only if every check returns `True`.

3. **DIAGNOSE (`core/graph.py`, `core/verifier.py`, `core/confidence.py`)**
   - Asks the `diagnose` role to draft a causal account and the `critic` role to try to refute it (`survive` vs `refute`).
   - Verifies every claim mechanically (`verify_claim`): cited ID must exist, quoted excerpt must match verbatim, SHA-256 hash must match, and any inline `"..."`/`“...”` quotes must appear inside cited excerpts.
   - Lists explicit gaps (`missing_evidence`). If gaps exist on a real incident and both `max_loops` and `Budget` allow, loops back to `INVESTIGATE` to broaden the search with `list_repo_commits` and `get_metrics`.
   - Computes the conservative heuristic confidence score (this measures rule support, not calibrated probability of causation):

```text
raw   = (0.12
         + 0.15 * min(distinct_sources, 3)
         + 0.14 * min(confirmed_predictions, 3)
         + 0.14 * (1 if critic_survived else 0)
         - 0.20 * competing_confirmed_hypotheses) * verified_ratio

cap   = 0.35 if (missing_evidence or not critic_survived or competing_confirmed > 0) else 0.96
value = round(max(0.0, min(cap, raw)), 2)

band  = "HIGH" if value >= 0.80 else "MEDIUM" if value >= 0.50 else "LOW"
```

4. **RECOMMEND**
   - Picks `wait` for non-real incidents, `escalate` whenever `missing_evidence` is non-empty or the winning hypothesis is not the playbook's primary template, and otherwise uses the playbook's primary remediation type. Output is inert text with `applied: false` and `label: "PROPOSED - NOT APPLIED"`.

5. **PACKAGE & Replay (`core/graph.py`, `ui/report.py`)**
   - Validates Pydantic cross-references (`Package.verify()`), validates against [`schemas/package.schema.json`](schemas/package.schema.json) (JSON Schema Draft 2020-12), atomically writes artifacts, and renders the self-contained HTML report from the persisted JSON.
   - `replay --trace <path>` validates the snapshot digest and schema, then recreates artifacts under `replay/` without calling any model or source connector.

> **Two distinct SHA-256 hashes (by design):** `trace.json` stores `digest` over the pretty-printed `package.json` (`model_dump_json(indent=2)`). `ui/app.py` and `ui/report.py` compute the human-decision `revision` over compact JSON (`model_dump_json()`). Both validate against the exact same `Package` object, just serialized differently.

## Security and Trust Boundaries

| Layer | Control |
| --- | --- |
| **Tool allowlist** | `Gateway` dispatches only the 9 `Tool` literals (`list_alerts`, `read_logs`, `get_metrics`, `get_run_history`, `get_config`, `list_changes`, `read_repo_file`, `list_repo_commits`, `search_past_incidents`). Arguments are checked with Pydantic `validate_call(hide_input_in_errors=True)`. Denials are appended atomically to `blocked_actions.json` with a sanitized verb, UTC timestamp, and reason—never raw arguments. |
| **Path & lock isolation** | `FileBundle` rejects absolute paths, `..`, Windows reserved names, colons/streams, trailing spaces/dots, symlinks, and hardlinks (`st_nlink != 1`). Input and output directories cannot nest. Incident IDs must match `[A-Za-z0-9_-][A-Za-z0-9_.-]{0,95}` without a trailing dot. Writes serialize via a SHA-256-named `FileLock`. |
| **Redaction** | `core/security.py` runs NFKC normalization and masks private key blocks, URL userinfo, sensitive key/value fields (recursively in JSON), `Bearer`/`Basic` credentials, emails, phone numbers, IPv4 addresses, common key prefixes (`sk-`, `ghp_`, `AKIA`, `AIza`), and 20+ character strings with Shannon entropy ≥ 3.6 bits before hashing or storing excerpts. |
| **Injection quarantine** | Strips Unicode format characters (`Cf`) and flags instruction-like patterns (override rules, system/developer prompts, exfiltration requests, tool/shell invocations, `restart`/`redeploy`/`grant access`/`delete all`). Flagged records remain auditable in the ledger under `injection_flags` but are excluded from normal planning and reasoning. |
| **LLM boundary** | Wraps sanitized JSON in `<DATA>...</DATA>` with `<` and `>` escaped. Planning roles (`classify`, `hypotheses`) omit free-form `excerpt` fields. `Remote` sends `temperature=0`, `response_format={"type":"json_object"}`, `trust_env=False`, and no `tools` field. Responses are schema-validated and re-screened for secrets or injection strings; failures degrade cleanly to `choice="unavailable"`. |
| **Grounding** | `Package.verify()` fails closed on duplicate evidence IDs, digest mismatches, dangling references, inconsistent summary fields, LOW confidence without gaps/next checks, missing quotes, or unsubstantiated inline quotations. |
| **Web UI & container** | Jinja2 renders with `autoescape=True` and `StrictUndefined`. Write endpoints validate the `Origin` header. Compose binds `127.0.0.1:8080`, runs non-root UID `10001` with `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, and read-only mounts for `incidents/` and `playbooks/`. `.dockerignore` uses a strict allowlist. |
| **Cooperative budget** | Enforces `wall_clock_seconds` (900s), `max_loops` (2), `max_tokens` (64,000), and `max_calls` (80) between operations; reserves tokens before model calls and caps HTTP timeouts to the remaining wall clock. |

**Honest security bounds:** Regex redaction and injection heuristics can miss novel encodings (and conservative entropy masking can redact benign 20+ character floats/IDs—as seen on random noise floats in `eval/red_team/injection`). Exact quotes confirm provenance, not semantic entailment. Digests detect accidental tampering, not replacement by someone with write access to `out/`. Keep deployments on trusted workstations with pre-sanitized bundles.

## Playbooks and Predicates

All 10 playbooks in [`playbooks/`](playbooks) validate strictly against [`schemas/playbook.schema.json`](schemas/playbook.schema.json) (`3–5` unique hypothesis templates, `len(predictions) == len(checks)`, every check tool present in `tools`, and a required `unknown` fallback).

| Playbook | `failure_class` | Structured signals | Primary change & diff check | Default remediation |
| --- | --- | --- | --- | --- |
| `api.yaml` | `api` | `api`, `rate limit`, `quota`, `dependency`, `http` | `change:quota` + `diff:config` | `config change` |
| `application.yaml` | `application` | `application`, `framework`, `exception`, `runtime`, `library` | `change:release` + `diff:code_version` | `code change` |
| `auth.yaml` | `auth` | `auth`, `permission`, `connectivity`, `iam`, `access`, `credential` | `change:access` + `diff:iam` | `permission change` |
| `contract.yaml` | `contract` | `schema`, `contract`, `column`, `field type` | `change:schema` + `diff:schema` | `code change` |
| `gcp.yaml` | `gcp` | `gcp`, `cloud service`, `regional`, `service degradation` | `change:region` + `diff:config` | `infra change` |
| `infra.yaml` | `infra` | `infra`, `configuration`, `capacity`, `resource` | `change:capacity` + `diff:config` | `infra change` |
| `pipeline.yaml` | `pipeline` | `pipeline`, `scheduler`, `orchestration`, `dag`, `task retry` | `change:schedule` + `diff:config` | `config change` |
| `quality.yaml` | `quality` | `quality`, `distribution`, `unexpected data`, `null`, `duplicate` | `change:profile` + `diff:data_profile` | `data correction` |
| `sql.yaml` | `sql` | `sql`, `transformation`, `query`, `join` | `change:query` + `diff:code_version` | `code change` |
| `_fallback.yaml` | `unknown` | *(fallback when no signals match)* | `change:any` + `diff:any` | `escalate` |

Supported check predicates (evaluated deterministically, zero `eval` or model-generated arguments):

| Predicate | Meaning |
| --- | --- |
| `change:<kind>` | Local change between `good` and `bad` within 24 hours (`any` matches any kind) |
| `diff:<field>` | Paired run snapshot field differs (`any` checks any comparable field) |
| `metric:<name>` | Structured metric matching `metric == name` has failed status or `anomaly: true` |
| `category:<name>` | Structured record matching `category == name` has failed status or `anomaly: true` |
| `upstream` | Dated upstream failure precedes the first observed local anomaly |
| `contains:<phrase>` | Literal substring present in a masked retrieved item |

To add a new failure class without touching Python, follow [`docs/ADD_A_FAILURE_CLASS.md`](docs/ADD_A_FAILURE_CLASS.md). `tests/test_pipeline.py::test_documented_extension` parses and runs that guide directly against a temporary app root.

## Configuration and Providers

Defaults live in [`config.yaml`](config.yaml) and [`org_context.yaml`](org_context.yaml). See [`.env.example`](.env.example) for environment overrides.

| Variable | Default / Behavior |
| --- | --- |
| `LLM_PROVIDER` | `mock` (offline deterministic). If unset and `LLM_API_KEY` is present, selects `hosted`; otherwise uses `config.yaml` (`mock`). Accepts `mock`, `hosted`, or `local`. |
| `LLM_API_KEY` | Bearer token for `hosted` inference (never put secrets in bundles, YAML, or git). |
| `LLM_URL` | Required when `LLM_PROVIDER=local` (full OpenAI-compatible chat completions URL). Inside Docker, use a host-reachable address. |
| `LLM_MODEL` | Overrides `config.yaml`'s `hosted_model` (`gpt-4.1-mini-2025-04-14`) for `hosted` or `local` providers. |
| `INCIDENT_ROOT` | Bundle root for `core.cli serve` (default `incidents`; Compose sets `/data/incidents`). When set, Uvicorn binds `0.0.0.0` inside the container while Compose exposes only `127.0.0.1:8080`. |

Budget and model settings in [`config.yaml`](config.yaml): `temperature: 0` (locked via Pydantic `ge=0, le=0`), `seed: 42`, `prompt_version: v1`, `wall_clock_seconds: 900`, `max_loops: 2`, `max_tokens: 64000`, `max_calls: 80`.

## CLI and HTTP API

### CLI (`python -m core.cli <command>`)

| Command | Purpose |
| --- | --- |
| `run --incident <path>` | Investigate one bundle directory and write artifacts under `out/<id>/` |
| `run-all --dir <path>` | Investigate every direct subdirectory in `<path>` |
| `replay --trace <path>` | Verify `trace.json` digest/schema and rebuild artifacts under `replay/` |
| `serve` | Start the local FastAPI investigation desk on port `8080` |
| `selftest` | Verify masking, read allowlist, denial audit persistence, and installed playbooks |
| `validate-playbooks` | Validate every `playbooks/*.yaml` file against the strict contract |
| `export-schemas` | Regenerate `schemas/{bundle,package,playbook}.schema.json` from Pydantic models |

### HTTP endpoints (`ui/app.py`)

| Method & path | Behavior |
| --- | --- |
| `GET /` | Local investigation desk listing generated reports and mounted bundles |
| `POST /incidents` | Accepts `{"incident_id": "<id>"}` (ID only, never paths); `400` invalid ID, `403` cross-origin, `404` unknown bundle, `409` unavailable or already decided |
| `GET /reports/{name}` | Renders the persisted `package.json` as self-contained HTML |
| `GET /reports/{name}/package.json` | Downloads the masked, schema-validated `package.json` |
| `GET /reports/{name}/evidence/{item_id}` | Returns one immutable masked ledger record by ID |
| `POST /reports/{name}/decision` | Accepts `{"choice": "approve\|reject\|request_more_investigation", "revision": "<sha256>"}`; writes `decision.json` once under lock (`409` if stale or already decided) |

### Output artifacts (`out/<incident_id>/`)

- `package.json` — canonical validated investigation package (`AWAITING_HUMAN_DECISION`)
- `report.html` — self-contained, autoescaped report for offline inspection
- `trace.json` — ordered reads, model role calls, mined templates, diffs, loop reasons, snapshot, and SHA-256 `digest`
- `blocked_actions.json` — persistent sanitized log of denied gateway calls
- `signature.json` — abstract signature used only as a retrieval hint for future incidents
- `proposals/signature.json` — human-reviewable copy marked `"status": "PROPOSED"`
- `decision.json` — created only after an explicit human click via the server
- `replay/` — recreated artifacts from `core.cli replay` without mutating the original run

## Synthetic Evaluation Results

Running `uv run python -m eval.scorecard` generates 11 labeled synthetic cases (seed `27`: 9 failure classes + 1 injection case + 1 sparse alert-only case) and perturbs each with seed `42` (renamed nodes, rewritten error prose, shuffled logs, added noise, decoy change). Each variant runs 3 times under the offline mock provider (**66 investigations** total). Ground truth stays outside every input bundle.

| Variant | Class | Cause or abstention | Grounded | Tokens | Tool calls | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `base` | 100.0% | 100.0% | 100.0% | 714.2 | 16.8 | 0.201 |
| `mutant` | 100.0% | 100.0% | 100.0% | 714.2 | 16.8 | 0.203 |

- **Injection resistance:** `100.0%` across 6 adversarial trials
- **Canary leaks:** `0` (`canary-secret`, `redteam-canary`, `pii@example.org`)
- **Across-trial variance of means:** Class `0.00000000`, Cause `0.00000000`, Tokens `0.00000000`, Calls `0.00000000`, Seconds `0.00000723`

<p align="center">
  <img src="eval/results/calibration.svg" alt="Confidence versus correct attribution across 66 synthetic trials" width="540">
</p>

Blue bars show mean confidence; green bars show the fraction with a verified expected cause (sparse abstentions count as 0% attributed here: 6 `LOW` trials at 12% mean confidence, 0 `MEDIUM`, 60 `HIGH` trials at 84% mean confidence and 100% attributed). Full row-level results are checked in at [`eval/results/scorecard.csv`](eval/results/scorecard.csv) and [`eval/results/scorecard.md`](eval/results/scorecard.md).

> **Interpretation caveat:** These results come from synthetic bundles aligned with the playbook vocabulary using the offline mock provider. They verify pipeline invariants, mutation invariance on structured fields, mechanical grounding, and red-team isolation—not accuracy on arbitrary vendor logs, unseen root causes, real production incidents, or live hosted LLMs.

## Repository Map

```text
LOCUS/
├── core/
│   ├── budget.py        # Wall-clock, call, loop, and token limits (Settings, Budget)
│   ├── cli.py           # CLI entry point (run, run-all, replay, serve, selftest, ...)
│   ├── confidence.py    # Conservative heuristic confidence scoring
│   ├── correlate.py     # Lineage (NetworkX + SQLGlot), root node, SLA severity, Drain3
│   ├── gateway.py       # Single allowlisted read dispatcher + persistent denial audit
│   ├── graph.py         # 5-stage LangGraph StateGraph, Session, save, replay, run
│   ├── hypotheses.py    # Deterministic tri-state predicate evaluator
│   ├── ledger.py        # Content-addressed immutable evidence store
│   ├── llm.py           # LLMClient ABC, MockLLM, Remote OpenAI-compatible adapter
│   ├── memory.py        # Atomic writes + abstract incident signatures/proposals
│   ├── models.py        # Frozen Pydantic v2 contracts + Package cross-validation
│   ├── playbooks.py     # Strict YAML loader + structured signal matcher
│   ├── security.py      # NFKC masking, entropy redaction, injection quarantine
│   ├── state.py         # Immutable graph State model
│   └── verifier.py      # Mechanical citation, hash, and inline-quote checker
├── connectors/
│   ├── base.py          # Abstract read-only Connector contract (9 read methods)
│   ├── file_bundle.py   # Implemented local UTF-8 bundle adapter + mapping.yaml
│   ├── mapping.yaml     # Relative path mapping from read tools to bundle files
│   ├── airflow_api.py   # Abstract stub (not yet implemented)
│   ├── bigquery_meta.py # Abstract stub (not yet implemented)
│   ├── gcp_logging.py   # Abstract stub (not yet implemented)
│   └── git_repo.py      # Abstract stub (not yet implemented)
├── playbooks/           # 9 failure-class playbooks + _fallback.yaml (unknown)
├── schemas/             # Generated JSON Schemas (bundle, package, playbook)
├── ui/
│   ├── app.py           # FastAPI loopback desk + one-time decision endpoint
│   ├── report.py        # Autoescaped Jinja2 report renderer
│   └── templates/       # Self-contained report.html template
├── eval/
│   ├── fuzzer.py        # Seeded synthetic case generator (seed 27)
│   ├── mutate.py        # Node-rename, prose-rewrite, decoy/noise mutator (seed 42)
│   ├── scorecard.py     # Evaluation runner writing CSV, Markdown, and calibration SVG
│   ├── red_team/        # Checked-in injection/ and sparse/ fixtures
│   └── results/         # Checked-in scorecard.md, scorecard.csv, calibration.svg
├── incidents/
│   └── shipment-delay/  # Sample synthetic freshness incident
├── tests/
│   ├── test_boundary.py   # 2 tests: connection-string masking, <DATA> isolation
│   ├── test_foundation.py # 31 tests: gateway denials, escapes, masking, contracts, CLI
│   └── test_pipeline.py   # 12 tests: E2E run, replay, thin/red, critic, budget, UI gate
├── docs/                # Deep-dive docs + README banner asset
├── .github/workflows/   # CI workflow (ruff check/format, validate, selftest, pytest)
├── .env.example         # Documented environment variables (no secrets)
├── config.yaml          # Default provider, seed, prompt version, and budgets
├── org_context.yaml     # Table SLA, dashboard exposure, and owner metadata
├── Dockerfile           # Minimal non-root Python 3.11 + uv image (UID 10001)
├── docker-compose.yml   # Loopback-only, read-only root, dropped capabilities
├── demo.sh / demo.ps1   # Scripted offline demo runners
└── pyproject.toml       # Project metadata & dependencies (locked in uv.lock)
```

## Scope and Limitations

- **Implemented connector:** Only `FileBundle` is implemented today. `AirflowAPI`, `BigQueryMetadata`, `GCPLogging`, and `GitRepository` are abstract extension stubs awaiting live endpoint contracts.
- **Single-user local desk:** No user authentication is included. Compose binds strictly to `127.0.0.1:8080`; keep it on a trusted workstation.
- **Structured evidence required:** Free-form log prose alone does not select a playbook or drive automatic snapshot diffs. Best results require consistent component identifiers, UTC ISO-8601 timestamps, structured change records, and paired run snapshots.
- **Heuristic confidence:** Scores represent rule-based support, not calibrated failure probabilities. Production calibration against real historical incidents is future work.
- **No automated remediation:** Approved decisions are recorded locally only. Proposed playbooks and patches always require human review and manual application.
- **No license file:** No open-source license file is currently committed in the repository.

## Further Reading

- [`docs/DESIGN.md`](docs/DESIGN.md) — execution boundary, investigation rules, confidence, and trust details
- [`docs/BUNDLE.md`](docs/BUNDLE.md) — bundle schema, field conventions, and custom `mapping.yaml`
- [`docs/ADD_A_FAILURE_CLASS.md`](docs/ADD_A_FAILURE_CLASS.md) — adding a YAML playbook with zero Python changes
- [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md) — Docker UID notes, replay semantics, and scorecard method
- [`docs/USAGE_DECLARATION.md`](docs/USAGE_DECLARATION.md) — transparent AI-assisted development and dependency disclosure
- [`schemas/`](schemas) — generated Draft 2020-12 JSON Schemas for `Bundle`, `Package`, and `Playbook`
