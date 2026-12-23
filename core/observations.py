"""Direct failure mechanisms that do not imply a recent deployment."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .correlate import BAD, cite
from .models import Action, Hypothesis

QUALITY_ERRORS = {
    "orphan_keys": r"orphan|reference|foreign key",
    "future_dates": r"future|timestamp|date range",
    "missing_keys": r"missing|required key",
    "negative_weights": r"negative|below zero",
    "currency_errors": r"currency",
    "nulls": r"\bnulls?\b",
}


@dataclass(frozen=True)
class Finding:
    hypothesis: Hypothesis
    action: Action
    proposal: str
    corroboration: str = ""


class ComparisonLimit(Exception):
    """Too many plausible pairs for a bounded direct-failure check."""


def errors(c):
    if not c.seed.when:
        return []
    return [
        e
        for e in c.local
        if e.source == "read_logs"
        and e.status in BAD
        and e.when
        and c.seed.when - timedelta(hours=24) <= e.when <= c.seed.when
        and (not c.good or e.when > c.good.when)
        and (
            not c.bad
            or not e.data.get("run_id")
            or not c.bad.data.get("run_id")
            or e.data["run_id"] == c.bad.data["run_id"]
        )
        and isinstance(e.data.get("message"), str)
        and e.data["message"].strip()
    ]


def _quota(row):
    return any(
        key.startswith("requested_")
        and type(value) in (int, float)
        and type(limit := row.get("limit_" + key[10:])) in (int, float)
        and value > limit >= 0
        for key, value in row.items()
    )


def _change_failure(c, family, logs, metrics):
    """Use the actual rejection or matching code hunk, not just a deployment date."""
    if c.good and c.bad:
        return None
    matches = []
    for change in c.changes:
        kind = change.data.get("kind")
        note = str(change.data.get("message", ""))
        if (
            family == "pipeline"
            and kind == "schedule"
            and re.search(r"\bpause(?:d)?\b", note, re.IGNORECASE)
        ):
            for metric in metrics:
                if (
                    metric.when >= change.when
                    and metric.data.get("sla_breached") is True
                    and metric.data.get("active_runs") == 0
                ):
                    matches.append(
                        (
                            "The schedule was paused and no runs were active at the SLA breach",
                            [change, metric],
                            "config change",
                            "Check the backfill status and review resuming the schedule.",
                        )
                    )
        for log in logs:
            if change.when > log.when:
                continue
            message = log.data["message"].casefold()
            if (
                family == "contract"
                and kind == "schema"
                and re.search(r"expected\b.{1,60}\b(?:got|received)\b", message)
            ):
                matches.append(
                    (
                        "The consumer rejected an incompatible field type after the schema change",
                        [change, log],
                        "code change",
                        "Compare writer and reader types and restore a compatible format.",
                    )
                )
            if (
                family == "api"
                and kind == "config"
                and log.data.get("status_code") == 429
            ):
                delta = re.search(
                    r"\bfrom (\d{1,12}) to (\d{1,12})\b", note, re.IGNORECASE
                )
                if (
                    delta
                    and int(delta[2]) > int(delta[1])
                    and re.search(
                        r"parallelism|in-flight|concurrency",
                        note + " " + str(change.data.get("target", "")),
                        re.IGNORECASE,
                    )
                ):
                    matches.append(
                        (
                            f"Requests were rate limited (429) after concurrency increased from {delta[1]} to {delta[2]}",
                            [change, log],
                            "config change",
                            "Review the prior concurrency setting and respect the service retry interval.",
                        )
                    )
            if (
                family == "application"
                and log.data.get("frames")
                and any(
                    h.get("patch")
                    and {log.item.id, change.item.id} <= set(h["evidence"])
                    for h in getattr(c, "code", [])
                )
            ):
                matches.append(
                    (
                        "The exception occurred in a function modified by the preceding commit",
                        [change, log],
                        "code change",
                        "Review the failing function and test the proposed reversal.",
                    )
                )
    if not matches or len({pair[0].item.id for _, pair, _, _ in matches}) != 1:
        return None
    reason, proof, action, proposal = matches[0]
    return Finding(
        Hypothesis(
            id="observed_failure",
            claim=reason,
            status="confirmed",
            predictions=[
                "A matching change preceded the failure",
                "A separate observation shows the failure mechanism",
            ],
            evidence=[cite(e.item) for e in proof],
        ),
        action,
        proposal,
    )


def _separate(a, b):
    return (
        a.item.locator.partition("#")[0] != b.item.locator.partition("#")[0]
        and a.item.hash != b.item.hash
        and not a.item.quarantined
        and not b.item.quarantined
    )


def _linked_records(c, family, logs):
    """Cross-check typed exports against a different telemetry feed, not a log count."""
    for log in logs:
        data = log.data
        msg = data["message"].casefold()
        if (
            family == "api"
            and data.get("http_status") == 503
            and "maintenance in progress" in msg
        ):
            for request in logs:
                if (
                    _separate(log, request)
                    and request.data.get("status_code") == 503
                    and "retry-after" in request.data["message"].casefold()
                    and log.when <= request.when <= log.when + timedelta(minutes=10)
                ):
                    yield (
                        "The provider reported maintenance during HTTP 503 failures",
                        "A separate client request returned 503 with a retry interval",
                        [log, request],
                        "wait",
                        "Check the provider status and respect the retry interval before checking recovery.",
                        "provider status",
                    )
                    break
        body = data.get("body")
        if (
            family == "api"
            and data.get("status_code") == 410
            and isinstance(body, dict)
            and body.get("reason") == "END_OF_LIFE"
        ):
            version = re.search(
                r"\b(v\d{1,4}) retired\b", str(body.get("detail", "")).lower()
            )
            if not version:
                continue
            for request in c.all_events:
                if (
                    request.source == "read_logs"
                    and _separate(log, request)
                    and request.component in (c.node, "unknown")
                    and request.when == log.when
                    and re.match(
                        rf"^(?:GET|POST|PUT|PATCH|DELETE) /{version[1]}/\S+ 410\b",
                        str(request.data.get("message", "")),
                    )
                ):
                    yield (
                        f"The provider retired the {version[1]} endpoint (HTTP 410)",
                        "The access log records the same API version and status at the response time",
                        [log, request],
                        "code change",
                        "Check the replacement API contract and validate the client migration.",
                        "provider response",
                    )
                    break
        cert = data.get("client_cert")
        if family == "auth" and isinstance(cert, dict) and "certificate expired" in msg:
            try:
                expiry = datetime.fromisoformat(str(cert.get("notAfter")))
            except ValueError:
                continue
            serial = str(cert.get("serial", ""))
            if (
                not expiry.tzinfo
                or expiry >= log.when
                or not re.fullmatch(r"[a-fA-F0-9:]{4,64}", serial)
            ):
                continue
            for peer in c.all_events:
                text = str(peer.data.get("message", ""))
                if (
                    peer.source == "read_logs"
                    and _separate(log, peer)
                    and (not peer.when or peer.when <= c.seed.when)
                    and re.search(rf"\bpeer={re.escape(c.node)}\s", text)
                    and re.search(rf"\bserial[= ]{re.escape(serial)}(?:\s|$)", text)
                    and "certificate expired" in text.lower()
                ):
                    yield (
                        "The client certificate expired before the TLS handshake failed",
                        "The gateway rejected the same peer and certificate serial",
                        [log, peer],
                        "config change",
                        "Review certificate renewal and verify the TLS handshake before resuming traffic.",
                        "certificate metadata",
                    )
                    break
        if (
            family == "quality"
            and c.node != c.seed.component
            and re.search(r"\bfailed on [1-9]\d* of \d+ records\b", msg)
        ):
            link = next(
                (
                    e
                    for e in c.events
                    if e.component == c.seed.component
                    and e.data.get("origin") == "openlineage"
                    and e.when
                    and e.when <= log.when
                    and e.data.get("upstream") == [c.node]
                    and _separate(log, e)
                ),
                None,
            )
            blocked = next(
                (
                    e
                    for e in c.events
                    if e.component == c.seed.component
                    and e.status in BAD
                    and e.source == "read_logs"
                    and e.when
                    and log.when <= e.when <= c.seed.when
                    and "blocked by upstream validation"
                    in str(e.data.get("message", "")).lower()
                ),
                None,
            )
            if link and blocked:
                yield (
                    "An upstream data validation failure blocked the dependent job",
                    "A separate lineage record links the failed input to the blocked consumer",
                    [log, link, blocked],
                    "data correction",
                    "Isolate the rejected records and recheck the input before releasing dependent results.",
                    "lineage",
                )


def direct_failure(c, family):
    """Require a dated local error plus a separate matching measurement or run."""
    if not c.real or not c.seed.when or c.node == "unknown":
        return None
    logs = errors(c)
    metrics = [
        e
        for e in c.local
        if e.source == "get_metrics"
        and e.when
        and e.when <= c.seed.when
        and (not c.good or e.when > c.good.when)
        and (e.status in BAD or e.data.get("anomaly") is True)
    ]
    # Bound cross-source joins, not intake: all records remain in the ledger.
    if not logs and not c.changes:
        return None
    pairs = len(logs) * len(metrics) + len(c.changes) * (len(logs) + len(metrics))
    if (
        not (c.good and c.bad)
        and not c.changes
        and family in {"api", "auth", "quality"}
    ):
        pairs += len(logs) * len(c.all_events)
    if pairs > 500_000:
        raise ComparisonLimit
    if c.changes:
        return _change_failure(c, family, logs, metrics)
    findings = {}
    if not (c.good and c.bad) and family in {"api", "auth", "quality"}:
        for reason, proof, rows, action, proposal, kind in _linked_records(
            c, family, logs
        ):
            findings[reason] = Finding(
                Hypothesis(
                    id="observed_failure",
                    claim=reason,
                    status="confirmed",
                    predictions=["A dated local failure preceded the alert", proof],
                    evidence=[cite(e.item) for e in rows],
                ),
                action,
                proposal,
                kind,
            )
    for log in logs:
        message = log.data["message"].lower()
        nearby = [m for m in metrics if abs(m.when - log.when) <= timedelta(minutes=10)]
        paired = (
            c.bad and c.good and abs(c.bad.when - log.when) <= timedelta(minutes=10)
        )

        def record(reason, proof, evidence, action, proposal, error=log):
            findings[reason] = Finding(
                Hypothesis(
                    id="observed_failure",
                    claim=reason,
                    status="confirmed",
                    predictions=[
                        "The failing component logged this error before the alert",
                        proof,
                    ],
                    evidence=[cite(e.item) for e in [error, *evidence]],
                ),
                action,
                proposal,
            )

        if family == "quality" and paired:
            old, new = c.diff.get("data_profile", (None, None))
            if not isinstance(old, dict) or not isinstance(new, dict):
                continue
            changed = {
                k
                for k in old.keys() & new.keys()
                if old[k] != new[k] and type(new[k]) in (int, float)
            }
            matches = [
                m for m in nearby if any(m.data.get(k) == new[k] for k in changed)
            ]
            shortfall = (
                "row_count" in changed
                and type(old["row_count"]) is int
                and 0 <= new["row_count"] < old["row_count"]
                and any(m.data.get("row_count") == new["row_count"] for m in matches)
                and re.search(
                    rf"\bexpect(?:ed|s)?\s+{old['row_count']}\s+rows\b", message
                )
            )
            duplicate = "duplicate" in message and any(
                k.startswith("distinct_")
                and type(v) is int
                and type(new.get("rows")) is int
                and new["rows"] > v
                and "rows" in changed
                and old.get("rows") == old.get(k)
                for k, v in new.items()
            )
            duplicate_count = re.search(r"\b(\d+)\s+(?:duplicate|repeated)", message)
            repeated_keys = (
                "duplicates" in changed
                and old["duplicates"] == 0
                and new["duplicates"] > 0
                and any(m.data.get("duplicates") == new["duplicates"] for m in matches)
                and re.search(r"\b(?:duplicates?|repeated values)\b", message)
                and not re.search(r"\b(?:no|zero)\s+duplicates?\b", message)
                and (
                    not duplicate_count or duplicate_count[1] == str(new["duplicates"])
                )
            )
            if (
                shortfall
                or duplicate
                or repeated_keys
                or any(
                    k in QUALITY_ERRORS
                    and new[k] > 0
                    and re.search(
                        rf"(?<![\d.]){re.escape(str(new[k]))}(?![\d.])", message
                    )
                    and re.search(QUALITY_ERRORS[k], message)
                    and any(m.data.get(k) == new[k] for m in matches)
                    for k in changed
                )
            ):
                record(
                    "The input contained fewer rows than the manifest required"
                    if shortfall
                    else "The input failed a data quality check",
                    "The failed run's data profile corroborates the validation error",
                    [c.good, c.bad, *matches[:1]],
                    "data correction",
                    "Isolate the failing input, preserve a recovery copy and reconcile it with the source before reprocessing.",
                )
        if family == "infra" and re.search(
            r"\benospc\b|no space left|disk full", message
        ):
            full = [
                m
                for m in nearby
                if m.data.get("disk_percent") == 100 or m.data.get("free_bytes") == 0
            ]
            if full and "inode" not in message:
                record(
                    "The storage volume ran out of space",
                    "The volume has no free capacity",
                    full[:1],
                    "infra change",
                    "Review disk usage and provide free capacity before retrying.",
                )
            elif paired and re.search(r"inodes?\D{0,10}100\s*(?:%|percent)", message):
                record(
                    "The filesystem ran out of inodes",
                    "The same run failed while inode allocation was full",
                    [c.good, c.bad],
                    "infra change",
                    "Check file counts and inode capacity, not only free bytes.",
                )
        if family in {"api", "gcp"} and re.search(
            r"quota|rate limit|too many requests", message
        ):
            over = [
                m for m in nearby if _quota(m.data) or m.data.get("status_code") == 429
            ]
            if over:
                record(
                    "The service rejected requests above its quota",
                    "Usage exceeded the measured limit or returned 429",
                    over[:1],
                    "config change",
                    "Review the quota and throttle requests to the allowed rate before retrying.",
                )
        if not paired:
            continue
        if (
            family == "pipeline"
            and "cutoff" in message
            and "timed out" in message
            and "delivery" in message
        ):
            delivery = re.search(r"delivery at (\d\d:\d\d)", message)
            cutoff = re.search(r"cutoff (\d\d:\d\d)", message)
            if delivery and cutoff and delivery[1] > cutoff[1]:
                record(
                    "Input delivery missed the scheduled cutoff",
                    "The delivery time is later than the cutoff for the failed run",
                    [c.good, c.bad],
                    "wait",
                    "Confirm the delayed input is complete before the next scheduled run.",
                )
        if family == "gcp" and "rejected" in message:
            amounts = re.search(
                r"throughput (\d{1,12}) ([a-z]+/s).{1,50}limit (\d{1,12}) \2", message
            )
            if amounts and int(amounts[1]) > int(amounts[3]):
                record(
                    "Published throughput exceeded the service limit",
                    "The failed run reports a rejection above the stated throughput limit",
                    [c.good, c.bad],
                    "escalate",
                    "Review throughput and quota with the service owner before retrying.",
                )
        if family == "auth" and re.search(
            r"certificate expired|session expired|token expired|\bnxdomain\b", message
        ):
            record(
                "The connection was rejected",
                "The error coincides with a failed run after a successful one",
                [c.good, c.bad],
                "escalate",
                "Ask the service owner to verify identity validity and name resolution before retrying.",
            )
        if family == "api" and "410" in message and "retired" in message:
            record(
                "The provider retired the requested endpoint",
                "The run failed with a retirement response after a successful run",
                [c.good, c.bad],
                "code change",
                "Verify the supported endpoint and test the client migration against its contract.",
            )
        if (
            family in {"api", "gcp"}
            and "503" in message
            and re.search("maintenance|service disruption|regional disruption", message)
        ):
            record(
                "The provider reported a service interruption",
                "A run failed during the reported disruption",
                [c.good, c.bad],
                "wait",
                "Check provider recovery and observe the next scheduled run.",
            )
    return next(iter(findings.values())) if len(findings) == 1 else None
