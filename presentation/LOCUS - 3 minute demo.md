# LOCUS | Are the parcels late, or is the data late?

Start Ollama. Run `uv run --locked python -m core.cli serve` and open `http://127.0.0.1:8080`. Keep both PNGs ready. Read only the quoted lines. Keep the same incident ID throughout. Label any shortened wait.

### 0:00 / The dispatcher's question

Show the home page. Click New investigation.

> Our shipment dashboard is 48 minutes behind. Are the parcels late, or is the data late? Before anyone restarts the job, let's find out.

### 0:13 / Start a fresh investigation

Upload > Choose folder > incidents/shipment-delay. Select all eight files. Click Investigate. Show the stages.

> This is LOCUS, our read-only AI investigator. We built this test case and supplied the records, not the answer. LOCUS checks the alert against metrics, logs and past runs. It uses a local AI model to compare possible causes.

### 0:35 / Level 1: detect and diagnose

Overview > Timeline > Read the error or a numbered citation. Show the 09:40 change and 10:00 failure.

> The limit is 30 minutes. We're 18 minutes over. At nine forty, parcel IDs changed from numbers to text. At ten, the step that prepares shipment data failed. Here's the error: the reader still expects a number. That's why the dashboard stopped updating. We have no evidence that trucks are late.

### 1:03 / Why trust the answer?

Possible causes > Confidence. Read the live score. Briefly show Security or the flagged record.

> Both runs used the same software version. What changed was the ID format. The change record and the error agree. The score shows how strongly the evidence supports that diagnosis. It doesn't guarantee a fix.

### 1:23 / All nine categories

Show the nine-category graphic full screen. These are recorded tests, not this single run.

> We tested all nine failure types. LOCUS identified the right category in all 25 tests. It matched 17 of 20 expected root causes. When evidence is missing, it can ask for more instead of proposing a change.

### 1:42 / Level 2: proposal, impact and risk

Return to Approval package > Before / After > Risks & trade-offs. Point to the proposed mapping.

> Dispatchers are using old counts. LOCUS recommends supporting both ID formats without changing the IDs themselves. Imagine turning zero-zero-four-two into forty-two. The job might run again, but we could be tracking the wrong parcel. Set aside any ID we can't preserve exactly.

### 2:05 / Validation and rollback

Show Validation & rollback and Not executed. These are acceptance conditions, not results.

> First, save the current format and reader. Test both formats in isolation. Every ID must stay intact, every shipment must appear exactly once, and the dashboard must refresh within 30 minutes. If any check fails, stop, isolate the output and restore the old format and reader together.

### 2:30 / Show the human decision

Human gate > show three choices. If you agree, record approval on the demo proposal. Show Review history and fresh Approval JSON.

> I can approve, reject or ask for more evidence. I'm approving the plan for testing only. The decision is recorded. Nothing was applied.

### 2:45 / Beyond the demo

Show LOCUS - Connections.png full screen. Point left to right. Hold on the closing line.

> Adapters bring in alerts from live systems. MCP lets other AI tools request investigations. You can use local or cloud models. LOCUS investigates. You decide.

If you do not approve, say: "The plan is waiting for human review. Nothing has been applied." If evidence is insufficient, show the gap. Show Slack only if a notice arrives. Decisions stay in LOCUS.
