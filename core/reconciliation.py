"""Locate incomplete outputs independently of process exit status.

Only join explicit dependencies in the same snapshot. A count imbalance
locates a boundary; it does not explain the mechanism on its own.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import timedelta

from .correlate import GOOD, Event, cite
from .models import Hypothesis
from .observations import Finding


def single(rows):
    first = next(rows, None)
    return first if next(rows, None) is None else None


def count(value):
    return type(value) is int and 0 <= value <= 10**15


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[\w.:-]{1,96}", value)


def parent(run):
    parents = run.data.get("upstream")
    if isinstance(parents, list) and len(parents) == 1 and identifier(parents[0]):
        return parents[0]
    return None


@dataclass
class Balance:
    source: Event
    writer: Event
    audit: Event
    observations: list[Event]
    finding: Finding | None = None
    comparisons: dict = field(default_factory=dict)
    check: str = "Compare source IDs, received IDs, rejected rows and committed IDs for this snapshot."

    @property
    def expected(self):
        return self.audit.data["expected"]

    @property
    def actual(self):
        return self.audit.data["observed"]

    @property
    def summary(self):
        summary = (
            f"{self.writer.component} reported success but wrote {self.actual} of "
            f"{self.expected} expected records for {self.audit.data['snapshot']}. "
            f"{self.audit.component} detected the shortfall of {self.expected - self.actual}."
        )
        if self.counters:
            received, discards = self.counters
            summary += f" The writer received {received} and discarded {discards}."
        return summary

    @property
    def counters(self):
        data = self.writer.data
        received, discards = data.get("rows_read"), data.get("rows_discarded")
        if count(received) and count(discards) and received - discards == self.actual:
            return received, discards
        return None

    @property
    def records(self):
        return [self.source, self.writer, self.audit]

    def support(self):
        return [e.item for e in [*self.observations, *self.records]]

    def alternatives(self):
        """Rule out a loss stage only after the full ID sets and counts agree."""
        if not self.comparisons:
            return []
        received = self.comparisons["received_count"]
        discarded = self.comparisons["discarded_count"]
        alternatives = [
            (
                "source_shortfall",
                "The source supplied too few distinct IDs",
                f"The source manifest contains all {self.expected} distinct IDs.",
            )
        ]
        if received == self.actual and not discarded:
            alternatives.append(
                (
                    "post_read_loss",
                    "The writer discarded records after reading them",
                    f"The destination contains every one of the {received} IDs read. The writer discarded none.",
                )
            )
        elif received == self.expected:
            alternatives.append(
                (
                    "read_loss",
                    "The reader skipped source records",
                    f"All {received} source IDs reached the writer. The loss occurred after reading.",
                )
            )
        return [
            Hypothesis(
                id=key,
                claim=claim,
                status="rejected",
                predictions=[reason],
                evidence=[cite(item) for item in self.support()],
            )
            for key, claim, reason in alternatives
        ]

    def confirm(self, mechanism, reason, prediction, proposal, observations):
        self.observations = observations
        self.finding = Finding(
            Hypothesis(
                id=mechanism,
                claim=reason,
                status="confirmed",
                predictions=[self.summary, prediction],
                evidence=[cite(item) for item in self.support()],
            ),
            "code change" if mechanism == "cursor_gap" else "escalate",
            proposal
            + f" Reprocess {self.audit.data['snapshot']} idempotently after review; "
            f"verify all {self.expected} distinct source IDs exactly once before release.",
        )


def reconcile(c):
    audit = c.bad
    if not (c.real and audit and c.seed.when and c.node == c.seed.component):
        return None
    snapshot = audit.data.get("snapshot")
    expected, actual = audit.data.get("expected"), audit.data.get("observed")
    if not (
        identifier(snapshot)
        and count(expected)
        and count(actual)
        and expected > actual
        and parent(audit)
        and len(c.competing_roots) <= 1
    ):
        return None
    runs = [
        e
        for e in c.events
        if e.source == "get_run_history"
        and e.data.get("snapshot") == snapshot
        and e.when
        and e.when <= c.seed.when
    ]
    writer = single(e for e in runs if e.component == parent(audit))
    if not writer or not parent(writer):
        return None
    source = single(e for e in runs if e.component == parent(writer))
    if not (
        source
        and len({source.component, writer.component, audit.component}) == 3
        and source.status in GOOD
        and writer.status in GOOD
        and audit.when - timedelta(hours=24) <= source.when <= writer.when <= audit.when
        and count(source.data.get("row_count"))
        and source.data["row_count"] == expected
        and count(writer.data.get("rows_written"))
        and writer.data["rows_written"] == actual
        and identifier(writer.data.get("run_id"))
        and single(e for e in runs if e.component == audit.component) is audit
    ):
        return None
    for e in c.local:
        if (
            e.source == "get_metrics"
            and e.when
            and e.when <= c.seed.when
            and e.data.get("snapshot") == snapshot
            and (
                e.data.get("row_count", actual) != actual
                or e.data.get("expected_rows", expected) != expected
            )
        ):
            return None
    logs = [
        e
        for e in c.events
        if e.source == "read_logs"
        and e.when
        and source.when <= e.when <= c.seed.when
        and e.component in {source.component, writer.component, audit.component}
    ]
    balance = Balance(source, writer, audit, [])
    if balance.counters:
        received, discards = balance.counters
        if received < expected and not discards:
            balance.check = "Inspect extraction boundaries and source visibility: the shortfall predates the write."
        elif received == expected:
            balance.check = "Check the writer's rejection records and discard policy against the missing source IDs."
        elif received < expected:
            balance.check = "Investigate both stages: some rows were not read and others were discarded after reading."
    elif "rows_read" in writer.data and "rows_discarded" in writer.data:
        balance.check = (
            "Resolve conflicting rows_read, rows_discarded and rows_written counters."
        )
        return balance
    if len(logs) > 256 or any(len(e.item.excerpt) > 8192 for e in logs):
        balance.check = "Narrow the snapshot to one execution and supply a bounded ID reconciliation."
        return balance
    balance.observations = [
        e
        for e in logs
        if e.data.get("snapshot", snapshot) == snapshot
        and (
            e.component != writer.component
            or e.data.get("run_id") == writer.data["run_id"]
        )
    ][:7]
    _explain(balance, logs)
    return balance


def message(e):
    text = e.data.get("message")
    return text if isinstance(text, str) else ""


def ids(text):
    return (
        [int(x) for x in re.findall(r"\d+", text)]
        if re.fullmatch(r"\s*(?:\d{1,15}\s*(?:,\s*\d{1,15}\s*)*)?", text)
        else None
    )


_TIME = r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d"
_PAGE = re.compile(
    rf"(\S+) request (\d{{1,5}}) after=({_TIME})Z(?: last_id=\d{{1,15}})? "
    rf"status=200 ids=\[([^\]]*)\] last_time=({_TIME})Z",
    re.IGNORECASE,
)
_TOTAL = re.compile(
    r"\breceived (\d{1,15}), discarded (\d{1,15}), committed (\d{1,15})\.?$",
    re.IGNORECASE,
)
# Recognize a deliberately narrow query shape. Never execute input SQL.
_CURSOR = re.compile(
    r"select (\w+), (\w+) from (\w+) where \2 > :\w+ "
    r"order by \2, \1 limit ([1-9]\d{0,4});?",
    re.IGNORECASE,
)


def _explain(b, logs):
    snapshot = b.audit.data["snapshot"]
    reader = [
        e
        for e in logs
        if e.component == b.writer.component
        and e.data.get("run_id") == b.writer.data["run_id"]
        and e.when <= b.writer.when
    ]
    total = single(e for e in reader if _TOTAL.search(message(e)))
    if not total:
        return
    received, discarded, committed = map(int, _TOTAL.search(message(total)).groups())
    if (
        committed != b.actual
        or received != committed + discarded
        or b.writer.data.get("rows_read", received) != received
        or b.writer.data.get("rows_discarded", discarded) != discarded
    ):
        b.check = "Resolve conflicting receive, discard and commit totals before assigning a cause."
        return
    if received == b.expected and discarded:
        b.check = "Inspect pre-write rejection rules and compare excluded IDs against the destination."
    elif received == b.actual:
        b.check = "Compare extraction boundaries with the complete source ID list; all received rows were committed."
    else:
        return
    manifest = single(
        e
        for e in logs
        if e.component == b.source.component
        and e.when <= b.writer.when
        and "times and ids:" in message(e).lower()
    )
    dest = single(
        e
        for e in logs
        if e.component == b.audit.component
        and e.data.get("run_id") == b.audit.data.get("run_id")
        and "destination ids" in message(e).lower()
    )
    if not manifest or not dest or not identifier(b.audit.data.get("run_id")):
        return
    if (
        manifest.data.get("snapshot", snapshot) != snapshot
        or dest.data.get("snapshot", snapshot) != snapshot
        or manifest.data.get("run_id", b.source.data.get("run_id"))
        != b.source.data.get("run_id")
    ):
        return
    if not (
        manifest.data.get("snapshot") == snapshot
        or re.search(rf"(?<![\w.-]){re.escape(snapshot)}(?![\w.-])", message(manifest))
    ):
        return
    for e in [*reader, dest]:
        explicit = re.search(r"\bsnapshot ([\w.:-]+)[,;]", message(e), re.IGNORECASE)
        if e.data.get("snapshot", snapshot) != snapshot or (
            explicit and explicit[1] != snapshot
        ):
            return
    times = re.findall(rf"({_TIME})=([\d, ]+)", message(manifest))
    entries = []
    for time, group in times:
        group_ids = ids(group)
        if not group_ids:
            return
        entries.extend((time, key) for key in group_ids)
    entries.sort()
    source_ids = {key for _, key in entries}
    match = re.search(
        r"destination ids\s*[:=]?\s*\[([^\]]*)\]", message(dest), re.IGNORECASE
    )
    output = ids(match[1]) if match else None
    if (
        len(entries) != b.expected
        or len(source_ids) != b.expected
        or output is None
        or len(output) != b.actual
        or len(set(output)) != b.actual
        or not set(output) < source_ids
    ):
        return
    pages = [
        e for e in reader if re.search(r"\brequest \d+", message(e), re.IGNORECASE)
    ]
    if (
        not pages
        or not manifest.when
        <= pages[0].when
        <= pages[-1].when
        <= total.when
        <= dest.when
    ):
        return
    fetched = []
    boundaries = []
    for number, page in enumerate(pages, 1):
        if discarded:
            # A pre-write loss is checkable from returned IDs even if the
            # request cursor itself was redacted.
            row = re.fullmatch(
                r"(\S+) request (\d{1,5}) (?:<PERSON>|[^[]*status=200) ids=\[([^\]]*)\](?: last_time=\S+)?",
                message(page),
                re.IGNORECASE,
            )
        else:
            row = _PAGE.fullmatch(message(page))
        if not row or row[1] != snapshot or int(row[2]) != number:
            return
        batch = ids(row[3] if discarded else row[4])
        if batch is None:
            return
        fetched.extend(batch)
        if not discarded:
            boundaries.append((row[3], batch, row[5]))
    if (
        len(fetched) != received
        or len(set(fetched)) != received
        or not set(fetched) <= source_ids
    ):
        return
    lost = sorted(source_ids - set(output))
    if not set(output) <= set(fetched):
        return
    b.comparisons = {
        "source_count": b.expected,
        "received_count": received,
        "discarded_count": discarded,
        "committed_count": committed,
        "missing_before_read_completed": sorted(source_ids - set(fetched))[:8],
        "missing_after_read_completed": sorted(set(fetched) - set(output))[:8],
    }
    names = ", ".join(map(str, lost[:8])) + (" and others" if len(lost) > 8 else "")
    observations = [manifest, *pages, total, dest]
    b.observations = observations
    if discarded:
        excluded = single(
            e
            for e in reader
            if re.search(r"\bfilter excluded ids=", message(e), re.IGNORECASE)
        )
        if not excluded or not pages[-1].when <= excluded.when <= total.when:
            return
        match = re.search(
            r"\bfilter excluded ids=\[([^\]]*)\]", message(excluded), re.IGNORECASE
        )
        removed = ids(match[1]) if match else None
        if not removed or sorted(removed) != lost:
            return
        if excluded != total:
            observations.insert(-1, excluded)
        b.confirm(
            "write_filter",
            f"{b.writer.component} read all {received} records, then a pre-write filter excluded IDs {names}.",
            "The excluded set exactly matches the missing destination IDs.",
            "Review the filter and confirm whether these exclusions are intentional before adjusting the policy.",
            observations,
        )
        return
    if set(fetched) != set(output):
        return
    query = single(
        e for e in reader if re.search(r"\bselect\b", message(e), re.IGNORECASE)
    )
    if not query or query.when > pages[0].when:
        return
    sql = re.split(r"\b(?=select\b)", message(query), maxsplit=1, flags=re.IGNORECASE)[
        -1
    ]
    parsed = _CURSOR.fullmatch(" ".join(sql.split()))
    if (
        not parsed
        or parsed[3].casefold() != b.source.component.casefold()
        or parsed[1] == parsed[2]
    ):
        return
    size = int(parsed[4])
    config = b.writer.data.get("config", {})
    if not isinstance(config, dict) or config.get("page_size", size) != size:
        return
    # Reconstruct every response, including the final short page. The
    # ordered-pair cursor would instead continue through the tied group.
    cursor = boundaries[0][0]
    if entries[0][0] <= cursor or len(boundaries[-1][1]) >= size:
        return
    ties = []
    splits = []
    for index, (after, batch, last) in enumerate(boundaries):
        predicted = [(time, key) for time, key in entries if time > cursor][:size]
        if (
            after != cursor
            or [key for _, key in predicted] != batch
            or not predicted
            or predicted[-1][0] != last
            or (index < len(boundaries) - 1 and len(batch) != size)
        ):
            return
        cursor = last
        remaining = [(t, k) for t, k in entries if t == last and k > predicted[-1][1]]
        ties.extend(remaining)
        if remaining:
            splits.append((index + 1, predicted[-1], remaining))
    if not ties or sorted(k for _, k in ties) != lost:
        return
    page_no, (boundary, last_key), skipped = splits[0]
    # Test the proposed repair over the same immutable ordered key set.
    # The next lexicographic page must include the first otherwise lost ID.
    repaired = [
        (time, key) for time, key in entries if (time, key) > (boundary, last_key)
    ][:size]
    if not repaired or repaired[0] != skipped[0]:
        return
    # A bounded projection over the frozen manifest, not a production query.
    projected = []
    start = 0
    while start < len(entries):
        page = entries[start : start + size]
        projected.extend(key for _, key in page)
        start = bisect_right(entries, page[-1])
    if len(projected) != len(source_ids) or set(projected) != source_ids:
        return
    split_ids = ", ".join(str(k) for _, k in skipped[:8])
    b.comparisons.update(
        {
            "page_boundary": [boundary, last_key],
            "excluded_at_boundary": [k for _, k in skipped[:8]],
            "actual_next_page_ids": boundaries[page_no][1][:10],
            "next_page_if_both_sort_keys_used": [k for _, k in repaired[:10]],
            "reconstructed_pages_match_all_responses": True,
            "projected_distinct_count": len(projected),
            "projected_page_count": (len(projected) + size - 1) // size,
        }
    )
    b.confirm(
        "cursor_gap",
        f"{b.writer.component} skipped IDs {names} during pagination. Page {page_no} ended at ID "
        f"{last_key} at {boundary} UTC. The next query required {parsed[2]} > {boundary}. "
        f"IDs {split_ids} have that same timestamp, so they were excluded even though their "
        f"{parsed[1]} values follow {last_key}.",
        f"Using both sort keys would resume at ID {repaired[0][1]} instead. All {received} returned records were committed; none were discarded.",
        f"Resume on the ordered pair ({parsed[2]}, {parsed[1]}) using both last values, not an inclusive time comparison.",
        [manifest, query, *pages, total, dest],
    )
