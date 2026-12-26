# CLI and HTTP API

## CLI (`python -m core.cli <command>`)

| Command | Purpose |
| --- | --- |
| `run --incident <path> [--isolated] [--out <folder>]` | Investigate a file, directory or ZIP. Default output is `out/<id>/`. |
| `run-all --dir <path> [--isolated] [--out <folder>]` | Investigate each direct subdirectory sequentially. Keep labels and output outside this directory. |
| `fetch --case <id>` | Read a local `<id>.json` from the trusted `LOCUS_TOOL_EXPORTS` directory. Keys are supported tool names such as `list_alerts` and `read_logs`. |
| `gcp --incident <folder> --project <id> --region <region> --service <name> --until <time>` | Add an isolated [Cloud Run log window](LIVE_INPUTS.md) to local evidence. Requires `--extra gcp` in the uv invocation. |
| `mcp [--transport stdio\|streamable-http\|sse]` | Local stdio by default; authenticated HTTP on loopback port 8091. |
| `check-connections <file>` | Validate operator profiles offline. |
| `run --incident <folder> --connections <file>` | Isolated read-only API enrichment of a local incident. |
| `bridge` | Authenticated event intake on loopback port 8092. |
| `notify slack\|teams <id> [--interactive] [--send]` | Preview a plain Slack notice or Teams card. Explicit send; interactive actions for Slack only. |
| `slack --setup-notifications` | Enable plain automatic Slack notices on new desk reports at next `serve` startup. Only a webhook is required. |
| `slack --setup` / `slack --check` | [Configure Slack](SLACK_DEMO.md) in a private `.env.slack` or check the effective settings without sending a message. |
| `slack` / `agent` | Signed Slack actions (8093) / approved-proposal A2A retrieval (8094). See [connections](CONNECTIONS.md). |
| `replay --trace <path>` | Verify `trace.json` digest/schema and rebuild artifacts under `replay/` |
| `serve` | Start the local FastAPI investigation desk on port `8080` |
| `selftest` | Verify masking, read allowlist, denial audit persistence, installed playbooks and live structured output from the selected provider |
| `validate-playbooks` | Validate every `playbooks/*.yaml` file against the strict contract |
| `export-schemas` | Regenerate `schemas/{bundle,package,playbook}.schema.json` from Pydantic models |

## HTTP endpoints (`ui/app.py`)

| Method & path | Behavior |
| --- | --- |
| `GET /` | Local investigation desk listing generated reports and mounted bundles |
| `GET /model/status` | Provider and model; native Ollama checks the tag, other providers return `ready: null` until tested at run time. |
| `POST /events/{name}` | Receive a bounded `application/x-ndjson` window and return progress followed by a report path or error. [Example](LIVE_INPUTS.md) |
| `POST /incidents/stream` | Stream newline-delimited JSON stage events and the final report URL or error. Supply an incident ID and optionally a list of relative file names and UTF-8 content for a new incident. |
| `POST /incidents` | Accepts `{"incident_id": "<id>"}` (ID only, never paths); `400` invalid ID, `403` cross-origin, `404` unknown bundle, `409` unavailable or already decided |
| `GET /framework` | Printable technical report, shipment walkthrough and Ollama handoff |
| `GET /reports/{name}` | Renders the persisted `package.json` as self-contained HTML |
| `GET /reports/{name}/report.json` | **Export Report JSON** downloads the package, trace and recorded model responses together as `LOCUS-<id>.json` |
| `GET /reports/{name}/package.json` | Downloads the masked, schema-validated `package.json` |
| `GET /reports/{name}/approval.json` | Decision sheet, model verdict, masked references and any matching human decision. No-store response. |
| `GET /reports/{name}/approval.html` | Printable review sheet. Use Print / Save PDF in the browser. |
| `GET /reports/{name}/evidence/{item_id}` | Returns one immutable masked ledger record by ID |
| `POST /reports/{name}/decision` | Accepts `{"choice": "approve\|reject\|request_more_investigation", "revision": "<sha256>"}` and optional `reviewer` and `comment`. An approval or rejection records only the scoped decision. Stale or duplicate submissions return 409. |

`request_more_investigation` on a mounted bundle runs a deeper read-only pass; the previous revision is archived under `out/.revisions/<id>/<revision>/`. On temporary evidence the response instead says `investigated: false`, `requires_reupload: true`. To follow up, submit a fresh ID, complete files, `parent_id` and `parent_revision` to `/incidents/stream`. The desk can do this with a ZIP. Reusing an existing ID is rejected. Review names are self-reported labels, not verified identities. The original package stays pending; the live approval export joins the separate matching decision.

## Output artifacts (`out/<incident_id>/`)

- `package.json` — canonical validated investigation package (`AWAITING_HUMAN_DECISION`)
- `report.json` — single-file export with `package`, `trace` and `responses` sections. Keep it beside `report.html` for offline downloads. Treat this file as private incident evidence.
- `report.html` — self-contained, autoescaped report for offline inspection
- `approval.json`, `approval.html` — evidence-linked pre-decision sheet and print view
- `review.json` — when present, source type, revision and masked history for a streamed or revised investigation
- `trace.json` — ordered reads, model role calls, mined templates, diffs, loop reasons, snapshot, and SHA-256 `digest`
- `blocked_actions.json` — persistent sanitized log of denied gateway calls
- `signature.json` — abstract signature used only as a retrieval hint for future incidents
- `proposals/signature.json` — human-reviewable copy marked `"status": "PROPOSED"`
- `decision.json` — created only after an explicit review request; no change is executed
- `replay/` — recreated artifacts from `core.cli replay` without mutating the original run
