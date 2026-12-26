# From a running service to one investigation

LOCUS investigates a window of evidence. Your monitor decides when to open an incident. Keep the desk on loopback and send only records you are authorized to use. These interfaces are not an authenticated public webhook, durable queue or continuous subscription.

For authenticated JSON envelopes, OTLP logs, alert webhooks and additional live read profiles, see [connections](CONNECTIONS.md). They use separate opt-in processes, not the local desk endpoint.

## Application, web or stream processor

Point a trusted local forwarder at `POST /events/{name}`. Use a fresh non-sensitive ID per incident and `Content-Type: application/x-ndjson`. The body is UTF-8, one JSON object per line, up to 2,000 objects and 10 MiB. Close the request body to start analysis. Include an alert and observations for the same time window. If the alert is missing, discovery derives a trigger but that is not a second independent source.

With the local server running, exercise the endpoint from another terminal using a **known, synthetic** set of reader events:

```sh
curl -N --fail -H "Content-Type: application/x-ndjson" --data-binary "@incidents/harbor-27/logs/reader.jsonl" http://127.0.0.1:8080/events/reader-window-001
```

Use `curl.exe` in Windows PowerShell. `-N` displays each stage immediately. This sample contains **only reader logs**; do not expect the conclusion of the complete seven-file incident. For your own data, replace the file with an event window from your forwarder. Typical line shapes:

```jsonl
{"alert":{"timestamp":"2026-02-03T09:04:00Z","service":"checkout","status":"firing"}}
{"logs":[{"timestamp":"2026-02-03T09:03:55Z","service":"checkout","level":"ERROR","message":"HTTP 503","trace_id":"req-19"}]}
```

Use `runs`, `metrics` and `changes` envelopes for other sources. Include comparable snapshots and stable run IDs where possible. See the [bundle contract](BUNDLE.md). For a list of named files or a ZIP, use `POST /incidents/stream` instead.

The response is NDJSON. Read through the **last line**: it contains `report` (a local URL path) or `error`. HTTP success alone does not mean diagnosis completed. Bad input, size and content type can produce 400, 413 and 415 before streaming. A used ID can produce 409. Never automatically act on a report. Add authentication, rate limiting, retention controls and backpressure outside LOCUS before considering network exposure.

## Google Cloud Run via Cloud Logging

1. Install the optional dependency with `uv sync --locked --extra gcp`. This is a native CLI path, not enabled in the default container.
2. Use an approved [Application Default Credentials](https://cloud.google.com/docs/authentication/application-default-credentials) identity with `logging.logEntries.list` on the intended project. Prefer an attached, least-privileged identity over key files. Keep credentials outside inputs and the repository. A query filter restricts the request, not the permissions of the identity.
3. Place the actual alert and optional supporting records in a new local directory. The alert must identify the service and incident time. Replace the example identifiers and cutoff below. Use a **new** output directory or incident name per run.

```sh
uv run --locked --extra gcp python -m core.cli gcp --incident evidence/checkout-001 --project example-project --region us-central1 --service checkout --until 2026-02-03T09:04:00Z --minutes 10 --out out
```

The CLI requests the `logging.read` scope. Through the gateway, the first log read calls the fixed [entries.list](https://cloud.google.com/logging/docs/reference/v2/rest/v2/entries/list) endpoint. Its HTTP verb is POST, but the operation lists records only. The query restricts project, service, location, `cloud_run_revision` and an inclusive 1-60 minute interval. No arbitrary endpoint, credential, filter or command is accepted from the model or incident files.

The reader follows continuation tokens, including empty pages. Five pages of up to 100 entries and 4 MiB of decoded response bodies are the maximum. Incomplete reads discard the partial window. Empty results or failed access produce `ingestion_gaps`; narrow the interval or check access before drawing conclusions. Later checks search the same snapshot. Look for `gcp/logs.jsonl#...` in the ledger. Downloaded entries are operational data: even masked reports need restricted storage.

This adapter does not query Cloud Monitoring, alter IAM, tail Pub/Sub or read BigQuery tables. Transport and normalization tests run locally; a successful read against an authorized project still needs deployment-specific verification. For other Google services, supply exported logs through the file or event interface.
