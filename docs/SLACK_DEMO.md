# Slack notifications for LOCUS

## Automatic notifications only

Keep Incoming Webhooks on and Interactivity off. Use a private channel and a fresh webhook (see section 1). Revoke any disclosed webhook and rotate any exposed signing secret. No callback, signing secret, tunnel, or Slack reviewer setup is needed for notices.

From the project root, use a fresh terminal and paste the webhook only into the hidden setup prompt:

```powershell
uv run --locked python -m core.cli slack --setup-notifications
uv run --locked python -m core.cli slack --check
uv run --locked python -m core.cli serve
```

Setup stores `LOCUS_SLACK_WEBHOOK` and `LOCUS_SLACK_AUTO_NOTIFY=1` in the private, Git-ignored `.env.slack` file. It asks before replacing a configured profile. The check is offline. Environment variables take precedence; restart the desk after changes. To disable notifications, set `LOCUS_SLACK_AUTO_NOTIFY=0` and restart.

Run a fresh investigation at `http://127.0.0.1:8080`. Each new report published by the desk's incident or local event intake queues one plain notice with the incident ID, severity, completion and no-change status. Use non-sensitive IDs. No button, URL, logs, approval action or evidence goes to Slack. Reviewers open LOCUS separately. Check the desk terminal for Slack acceptance or failure. A failed delivery does not undo the report; there is no automatic retry or durable queue.

**Stop here for automatic notifications.** Refreshing a report, recording a decision, the independent event bridge and CLI runs don't trigger this notification. Use the following sections only for manual sends or separately configured interactive reviews.

## 1. Create a private review channel

