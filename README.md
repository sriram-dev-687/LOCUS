# LOCUS

LOCUS investigates a data-platform alert and stops at a human decision. The included shipment incident is synthetic. The sample dashboard is late because its upstream normalization job received a changed field type.

## Try it

From this directory with Docker Compose installed, run

```sh
docker compose up --build -d
```

Open [the local investigation desk](http://127.0.0.1:8080), select **shipment-delay** and press **Investigate**. No key is needed. Alternatively generate the same package from the command line.

```sh
docker compose run --rm agent run --incident /data/incidents/shipment-delay
```

Open [the report](http://127.0.0.1:8080/reports/shipment-delay). Expand the chain and inspect the cited snapshots. The diagnosis should identify `normalize` and the change in `parcel_id` from integer to string. Review the proposed change at `contracts/parcels.yaml`.

Decision buttons write a separate, one-time `decision.json`. They do not execute a remedy. Decide only when finished testing that ID. A later investigation of a decided bundle needs a new directory name. Local HTML files support offline inspection. Record decisions through the server.

Compose binds only to loopback. This demo has no user authentication. Keep it on a trusted workstation. On Linux, ensure the bind-mounted `out` directory is writable by UID 10001 or use the Compose user override documented in [reproducibility](docs/REPRODUCIBILITY.md).

## Run the complete checks

With Python 3.11 and uv installed, use the following commands from this directory. Results include the checked-in [synthetic scorecard](eval/results/scorecard.md).

```sh
uv sync --locked
uv run python -m core.cli selftest
uv run python -m core.cli validate-playbooks
uv run pytest -q
uv run python -m eval.scorecard
```

For a scripted demo run `sh demo.sh` or `./demo.ps1` on Windows. For a native UI use `uv run python -m core.cli serve` with port 8080 free.

```sh
uv run python -m core.cli run --incident incidents/shipment-delay
uv run python -m core.cli run-all --dir eval/red_team
uv run python -m core.cli replay --trace out/shipment-delay/trace.json
```

Outputs under `out/<id>/` include package.json, report.html, blocked_actions.json, trace.json and a local signature plus a proposal for human review. Replay validates the saved snapshot and recreates artifacts under `replay/` without model or source calls. The original report and any human decision are preserved.

## Choose the provider

The default offline mock exercises the complete workflow using playbook templates and deterministic decisions. For hosted inference supply `LLM_API_KEY` in your shell and recreate the service. This enables sending masked evidence to the configured model. Set `LLM_PROVIDER=mock` to force offline mode even with a key. Never put secrets in a bundle, YAML or a committed file.

For a local OpenAI-compatible chat completions server set `LLM_PROVIDER=local`, `LLM_URL` to its full chat completions URL and `LLM_MODEL` to its model name. Inside Docker, use a reachable host address. The adapter expects JSON-object responses, seed support and a temperature of zero. Model failures reduce confidence. Only use endpoints you trust.

## Integrate your data

Place a bundle under `incidents/<id>/`. The webhook accepts a mounted ID only.

```sh
curl -H 'Content-Type: application/json' -d '{"incident_id":"shipment-delay"}' http://127.0.0.1:8080/incidents
```

- [Bundle fields and mapping](docs/BUNDLE.md)
- [Design and limitations](docs/DESIGN.md)
- [Add a failure class with YAML](docs/ADD_A_FAILURE_CLASS.md)
- [Reproducibility and scoring](docs/REPRODUCIBILITY.md)
- [Usage declaration](docs/USAGE_DECLARATION.md)

Stop the local service with `docker compose stop`.

