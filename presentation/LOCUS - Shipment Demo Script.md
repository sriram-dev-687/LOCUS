# LOCUS | Are the parcels late, or is the data late?

## Before recording | Set up the story

Use Shipment Delay for the main walkthrough. It matches slides 1-5 and gives a dispatcher a decision that everyone can understand. Pages 2-4 are the five-minute script. Read the quoted lines only. Page 5 adds a live measurement. Page 6 is for rehearsal.

### 01 / Prepare the desk off camera

Open PowerShell in the project root. Start Ollama with qwen3:4b-instruct already installed. Use the local provider, not a hosted endpoint. Close old servers. Run the first command to check the model and safeguards, then the second to start the website.

```powershell
uv run --locked python -m core.cli selftest
uv run --locked python -m core.cli serve
```

Open http://127.0.0.1:8080. In New investigation, check the provider and model. Rehearse once to measure actual run time. Use a fresh folder upload for each take. Do not erase old reports or use Watch replay for the live run.

### 02 / Stage the capture

Record at 1080p with the browser at a readable zoom. Mute desktop notifications, hide bookmarks and personal tabs, and use a separate private Slack window. Keep the cursor still while speaking. Stage the alert and input folder in advance:

```text
D:\PROJECTS\FEDX_IITM\LOCUS\incidents\shipment-delay
```

### 03 / Choose the Slack mode before starting

Optional: revoke any exposed webhook and rotate any exposed signing secret. For plain notices only, use a new private webhook with `uv run --locked python -m core.cli slack --setup-notifications`, then `uv run --locked python -m core.cli slack --check`. Restart the desk. The check is offline. Each new desk investigation can post a real message. No links, callbacks or Slack approvals.

For a private rehearsal, set `$env:LOCUS_SLACK_AUTO_NOTIFY='0'` before starting the desk. Use a fresh terminal for the intended recording. Never film credentials, settings, terminal history or the private environment file.

### 04 / Timing

Five minutes is a suggested edit, not an official limit. For a recorded cut only, label any wait you shorten and preserve the incident ID across the cut. In a live demonstration, let the run finish. Check the submission form for any team-only timing rules.

## 00:00 - 01:30 | Start with the dispatcher

### 00:00 / The question

Show slide 1 for a few seconds or start directly on the LOCUS home page. Point to New investigation. Do not tour the menus.

> A dispatcher has to assign the next route, but the shipment dashboard is 48 minutes behind. Are the parcels late, or is the data late? Restarting the job before we know could just repeat the failure.

### 00:18 / Show what the agent gets

Show alert.json briefly. Point to shipments, freshness, 48 and the upstream reference. Return to New investigation > Upload > Choose folder. Pick the whole shipment-delay folder, not the alert alone. Confirm eight files.

> We're team LOCUS. We built a read-only investigator for exactly this decision. This is a controlled shipment case, not a FedEx production feed. The alert tells us where the delay appeared and names an upstream step. It doesn't tell us why that step failed.

### 00:42 / Start the live run

Show the model indicator, then click Investigate. Keep the generated incident ID visible. Let the stage list advance. If the run is fast, finish this explanation over the report.

> I'm giving LOCUS the source records, not a diagnosis. It checks the alert against the measurements, compares successful and failed runs, and tests possible explanations. LangGraph coordinates those checks. Qwen runs locally through Ollama. The model can propose a cause, but the application controls what it can read and checks its citations.

### 01:10 / Detection and business impact

On Overview, point to the reported delay and target. If the optional Slack notice arrives, show the matching ID for three seconds. Return to the report manually. Skip the Slack sentence if no notice arrives.

> The target is 30 minutes. The measured delay is 48, so we're 18 minutes over. Dispatch has stale information. We still have no evidence of a late truck.

> Slack tells us the report is ready. The decision stays in LOCUS.

## 01:30 - 02:50 | Prove the diagnosis

### 01:30 / Follow the timeline

