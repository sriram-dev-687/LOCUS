# Local wheel inventory

From the repository root, use Python 3.11+ with SQLite JSON functions. Choose a
fresh directory name under an existing parent, preferably outside the checkout.

```sh
python -m tools.live_workload --out inventory-001 --window
```

This estimates storage for mirroring **all** wheel entries in `uv.lock`, not
just the current platform. Each package with wheels is a separate in-memory
SQLite job. An estimate requires a byte count for every wheel. The monitor
captures all jobs in lock order and fires only if an estimate is incomplete.
No failure means no incident directory. Nothing is downloaded or corrected.

Give the investigator **only** `inventory-001/`. It contains `alert.json`,
`run_history.json` and `logs/queries.jsonl`. The optional `--window` also writes
`inventory-001.ndjson` beside it, not inside it. That file is the equivalent
`application/x-ndjson` request body for `POST /events/{fresh-id}` (see
`docs/LIVE_INPUTS.md`). The tool never sends it.

After the investigation, check the capture independently:

```sh
python -m tools.live_workload --verify inventory-001
```

This checks the lock digest, recounts each package directly in Python without
SQLite, and compares the profiles, statuses and alert counts. Results go to
the terminal only. Successful verification confirms the observations, not
successful completion of every job.
