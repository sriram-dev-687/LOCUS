"""Input compatibility and trust-boundary regression checks."""

import base64
import io
import json
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from connectors.discovery import DiscoveryBundle
from connectors.transport import fetch_snapshot, unpack_zip
from core.graph import run
from core.llm import settings
from ui import app as web


def archive(name, body):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as z:
        z.writestr(name, body)
    return buffer.getvalue()


@pytest.mark.parametrize(
    "name",
    [
        "../escape.log",
        "x/../../x.json",
        "C:/test.csv",
        "x.exe",
        "nested.zip",
        r"..\log.txt",
        "AUX.txt",
    ],
)
def test_archive_boundary(name):
    with pytest.raises(ValueError):
        unpack_zip(archive(name, "safe"))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("pipe.csv", "service,event_time,state\nbilling,2026-01-01T00:00:00Z,firing"),
        (
            "pipe.tsv",
            "service\tevent_time\tstate\nbilling\t2026-01-01T00:00:00Z\tfiring",
        ),
        (
            "incident.yaml",
            "payload:\n  alerts:\n    - service: billing\n      state: firing",
        ),
        ("incident.ndjson", '{"service":"billing","state":"firing"}\n'),
        ("signal.json", '{"data":{"incident":{"service":"billing","state":"firing"}}}'),
        ("trace.log", "2026-01-01T00:00:00Z ERROR [billing] checkout failed"),
    ],
)
def test_discovery(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding="utf8")
    row = DiscoveryBundle(path).list_alerts()[0]
    assert row.locator.startswith(name + "#")
    assert json.loads(row.raw)["component"] == "billing"


def test_untrusted_documents(tmp_path):
    for name, body in [
        ("input.yaml", "a: &a [1]\nb: *a"),
        ("input.yaml", "!!python/object:x {}"),
        ("alert.json", "{}"),
        ("input.csv", "a,b\nc"),
    ]:
        file = tmp_path / name
        file.write_text(body)
        with pytest.raises(ValueError):
            DiscoveryBundle(file).list_alerts()


def test_disabled_export(monkeypatch):
    monkeypatch.setenv("LOCUS_EXPORT_URL", "http://example.org")
    with pytest.raises(ValueError):
        fetch_snapshot("demo")
    with pytest.raises(ValueError):
        fetch_snapshot("../test")


def test_isolated_run_refuses_cache_and_existing_output(tmp_path, monkeypatch):
    source = tmp_path / "sample"
    source.mkdir()
    out = tmp_path / "results"
    monkeypatch.setenv("LOCUS_RESPONSE_CACHE", str(tmp_path))
    with pytest.raises(ValueError, match="live inference"):
        run(source, out, isolated=True)
    assert not out.exists()
    monkeypatch.delenv("LOCUS_RESPONSE_CACHE")
    monkeypatch.delenv("LOCUS_CACHE_ONLY", raising=False)
    (out / source.name).mkdir(parents=True)
    with pytest.raises(FileExistsError):
        run(source, out, isolated=True)


def test_isolated_signal_does_not_inherit_demo_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_URL", "http://127.0.0.1:1/api/chat")
    monkeypatch.delenv("LOCUS_RESPONSE_CACHE", raising=False)
    monkeypatch.delenv("LOCUS_CACHE_ONLY", raising=False)
    source = tmp_path / "inputs"
    source.mkdir()
    (source / "alert.json").write_text(
        '{"service":"shipments","category":"freshness","status":"firing"}'
    )
    p = run(source, tmp_path / "out", isolated=True)
    assert not any(e.locator == "org_context.yaml" for e in p.evidence)
    assert p.summary.why == "Cause unresolved"


def test_ollama_outage(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_URL", "http://127.0.0.1:1/api/chat")
    from core.graph import ROOT

    p = run(ROOT / "incidents/shipment-delay", tmp_path / "out")
    assert p.usage.inference == "unavailable" and p.usage.tokens_out == 0
    assert p.remediation.type == "escalate"
    assert "Model review unavailable" in p.root_cause.missing_evidence
    assert p.summary.why == "Cause unresolved"


def test_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "other")
    with pytest.raises(ValueError):
        settings({})


def test_api_zip_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "out")
    monkeypatch.setattr(web, "INPUT", tmp_path / "inputs")
    client = TestClient(web.app)
    data = archive(
        "incident/worker.log", "2026-01-01T00:00:00Z ERROR [billing] timeout"
    )
    response = client.post(
        "/incidents/stream",
        json={
            "incident_id": "archive",
            "files": [
                {"name": "incident.zip", "content": base64.b64encode(data).decode()}
            ],
        },
    )
    assert json.loads(response.text.splitlines()[-1]) == {"report": "/reports/archive"}
    result = client.get("/reports/archive/package.json").json()
    assert result["usage"]["inference"] == "completed"
    assert result["detection"]["first_affected_component"] == "billing"
    assert "incident/worker.log" in client.get("/reports/archive").text
