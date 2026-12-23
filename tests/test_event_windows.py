"""Local transport contracts, never live Google credentials or model substitutes."""

import json
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from connectors import gcp_logging
from connectors.gcp_logging import ENDPOINT, GCPLogging, read_window, window
from core.gateway import Gateway
from ui import app as web


def test_scoped_logging_query():
    end = datetime(2026, 1, 1, tzinfo=UTC)
    query = window("sample-project", "us-east1", "orders", end, 10)
    assert query["resourceNames"] == ["projects/sample-project"]
    assert "2025-12-31T23:50:00" in query["filter"]
    assert 'service_name="orders"' in query["filter"]
    for service, minutes in [('orders" OR true', 5), ("orders", 61)]:
        with pytest.raises(ValueError):
            window("sample-project", "us-east1", service, end, minutes)


def test_empty_continuation_and_repeated_page(monkeypatch):
    # Test the HTTP boundary only. No model or incident outcome is supplied.
    import httpx

    pages = iter([{"nextPageToken": "next"}, {"entries": [{"textPayload": "ok"}]}])
    requests = []

    class Page(httpx.Response):
        def iter_content(self, size):
            return self.iter_bytes(size)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

    def post(url, **options):
        assert url == ENDPOINT and not options["allow_redirects"]
        requests.append(options["json"])
        return Page(200, json=next(pages, {"nextPageToken": "same"}))

    with httpx.Client() as client:
        monkeypatch.setattr(client, "post", post)
        assert read_window(client, {}) == [{"textPayload": "ok"}]
        assert requests == [{}, {"pageToken": "next"}]
        with pytest.raises(ValueError, match="continuation"):
            read_window(client, {})


@pytest.fixture
def forwarder(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "reports")
    monkeypatch.setattr(web, "INPUT", tmp_path / "inputs")
    return TestClient(web.app, headers={"Content-Type": "application/x-ndjson"})


@pytest.mark.parametrize("unavailable", [False, True])
def test_cloud_snapshot_gateway(tmp_path, monkeypatch, unavailable):
    auth = pytest.importorskip("google.auth")
    from google.auth.credentials import AnonymousCredentials

    source = tmp_path / "source"
    source.mkdir()
    (source / "alert.json").write_text('{"service":"checkout","status":"firing"}')
    adapter = GCPLogging(source, {})
    gateway = Gateway(adapter, tmp_path / "reports", "checkout-window")
    gateway.call("list_alerts")
    reads = []

    def entries(session, query):
        reads.append(query)
        if unavailable:
            raise TimeoutError()
        return [
            {
                "textPayload": "temporary outage",
                "severity": "ERROR",
                "resource": {"labels": {"service_name": "checkout"}},
            }
        ]

    monkeypatch.setattr(auth, "default", lambda **_: (AnonymousCredentials(), None))
    monkeypatch.setattr(gcp_logging, "read_window", entries)
    logs = gateway.call("read_logs")
    assert gateway.call("search_logs", needle="outage") == logs
    assert len(reads) == 1
    if unavailable:
        assert not logs and adapter.gaps
    else:
        assert not adapter.gaps
        assert logs[0].locator == "gcp/logs.jsonl#0"
        assert json.loads(logs[0].excerpt)["component"] == "checkout"


def test_bad_windows_never_start_an_investigation(forwarder):
    url = "/events/stream-case"
    for body in (b"", b'{"msg":"partial"', b"[]", b"{}\n", b"\xff"):
        assert forwarder.post(url, content=body).status_code == 400
    assert forwarder.post(url, content=b'{"status":"ok"}\n' * 2001).status_code == 413
    assert (
        forwarder.post(
            url, content=b"{}", headers={"origin": "https://example.org"}
        ).status_code
        == 403
    )
    assert not web.OUT.exists()


def test_window_streams_progress_and_abstains_on_one_unfamiliar_signal(forwarder):
    url = "/events/stream-case"
    body = json.dumps(
        {
            "timestamp": "2026-01-01T12:00:00Z",
            "resource": {"labels": {"service_name": "balance-reader"}},
            "severity": "ERROR",
            "jsonPayload": {"message": "Unexpected boundary", "run_id": "read-47"},
            "httpRequest": {"status": 503},
        }
    ).encode()
    result = forwarder.post(url, content=iter([body[:40], body[40:]]))
    updates = [json.loads(line) for line in result.text.splitlines()]
    assert updates[0]["stage"] == "OBSERVE_DETECT"
    assert updates[-1] == {"report": "/reports/stream-case"}
    package = forwarder.get("/reports/stream-case/report.json").json()["package"]
    assert package["summary"]["where"] == "balance-reader"
    assert package["summary"]["why"] == "Cause unresolved"
    assert package["root_cause"]["missing_evidence"]
    assert not package["remediation"]["applied"]
    assert package["status"] == "AWAITING_HUMAN_DECISION"
    assert any(
        json.loads(e["excerpt"]).get("status_code") == 503
        for e in package["evidence"]
        if e["source"] == "read_logs"
    )
    assert forwarder.post(url, content=body).status_code == 409
