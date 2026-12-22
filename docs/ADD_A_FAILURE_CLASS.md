# Add a failure class

Each YAML file loads independently at the start of the investigation. Add one file and leave core Python unchanged. The example below extends the existing infrastructure strategy for disk exhaustion.

1. Copy `playbooks/infra.yaml` to `playbooks/storage.yaml`.
2. Replace the following top-level values. Preserve the version as a quoted string and keep the remaining fields, including the checks, tools, validation and rollback templates.

```yaml
name: Storage capacity
version: "1.0"
failure_class: storage
description: Restore the last healthy storage allocation after owner review
signals: [disk exhaustion, volume pressure]
severity_hints: {risk: "Delayed writes during a volume change"}
```

3. Change the first hypothesis statement to `A storage allocation change exhausted the available volume`. Replace its first check with the following line.

```yaml
      - {tool: list_changes, args_template: {}, expect: "change:volume"}
```

4. Run `uv run python -m core.cli validate-playbooks`. The count should now be 11. For a concrete test create a new directory named incidents/volume-demo with these three files.

**alert.json**

```json
{"component":"sink","timestamp":"2026-12-01T10:05:00Z","category":"disk exhaustion","status":"firing"}
```

**run_history.json**

```json
[
  {"component":"sink","timestamp":"2026-12-01T09:00:00Z","status":"success","config":{"volume_gb":100}},
  {"component":"sink","timestamp":"2026-12-01T10:00:00Z","status":"failed","config":{"volume_gb":10}}
]
```

**change_history.json**

```json
[{"component":"sink","timestamp":"2026-12-01T09:45:00Z","kind":"volume","target":"storage/limits.yaml"}]
```

5. Run `uv run python -m core.cli run --incident incidents/volume-demo` with Ollama running. Expect storage, sink, a config difference and a proposal targeting storage/limits.yaml. Equalize the two capacities in a separate synthetic case and confirm the leading hypothesis is rejected.

## Predicate reference

Define three to five templates with unique IDs. The primary recommendation corresponds to the first template. Each prediction has one paired read check in the same position. Literal arguments must conform to the connector signature. Allowed tools must include each check. No expression evaluation or model-generated arguments are supported.

| Predicate | Test |
| --- | --- |
| change:kind | Matching local change between success and failure within 24 hours. Use any to accept any kind. |
| diff:field | Paired snapshot differs. Use any for a generic comparison. |
| metric:name | Matching metric has an anomaly or failed state. |
| category:name | Matching structured record has a failed state. |
| upstream | A dated upstream failure precedes the first observed local anomaly. |
| contains:phrase | Literal substring in a masked retrieved item. Use stable domain vocabulary. |

A missing observation leaves a prediction unknown. An explicit negative observation rejects the hypothesis. Include list_repo_commits among allowed tools if a retry should broaden the change search to dated repository commits. Review proposals manually before merging any change.

