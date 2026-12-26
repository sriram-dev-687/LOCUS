# Live demonstration | LOCUS

Optional recording: [show a plain Slack notification and review the report separately in LOCUS](SLACK_DEMO.md). Use a fresh pending incident for each take.

Demonstrate a real measurement first, then a silent data loss example. The only live writes are local investigation files and an explicit human review record. The monitored source stays unchanged.

## Before presenting

Use Python 3.11, uv and a running Ollama with `qwen3:4b-instruct` already downloaded. In the repository root:

```sh
uv run --locked python -m core.cli selftest
uv run --locked python -m core.cli serve
```

Open [the desk](http://127.0.0.1:8080). Check the model indicator. Keep the server in this terminal and use another for the capture. Use fresh incident IDs each time. Do not use operational data for a public demo.

## 1. Observe a running workload

```sh
uv run --locked python -m tools.live_workload --out out/inventory-101 --window
```

Create `out/` first if it does not exist. This independent application reads the local dependency lock and asks in-memory SQLite to estimate storage. It emits an alert only for an incomplete estimate. It does not download packages, manufacture a failure or call LOCUS.

From Windows PowerShell:

```powershell
curl.exe -N --fail -H "Content-Type: application/x-ndjson" --data-binary "@out/inventory-101.ndjson" http://127.0.0.1:8080/events/storage-101
```

On macOS or Linux substitute `curl`. The request is one finite incident window. Show the five progress events, then open the returned `report` path. If the last line contains an error, report it; HTTP 200 alone is not proof of completion.

**Say:** "This is a running job, not an uploaded diagnosis. A success for one work item cannot clear a failure for another. Let's see which input, query and result agree."

Inspect the failed run and its matching query log. The saved review had one incomplete estimate out of 127. The lock with optional connectors produced one out of 140; use the counts printed by your capture. A null sum does not mean zero bytes. Verify independently, after the investigation:

```sh
uv run --locked python -m tools.live_workload --verify out/inventory-101
```

The reference calculation reads the lock directly without SQLite. It checks the recorded measurements, not the proposed correction. If the lock changes, results can change. If no estimate fails, there is no incident to investigate.

## 2. Show a silent failure

On **New investigation**, use the mounted `harbor-27` case once, or upload just the [seven input files](../incidents/harbor-27) as a folder or ZIP for a fresh ID. Start the investigation. This is a known, synthetic example.

**Say:** "The sync says success, but seven of nine records arrived. The first page ends at 604. The next starts at 607. Two IDs shared that last timestamp, so a strict time boundary excluded them."

Open **Evidence**, filter `08:00:12`, then inspect the destination and read counts. The immediately preceding print change does not explain the missing records. Open **Approval package**:

1. **Impact:** the audit failed and dispatch publication was blocked. No customer or monetary loss was measured.
2. **Proposal:** resume with both sort keys. Show the separate projection of all nine IDs over three pages. No database has been changed.
3. **Risk and validation:** a broad replay may duplicate output. Require the correct next ID, no missing or extra keys and an idempotent second pass.
4. **Rollback:** preserve the reader and matching checkpoint. If the trial fails, isolate new output, restore the pair and withhold publication.
5. **Decision:** show the options and cancel the confirmation dialog unless the engineer actually wants to record a decision. The graph has already stopped. An approval never starts a deployment or replay.

Download **Approval JSON** or **Print / PDF**. **Export Report JSON** contains the original package, trace and model responses. The live approval sheet includes a later matching decision without changing that original export.

## 3. Test uncertainty

Ask a reviewer to supply an unfamiliar bundle without an answer key. For a fresh CLI evaluation, use `uv run --locked python -m core.cli run --isolated --incident <folder> --out out/independent-101`. Inspect missing evidence, references, cache hits and inference status. A request for evidence is not approval of a production fix.

If inference is unavailable, identify the problem and label any [recorded review](../eval/results/reviews/harbor-27/approval.pdf) as an offline example. Do not present it as a live result.