1. Create `#locus-demo` in a test Slack workspace and join the channel.
2. Open [Slack apps](https://api.slack.com/apps), choose **Create New App**, then **Pick features** or **From scratch**. Name it `LOCUS Review` and select the test workspace.
3. Select **Incoming Webhooks**, turn on **Activate Incoming Webhooks**, then **Add New Webhook to Workspace**. Select the private channel and allow the installation. Workspace policy may require an administrator.
4. Copy the webhook URL. Treat the whole URL as a password. Keep it, the signing secret and your clipboard out of the recording. Do not put them in Git, slides or chat.

## 2. Start LOCUS and create a fresh report

In PowerShell, start Ollama and ensure `qwen3:4b-instruct` is installed. Run the following from the repository root in terminal A:

```powershell
uv run --locked python -m core.cli serve
```

Keep the desk running at `http://127.0.0.1:8080`. In terminal B, also at the repository root, run:

```powershell
$case = 'demo-shipment'
if ((Test-Path "out\$case") -or (Test-Path "incidents\$case")) {
    throw 'Choose a fresh case ID, e.g. demo-shipment-b. Do not overwrite a decision.'
}
$source = Join-Path ([IO.Path]::GetTempPath()) ("locus-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $source | Out-Null
Copy-Item -Recurse 'incidents\shipment-delay' (Join-Path $source $case)
uv run --locked python -m core.cli run --isolated --incident (Join-Path $source $case)
```

This copies only the bundled example inputs, never a saved answer. The incident folder name becomes the report ID. A fresh run can differ from the recording. Alternatively, use the desk to investigate a fresh upload and set `$case` to the ID from its report URL. Do not approve it yet.

## 3. Preview, then post once

In terminal B:

```powershell
$env:LOCUS_REVIEW_URL = 'http://127.0.0.1:8080'
$report = "$env:LOCUS_REVIEW_URL/reports/$case"
Invoke-RestMethod "$report/approval.json" | Select-Object readiness,status,applied
uv run --locked python -m core.cli notify slack $case
```

Preview is local. Expect the incident ID and severity without links or buttons. The report should be pending. To use **Approve** and **Reject** directly inside Slack, skip the next command block and use section 4 instead.

For a notification and a decision in the desk, enter the webhook privately. Only the command with `--send` posts a message:

```powershell
$env:LOCUS_SLACK_WEBHOOK = [Net.NetworkCredential]::new('', (Read-Host 'Slack webhook' -AsSecureString)).Password
uv run --locked python -m core.cli notify slack $case --send
Remove-Item Env:LOCUS_SLACK_WEBHOOK
```

Show the message and open `$report` separately in the browser. Do not expose port 8080 to the internet. Review one citation, the proposed change, tests and rollback in LOCUS. Record one human decision there.

## 4. Optional: approve inside Slack

This requires a reachable HTTPS callback and a `conditional` proposal. An evidence request or monitoring plan intentionally has no Slack approval buttons. Use the same Slack app and channel as the incoming webhook.

1. Get **Signing Secret** from **Basic Information > App Credentials**. This is not the webhook URL or a bot token.
2. In Slack web, the route `app.slack.com/client/T.../C...` contains workspace and channel IDs. Copy your reviewer ID from the Slack profile menu under **Copy member ID**. Use IDs, not display names.
3. In a fresh PowerShell terminal C at the repository root, run the local setup **before** recording. Enter the new incoming webhook, channel ID, allowed member IDs and signing secret when prompted. The workspace ID comes from the webhook. The two secret prompts are hidden.

```powershell
uv run --locked python -m core.cli slack --setup
uv run --locked python -m core.cli slack --check
uv run --locked python -m core.cli slack
```

Setup stores credentials in plain text in the Git-ignored `.env.slack` at the project root. Keep that file private. This profile replaces automatic notices. Restart the desk and listener after changing profiles. The check validates configuration locally without contacting Slack.

4. Configure an authorized HTTPS reverse proxy or temporary tunnel to `http://127.0.0.1:8093` only. For example, with the official [ngrok CLI](https://ngrok.com/download) installed and already configured, run `ngrok http http://127.0.0.1:8093` in a separate terminal. Use the official binary, not an unrelated Python wrapper. Only use a trusted proxy that preserves the raw body, timestamp and signature headers. Never tunnel the desk.
5. In the Slack app, open **Interactivity & Shortcuts**, turn it on, set **Request URL** to `https://YOUR-HTTPS-HOST/slack/actions` and save. Slack expects a response in three seconds. If the tunnel URL changes, update the app before recording.
6. In terminal B, check the preview for both buttons. If they are present and you intend to post, use the final command with `--send`:

```powershell
uv run --locked python -m core.cli notify slack $case --interactive
uv run --locked python -m core.cli notify slack $case --interactive --send
```

7. Review the proposal in the desk first. In Slack, click **Approve proposal** or **Reject proposal** once and confirm. Refresh the LOCUS report. The original Slack card is not edited automatically. If Slack displays a timeout, check the live sheet before retrying.

## 5. End the recording with proof

```powershell
$sheet = Invoke-RestMethod "$report/approval.json"
$sheet | Select-Object status,applied,validation_status
$sheet.decision | Select-Object choice,scope,at
```

For an accepted change proposal, expect `DECISION_RECORDED`, `applied: False`, `validation_status: not_performed` and `scope: proposal`. The original package remains pending because the decision is stored separately. If a new run has weak evidence, show the missing records rather than forcing a proposal.

**Suggested narration:** "Dispatch sees an old count. The job rejected parcel IDs because it expected numbers and received text. Before accepting a change, I want both formats tested without losing leading zeros. Here is my decision, and here is the proof that LOCUS changed nothing."

For the interactive setup, stop the callback and tunnel with Ctrl+C after the demo. Closing the terminal does not erase `.env.slack`. A `401` means check the signing secret, clock or proxy body handling. A `403` means check the workspace, channel and reviewer IDs. A `409` means the decision or revision is no longer available; inspect the desk rather than overwriting a report.

[Slack incoming webhooks](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) | [Interactive callbacks](https://docs.slack.dev/interactivity/handling-user-interaction/) | [Request verification](https://docs.slack.dev/authentication/verifying-requests-from-slack/)
