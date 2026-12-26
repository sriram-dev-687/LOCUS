# Connecting LOCUS

**No configuration is needed for local Ollama.** After `ollama pull qwen3:4b-instruct`, run `uv run --locked python -m core.cli serve`. The desk is at `http://127.0.0.1:8080`. No listener for external agents, callback, message delivery or live source is enabled by this command.

## Choose one model

Select a provider and model together. Set variables in the process environment, or put **only the settings for one profile** in an ignored `.env` file. The Python application does not read that file automatically. Pass `--env-file .env` to `uv run` when using it. Never put credentials in incident files, chat messages, URLs or Git. Use a secret manager or workload identity in shared environments.

Try the OpenAI-compatible transport against the **same local Ollama** without any cloud account (PowerShell):

```powershell
$env:LLM_PROVIDER = "openai-compatible"
$env:LLM_MODEL = "qwen3:4b-instruct"
$env:LLM_URL = "http://127.0.0.1:11434/v1/chat/completions"
uv run --locked python -m core.cli selftest
uv run --locked python -m core.cli serve
```

To go back, close that terminal and start the default command in a clean environment. To use a file, run `uv run --locked --env-file .env python -m core.cli serve`. For an SDK provider add `--extra gemini`, `--extra bedrock` or `--extra langchain` **before** `python` on every invocation, including `selftest`. Dependencies are installed by uv. `--all-extras` installs all integrations. SDK imports happen only when used.

| `LLM_PROVIDER` | Configuration beyond `LLM_MODEL` |
| --- | --- |
| `ollama` | Local by default. For remote use set `LLM_URL=https://gpu.example.org/api/chat` and `LOCUS_APPROVED_OLLAMA_HOST=gpu.example.org`. The trusted endpoint must also serve `/api/tags` and `/api/ps`. Use a private network with access controls. |
| `openai-compatible` | `LLM_URL` must be the full chat completions route, not just the base. For remote servers set `LOCUS_APPROVED_LLM_HOST` to the exact hostname and set `LLM_API_KEY`. For loopback the key is optional. Suitable for compatible vLLM, SGLang, TGI, LM Studio and LiteLLM configurations. |
| `openai`, `groq`, `openrouter` | Built-in HTTPS endpoints. Set `LLM_API_KEY` for the chosen provider. The standard OpenAI endpoint also accepts `OPENAI_API_KEY`. Disable unintended routing or data retention at the provider. |
| `azure` | Azure OpenAI **v1** URL `https://<resource>.openai.azure.com/openai/v1/chat/completions`, `LOCUS_APPROVED_LLM_HOST`, `LLM_API_KEY`, deployment name as model. No query-string API versions. |
| `vertex` | `--extra gemini`, Google ADC, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, approved Gemini model ID. |
| `gemini` | `--extra gemini`, `GEMINI_API_KEY` for the Gemini Developer API. This is not a private Vertex deployment. |
| `bedrock` | `--extra bedrock`, AWS credential chain and `AWS_REGION` or `AWS_DEFAULT_REGION`. Choose a Bedrock Converse model or profile supporting JSON Schema, such as a compatible Claude deployment. |
| `langchain` | `--extra langchain`. Prefix the model with `ollama:`, `openai:`, `anthropic:`, `google_genai:` or `vertex:`. Example: `ollama:qwen3:4b-instruct`. Uses local Ollama or provider SDK credentials (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, or Vertex ADC and project/location). |

Leave `LLM_URL` unset for SDK providers. Review SDK endpoint, proxy and tracing environment variables. A hosted model **receives masked incident context**. Masking is not a guarantee of anonymity. Review retention, tenancy, regional routing, gateway fallbacks, IAM, TLS and network controls before enabling it. This software does not provision a VPC or prevent egress from a provider. The base Compose image includes native HTTP adapters, not optional SDK extras. The connectors below run as separate host commands.

### Compatibility checks

`selftest` makes a live, potentially billable structured canary request. The desk only probes tag availability on native Ollama. Other providers run a canary before receiving incident evidence. Require temperature zero, supported output-token limits, enum-constrained JSON, an untruncated completion and measured input/output tokens. Not every model supports these features. Choose a compatible model; LOCUS does not downgrade to unstructured output or silently switch providers. On failure, inspect `root_cause.missing_evidence`. Missing SDK, access, unsupported features or limits can prevent a supported diagnosis.