Open Timeline. Point to the last good run, contract change, failed run and alert. If a timestamp is missing from the selected timeline, use Evidence and search for R0, R1 or parcel_id.

> At nine, the reader accepted parcel IDs as numbers. At nine forty, the sender changed the field to text. At ten, the step called normalize failed. Ten minutes later, the dashboard raised the alert. That order gives us a lead, but timing alone doesn't prove the cause.

### 01:55 / Open the actual evidence

Use Overview > Read the error or open a numbered citation. Then show the structured change and run records. A masked log may hide the field name; use the structured comparison to identify parcel_id. Close the evidence panel before navigating.

> Here's the error from that failed run: the reader expected a number and received text. The change record identifies parcel ID as the field that changed. The same digits can look identical on screen but arrive in a format the reader can't accept. That's where the update stopped.

### 02:20 / Challenge the answer

Show Possible causes and Confidence. Point to one alternative. Use the live score; 84% was the recorded example. Never present it as a success probability.

> Was it a new software release? Both runs show version five. The format mismatch has stronger support because the change, run comparison and error agree. This score measures evidence support, not the probability that a fix will work.

### 02:40 / Show the safety boundary

Open Security. Point to the injection flag and masking count. Do not show private raw logs. Use the line only when the flag is present.

> One log tries to tell the agent to apply a fix. LOCUS flags it as untrusted data and keeps it out of the model's evidence.

## 02:50 - 05:00 | Would you approve this?

### 02:50 / Recommendation and target

Open Approval package. Point to contracts/parcels.yaml, Before, After and Conditional. Pause on the cited source, not the navigation bar.

> Now the question changes. What would we approve? Restarting the same reader won't make it understand text. LOCUS proposes a versioned mapping that keeps the existing reader working while adding support for text IDs. If an ID can't be preserved exactly, set it aside rather than changing it silently.

### 03:16 / Impact, risk and trade-off

Point to Confirmed, Potential and Unknown impact. Show Risks & trade-offs. The leading-zero example illustrates a risk, not a parcel observed in the case.

> The confirmed impact is stale shipment data. We don't know how many customers were affected. Here's the risk: imagine the ID zero-zero-four-two. Converting it to a number gives forty-two. We could make the dashboard look healthy while changing a parcel's identity. Holding uncertain records delays publication, but avoids that mistake.

### 03:43 / Validation, stop condition and rollback

Show Validation & rollback, then Verifier checks. Hold on Not executed. These are instructions for an engineer after review, not completed recovery tests.

> Before any trial, save the current schema and matching reader configuration. Test the old and new formats in isolation. Every ID must stay intact, every expected shipment must appear exactly once, and freshness must return within 30 minutes. If any check fails, stop, isolate the new output and restore the matching schema and reader together. None of those changes or tests has run.

### 04:16 / Make the human decision visible

Open Print / PDF to show the engineering brief; return to Human gate. Pause on all three choices. On a fresh conditional demo proposal only, a human may select Approve proposal. Enter the comment "Isolated compatibility test only. Preserve leading zeros. No deployment." Click Record decision only if that is your decision.

> I can reject this, request more investigation, or accept the proposal. I'm recording my decision on this version of the plan. I'm not authorizing LOCUS to deploy anything.

### 04:40 / End on proof

After reload, show Review history and the locked controls. Download a fresh Approval JSON. Show the decision, matching revision, applied: false and validation_status: not_performed. Hold the last frame for two seconds.

> The decision is on record. The pipeline hasn't changed. We found why the dashboard was late, explained how to test a recovery and left the final call with the engineer. LOCUS investigates. You decide.

## Live extension | One missing measurement

Allow 60-90 seconds plus inference. Include this if time permits, or run it during live judging. To keep the human gate as your final scene, insert it before the shipment walkthrough, or return to the shipment tab before recording the decision. Announce the switch explicitly.

### 01 / Generate a real signal

