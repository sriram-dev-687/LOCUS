# Local incident bundles

The default adapter reads one stable UTF-8 directory per incident. Use a non-sensitive directory name of up to 96 ASCII letters, digits, underscores, dots or hyphens without a leading or trailing dot. Supply the directory name as the gateway incident ID. Use a separate trusted output directory and one writer per ID. Mount input read-only in deployments. Keep the mapping outside the input.

| Relative source | Contents |
| --- | --- |
| alert.json | Optional explicit trigger, a nonempty object or nonempty array of nonempty objects |
| contracts/name/before.yaml and after.yaml | Local ODCS contract pair |
| lineage/*.jsonl | OpenLineage run events, one per line |
| config/schemas.json | Table names mapped to field names and SQL types |
| logs/ | Nested text files, JSON objects or arrays, or one JSON record per nonblank .jsonl line |
| metrics.json | JSON metrics |
| run_history.json | Array of run objects |
| config/<version>/<path> | Text snapshot |
| change_history.json | Array of change objects |
| repo/<ref>/<path> | Text snapshot |
| repo/commits.json | Array of commits |
| past_incidents/ | JSON objects with a signature object for exact matching |

A minimal synthetic alert is `{"timestamp":"2026-12-01T00:00:00Z","component":"example","category":"freshness"}`. No business fields are mandatory. Use timestamp or time with an ISO 8601 offset for inclusive time filters. Rows without timestamps are omitted from time-filtered reads. Log, Markdown and plain text records carry line locators. Stack traces are grouped. Log filters match literal substrings. Missing optional files yield no records.

Edit connectors/mapping.yaml to remap sources, or pass a trusted mapping path to FileBundle. Each path must be relative. Use a new adapter for different record semantics. bundle.schema.json describes normalized data, while reads are lazy and validate alerts at ingestion. Evidence locators use relative paths and a zero-based record index after #. Hashes cover the masked excerpt encoded as UTF-8. Matching a quote establishes provenance only.


## Investigation fields

Use the same component identifier in all sources. Unknown fields stay in the ledger. Prefer structured records for observations you want the engine to compare.

- A component may use `component`, `service` or `table`. An array named `upstream` names its inputs. A `sql` query contributes parsed input tables.
- Alerts use `category`, `signal`, `symptom`, `error_type` or `component_type` for playbook matches. These structured keys on related records also contribute. A false alarm can declare `false_alarm: true`. The primary group prioritizes active impact. Other groups remain visible.
- Use `status` or `level` for events, including success, failed, error, healthy, breached or firing. Metrics can set `anomaly`, `delay_minutes` or `sla_breached`. Configure table exposure under `tables` in org_context.yaml.
- Each timestamped run should include a `run_id` and snapshots of available `schema`, `config`, `code_version`, `iam` and `data_profile`. Supply `log_templates` or attach log messages to the same run IDs. Missing pairs remain unknown. Standalone snapshots under config/ and repo/ are available to explicit read checks. Supply comparable values in the run history for the automatic diff.
- Change records and repository commits use a UTC timestamp, component, structured `kind` and target path. The first hypothesis of each playbook defines relevant kinds using its change predicate. Use `message` for prose.
- Past incident signatures have string fields `failure_class`, `component_type`, `change_type` and `symptom_pattern`. Use a stable category, without IDs or customer names.

See incidents/shipment-delay for a complete example. The red-team bundles under eval/red_team can be exercised with the batch CLI.


## Discovery

Local paths can name one file, an incident directory or a bounded ZIP. The UI accepts up to 64 files and 10 MiB expanded. Discovery supports JSON, NDJSON, JSONL, TSV, CSV, YAML, logs, Markdown and plain text. It derives a trigger from unflagged observations if alerts are absent. Inspect inventory and ingestion_gaps for unsupported or truncated sources. Headers and field aliases are in connectors/aliases.yaml. Trusted connectors/mapping.yaml overrides inferred roles. Store repo snapshots under repo/ref/path with SQL, Python, Java and diff files. The dashboard mapping lives in org_context.yaml. Keep that configuration outside untrusted bundles.