Set `LLM_CONTEXT` only up to the model's actual context window (default 4096). This is a local accounting ceiling for hosted providers, not proof of server capacity or a larger evidence selection. `config.yaml` controls per-role output ceilings and investigation budgets. Native Ollama checks loaded weights and context. On other transports `usage.digest` is a deployment-configuration fingerprint, **not** a model weights hash. Pin versioned IDs. `usage.options.seed_sent` distinguishes requested seeds from provider defaults. Reported model tokens exclude the canary and are not an invoice.

For offline recovery prefer `uv run --locked python -m core.cli replay --trace out/<id>/trace.json`. This verifies stored results without an SDK or model. `LOCUS_CACHE_ONLY=1` instead requires an existing `LOCUS_RESPONSE_CACHE`, the original `LOCUS_REPLAY_DIGEST`, provider and payload settings. Never treat a cache as trusted evidence. `--isolated` rejects response caches.

## Read live systems

Start with a local incident directory containing an alert. Copy the required entries from [the profile examples](../connections.example.yaml) to `connections.local.yaml` **outside the incident**. Replace the example identifiers and time window. Remove all unused entries. `component` is the identifier linking observations to the local incident. `token_env` names an environment variable, never a raw token.

```sh
uv run --locked python -m core.cli check-connections connections.local.yaml
uv run --locked --extra gcp python -m core.cli run --incident incidents/my-alert --connections connections.local.yaml
```

The first command validates the YAML without network calls. The second performs the selected reads and model inference. `--extra gcp` is needed for BigQuery ADC. `--connections` implies isolated mode: use a fresh report ID. No browser upload, model or log can select a profile. No profiles are loaded from incident directories. Only the explicit CLI run uses these connections; a follow-up needing new reads needs a new connected run.