Use a second PowerShell terminal in the project root. These commands create a fresh, local evidence directory in the system temp folder. No database server, downloaded packages or artificial failure is required.

```powershell
$tag = [guid]::NewGuid().ToString('N').Substring(0,8)
$src = Join-Path $env:TEMP "inventory-$tag"
uv run --locked python -m tools.live_workload --out $src
Write-Host $src
```

> Let's try a different source. This local SQLite job reads our actual package inventory and estimates storage. The alert comes from the running job, not from a diagnosis we've typed in.

### 02 / Investigate and independently verify

Use New investigation > Upload > Choose folder and paste the printed folder path. Investigate. Show the failed estimate, the query and matching run ID in Evidence. If Slack is on, this is another real notification. Verify the source counts in the same terminal:

```powershell
uv run --locked python -m tools.live_workload --verify $src
```

> One package has no listed size. Think of a parcel with no weight on its label. It doesn't weigh zero; we simply don't know its weight. The safe next step is to get that measurement before trusting the total. A separate count against the original inventory checks the observation, not a fix.

The checked lock produced 140 estimates and one incomplete entry: en-core-web-sm 3.8.0. Use your actual counts. If no estimate fails, the tool writes no incident. Do not create a failure to force the story.

### 03 / If judges ask about other failure types

Open the isolated scorecard, not a slide full of provider logos. Across 25 known cases in nine families, the family matched 25/25, first affected component 20/20, and cause terms plus family and component 17/20 applicable cases. The remedy type matched 21/25. These are development regression checks, not production accuracy or proof of recovery.

## Rehearsal | Make the proof easy to see

### The three-minute cut

0:00-0:25 question and upload. 0:25-0:50 live investigation and breach. 0:50-1:30 open the error, compare runs and explain confidence. 1:30-2:00 show the proposal, impact and leading-zero risk. 2:00-2:30 validation and rollback. 2:30-3:00 human decision and fresh approval export. Cut Slack, setup footage and metrics before cutting the evidence or recovery plan.

### When a judge asks for proof

- Why trust it? Open a citation and compare the structured field change against the failed reader. Show Possible causes and one reason a competing explanation is weaker.
- Did the model run? Run details > Model review, Tool calls, Tokens and Model settings > Cached calls. Read the actual values. A fresh upload ID alone does not prove zero cache hits.
- What can I audit? Export Report JSON contains the original package, trace and responses. Approval JSON includes a matching saved decision. Print / PDF is for the engineer. Don't display unreviewed exports on camera.
- What if evidence is weak? Show the gap. On an uploaded case, Request more investigation records the request and requires a follow-up ZIP. It does not silently rerun the original upload.
- What if the model is offline? State that live inference is unavailable. Label a saved report as a recording, not a new investigation. If Slack fails, keep the report and continue; do not claim delivery.

### Optional close-up: fresh approval JSON

Download Approval JSON after the decision. To show only the important fields, copy just the incident ID after /reports/ and before any #section in the URL. Run this in PowerShell. It reads the local desk only.

```powershell
$id = Read-Host 'Incident ID from the report URL'
$a = Invoke-RestMethod "http://127.0.0.1:8080/reports/$id/approval.json"
$a | Select-Object status, applied, validation_status
$a.decision | Select-Object choice, scope, at
$null -ne $a.decision -and $a.revision -eq $a.decision.revision
```

For an approved proposal, look for DECISION_RECORDED, False, not_performed, approve, proposal and True. If you cancel instead, say "The proposal is waiting for review" and show the pending status. Never claim an approval you didn't record.

### Backup case: Harbor 27

If judges ask about a silent failure, upload incidents/harbor-27. Nine arrivals were expected, seven landed despite a successful sync. At 08:00:12 the first page ended at ID 604. A time-only resume skipped 605 and 606. Show the proposed two-key cursor, the offline projection and the requirement that a second replay add no duplicates. The projection is not an executed recovery.
