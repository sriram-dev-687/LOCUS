"""Optional Cloud Run log window. Only operator-supplied scope reaches Google."""

import json
import re
from datetime import UTC, datetime, timedelta

from .discovery import DiscoveryBundle, unpack

ENDPOINT = "https://logging.googleapis.com/v2/entries:list"
READ_SCOPE = "https://www.googleapis.com/auth/logging.read"
LOG_PATH = "gcp/logs.jsonl"
MAX_PAGES = 5
PAGE_SIZE = 100
MAX_BYTES = 4 * 1024 * 1024


def window(project, region, service, until: datetime, minutes: int):
    if not (
        re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
        and re.fullmatch(r"[a-z]+-[a-z]+[0-9]+", region)
        and re.fullmatch(r"[a-z](?:[a-z0-9-]{0,47}[a-z0-9])?", service)
        and until.utcoffset() is not None
        and 1 <= minutes <= 60
    ):
        raise ValueError(
            "Specify one Cloud Run service, region and 1-60 minute window with a timezone"
        )
    end = until.astimezone(UTC)
    start = end - timedelta(minutes=minutes)
    return {
        "resourceNames": [f"projects/{project}"],
        "filter": (
            'resource.type="cloud_run_revision" '
            f'AND resource.labels.service_name="{service}" '
            f'AND resource.labels.location="{region}" '
            f'AND timestamp >= "{start.isoformat()}" AND timestamp <= "{end.isoformat()}"'
        ),
        "orderBy": "timestamp desc",
        "pageSize": PAGE_SIZE,
    }


def read_window(session, query):
    """Follow even empty continuation pages, without accepting partial windows."""
    entries = []
    remaining = MAX_BYTES
    seen = set()
    for _ in range(MAX_PAGES):
        with session.post(
            ENDPOINT, json=query, timeout=15, stream=True, allow_redirects=False
        ) as response:
            if response.status_code != 200:
                raise ValueError("Cloud Logging read failed")
            data = bytearray()
            for chunk in response.iter_content(65536):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("Cloud Logging byte limit exceeded")
                data.extend(chunk)
        page = json.loads(data)
        if not isinstance(page, dict):
            raise TypeError("Invalid Cloud Logging page")
        rows = page.get("entries", [])
        if (
            not isinstance(rows, list)
            or len(rows) > PAGE_SIZE
            or not all(isinstance(r, dict) and r for r in rows)
        ):
            raise ValueError("Invalid Cloud Logging entries")
        entries.extend(rows)
        token = page.get("nextPageToken")
        if not token:
            return entries
        if not isinstance(token, str) or token in seen:
            raise ValueError("Invalid Cloud Logging continuation")
        seen.add(token)
        query = {**query, "pageToken": token}
    raise ValueError("Cloud Logging window too broad")


class GCPLogging(DiscoveryBundle):
    """Augment a local incident with one immutable, bounded read through Gateway."""

    def __init__(self, source, query):
        super().__init__(source)
        self.query = query
        self.loaded = False

    def _read(self, tool, suffix=(), window=None, needle=None, signature=None):
        if tool == "read_logs" and not self.loaded:
            if self.index is None:
                self.index = self._scan()
            self.loaded = True
            try:
                import google.auth
                from google.auth.transport.requests import AuthorizedSession
            except ImportError:
                raise ValueError("Install the optional gcp dependency group") from None
            try:
                credentials, _ = google.auth.default(scopes=[READ_SCOPE])
                with AuthorizedSession(credentials) as session:
                    entries = read_window(session, self.query)
                logs = []
                for i, entry in enumerate(entries):
                    loc = f"{LOG_PATH}#{i}"
                    _, _, row = next(unpack(entry, "read_logs", loc))
                    logs.append((loc, row))
            except (
                google.auth.exceptions.GoogleAuthError,
                OSError,
                ValueError,
                TypeError,
                RecursionError,
            ):
                self.gaps.append(
                    "Cloud Logging read incomplete. Check ADC, log access and window size."
                )
            else:
                if not logs:
                    self.gaps.append("No Cloud Logging entries in the selected window")
                self.index["read_logs"].extend(logs)
                self.inventory.append(
                    {
                        "path": LOG_PATH,
                        "type": "json",
                        "records": len(logs),
                        "status": "indexed",
                    }
                )
        return super()._read(tool, suffix, window, needle, signature)