| Reader | Scope and permission |
| --- | --- |
| Airflow | DAG, one task instance and log attempt. REST `api: v1` or `v2`; authorize reads only. |
| BigQuery | ADC and read access to a named job and/or table metadata. No SQL jobs or rows. Supply comparable historical snapshots for drift; current schema alone does not prove a change. |
| GitHub / GitLab | One commit and its per-file patches, optional exact `path`. Use a repository read token. No clones, checkouts or code execution. Large/paginated or missing diffs may require a bounded file export. |
| Prometheus / Grafana | One PromQL range query with one output series, fixed 60-second steps, timezone-aware `until`, 1–60 `minutes`. Grafana requires a Prometheus datasource UID. Optional `above` marks samples above an operator threshold. |
| Kubernetes | One namespaced pod and events for its UID. Allow pod `get` and event `list`. Pod specs are not included in the ledger. |
| Marquez | One job and its immediate incoming/outgoing lineage edges. Local OpenLineage JSONL is also supported. |
| Google Cloud Logging | Separate [Cloud Run command and ADC instructions](LIVE_INPUTS.md#google-cloud-run-via-cloud-logging). |

Up to eight profiles, five GETs, 4 MiB and 2,000 rows per profile; one cooperative 45-second read deadline. HTTPS except loopback, no redirect following. Requests are made once when indexing the incident. Incomplete profiles are discarded and recorded as gaps. The report's `inventory` counts successful profile HTTP reads separately from gateway tool calls. Use authorized, read-only identities. A service can still omit data without signaling truncation.

## Agent and event listeners

Run only the listeners you need. Each binds to `127.0.0.1` in its own process. Use a **different** random bearer secret (32+ non-whitespace ASCII characters) per service. Set the variable before starting; clients send `Authorization: Bearer <secret>`. Alternatively, use your OAuth issuer's RS256 access tokens: set `LOCUS_JWT_PUBLIC_KEY` to a trusted PEM public-key **path**, `LOCUS_JWT_ISSUER` and `LOCUS_JWT_AUDIENCE` instead of a static token. Tokens must include subject, expiry, issuer, audience and the appropriate space-delimited `scope`. Manage issuance, key rotation, revocation and TLS outside LOCUS.

| CLI after `uv run --locked python -m core.cli` | Listener | Secret / scope |
| --- | --- | --- |
| `mcp` | stdio; only the local child process | No HTTP token |
| `mcp --transport streamable-http` | `8091/mcp`; use `--transport sse` for legacy `/sse` and `/messages/` | `LOCUS_MCP_TOKEN` / `locus:mcp` |
| `bridge` | `8092/events/{kind}` | `LOCUS_EVENTS_TOKEN` / `locus:events` |
| `agent` | `8094/a2a`, `/.well-known/agent-card.json` | `LOCUS_AGENT_TOKEN` / `locus:agent` |

Keep the desk private. For remote callers, use a trusted TLS proxy with authentication, rate limits, timeouts and audit controls. Preserve MCP's host/origin checks by routing to the loopback host. Do not expose the desk at port 8080. These listeners share one trusted report store, **not** per-tenant authorization. MCP exposes only `investigate`, `get_package` and `get_evidence`. Anyone with MCP access can read reports and trigger inference; restrict it accordingly.

### Event formats

The bridge accepts uncompressed UTF-8 `application/json` or `application/x-ndjson`, up to 10 MiB and 2,000 normalized records. POST one finite batch to the appropriate route:

| Route | Accepted body |
| --- | --- |
| `/events/otel` | OTLP/HTTP JSON `resourceLogs` with string log bodies. No binary protobuf. |
| `/events/fluent-bit`, `/events/vector` | JSON log object or array. Use `/events/ndjson` for newline-delimited exports. |
| `/events/alertmanager` | Alertmanager webhook `alerts` array; truncated batches rejected. |
| `/events/pagerduty` | V3 incident triggered, acknowledged or resolved envelope. |
| `/events/pubsub` | Wrapped push `message.data` containing base64 UTF-8 JSON or NDJSON. |
| `/events/openlineage` | OpenLineage event or array; complete single-output events can supply upstream links. |

```sh
curl --fail -H "Authorization: Bearer $LOCUS_EVENTS_TOKEN" -H "Content-Type: application/x-ndjson" --data-binary @window.ndjson http://127.0.0.1:8092/events/ndjson
```

An identical normalized batch reuses the incident ID. The bridge responds with an incident ID after publication, not a streaming subscription or a durable queue. One investigation at a time per process; retry `429` and `503` with backoff. Use a trusted forwarder for protocol conversion, vendor signature/OIDC validation and timely acknowledgements where the sender cannot supply the required bearer header or wait for completion. For the local progress-streaming endpoint, see [live inputs](LIVE_INPUTS.md).

## Human decisions and handoff

For [automatic Slack notices](SLACK_DEMO.md), use `uv run --locked python -m core.cli slack --setup-notifications`, check with `slack --check`, and restart `serve`. The desk loads the opt-in flag and outgoing webhook from `.env.slack`; environment variables override the file. Notices contain only completion status, incident ID, severity and a no-change statement. No link or buttons. For a separate interactive profile, use `slack --setup` instead.

`notify slack <id>` or `notify teams <id>` **previews only** a plain Slack notice or a Teams card. Set `LOCUS_REVIEW_URL` for Teams or interactive Slack only. For manual delivery, configure `LOCUS_SLACK_WEBHOOK` or `LOCUS_TEAMS_WEBHOOK` (Adaptive Card workflow) and explicitly append `--send`. Keep webhook URLs secret. Teams opens the desk for the final decision.

For Slack Block Kit actions, configure a Slack app's interactivity callback to a protected HTTPS proxy forwarding to `POST 127.0.0.1:8093/slack/actions`. Set `LOCUS_SLACK_SIGNING_SECRET`, `LOCUS_SLACK_TEAM`, `LOCUS_SLACK_CHANNEL` and `LOCUS_SLACK_REVIEWERS` (comma-separated user IDs), start `slack`, and add `--interactive` to the Slack notification command. Only conditional proposals receive approve/reject buttons. Signed actions must be fresh (five minutes), from the configured workspace, channel and reviewer. Stale or duplicate decisions fail. Further investigation remains a desk action.

For the read-only A2A 0.3 JSON-RPC subset set `LOCUS_AGENT_URL` to the externally routed base URL before starting `agent`. Send `message/send` with a single user data part containing `incident_id` and the **full** `revision` from the approval sheet. Only the current human-approved **proposal** can be read. Pending, rejected, superseded, monitoring and evidence-only decisions do not qualify. The response includes the validated package and separate decision, not an execution grant. **There is no remediation runner, automatic forwarding or execution endpoint.**
