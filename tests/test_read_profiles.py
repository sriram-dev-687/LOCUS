"""API contracts at the read boundary. No external systems or model responses."""

import json
from time import monotonic, time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from connectors.connections import profiles
from connectors.remote import Reader
from core.graph import ROOT
from integrations.access import Access


def read(kind, *replies):
    source = next(
        p for p in profiles(ROOT / "connections.example.yaml") if p.kind == kind
    )
    responses = iter(replies)
    paths = []

    def send(request):
        assert request.method == "GET" and not request.content
        paths.append(str(request.url))
        return httpx.Response(200, json=next(responses))

    with httpx.Client(
        base_url=source.url, transport=httpx.MockTransport(send)
    ) as client:
        rows = list(source.read(Reader(client, monotonic() + 20)))
    return rows, paths


def test_bigquery_metadata_only():
    rows, paths = read(
        "bigquery",
        {
            "jobReference": {
                "jobId": "your-job",
                "projectId": "your-project",
                "location": "US",
            },
            "statistics": {"endTime": "1767225600000"},
            "status": {"state": "DONE", "errorResult": {"message": "field missing"}},
        },
        {
            "tableReference": {
                "projectId": "your-project",
                "datasetId": "delivery",
                "tableId": "parcels",
            },
            "schema": {"fields": [{"name": "parcel", "type": "STRING"}]},
        },
    )
    assert "/jobs/your-job?" in paths[0] and "/tables/parcels?" in paths[1]
    assert all("fields=" in p and "query" not in p.partition("?")[2] for p in paths)
    assert rows[0][1]["status"] == "failed" and rows[-1][1]["schema"] == {
        "parcel": "STRING"
    }


@pytest.mark.parametrize("kind", ["github", "gitlab"])
def test_code_review_scope(kind):
    sha = "0123456789abcdef"
    patch = "@@ -1 +1 @@\n-old\n+new"
    stamp = "2026-01-01T00:00:00Z"
    if kind == "github":
        rows, paths = read(
            kind,
            {
                "commit": {"committer": {"date": stamp}, "message": "change"},
                "sha": sha,
                "files": [{"filename": "sync.py", "patch": patch}],
            },
        )
    else:
        rows, paths = read(
            kind,
            {"committed_date": stamp, "id": sha, "message": "change"},
            [{"new_path": "sync.py", "diff": patch}],
        )
    assert all(sha in p for p in paths)
    assert rows[0][0] == "list_repo_commits" and rows[0][1]["diff"] == patch


@pytest.mark.parametrize("kind", ["prometheus", "grafana"])
def test_metric_range(kind):
    envelope = {
        "status": "success",
        "data": {"resultType": "matrix", "result": [{"values": [[1767225600, "1"]]}]},
    }
    rows, paths = read(kind, envelope)
    assert "query_range" in paths[0] and rows[0][1]["value"] == 1
    assert ("/proxy/uid/" in paths[0]) == (kind == "grafana")
    envelope["data"]["result"][0]["values"][0][0] += 3600
    with pytest.raises(ValueError):
        read(kind, envelope)


def test_pod_metadata_excludes_spec_and_sibling_events():
    pod = {
        "metadata": {
            "name": "parcel-sync-worker",
            "namespace": "delivery",
            "uid": "one",
        },
        "status": {"phase": "Running"},
        "spec": {"env": "private"},
    }
    page = {
        "metadata": {},
        "items": [
            {
                "involvedObject": {"uid": "one"},
                "type": "Warning",
                "reason": "Unhealthy",
                "message": "retry",
            }
        ],
    }
    rows, paths = read("kubernetes", pod, page)
    assert "private" not in json.dumps(rows) and "fieldSelector=" in paths[-1]
    page["items"][0]["involvedObject"]["uid"] = "two"
    with pytest.raises(ValueError):
        read("kubernetes", pod, page)


def test_lineage_direction():
    node = "job:delivery:sync"
    rows, _ = read(
        "marquez",
        {
            "graph": [
                {
                    "id": node,
                    "inEdges": [{"origin": "source", "destination": node}],
                    "outEdges": [{"origin": node, "destination": "sink"}],
                }
            ]
        },
    )
    assert rows[0][1]["upstream"] == ["source"]
    assert rows[1][1]["upstream"] == [rows[0][1]["component"]]


def test_oauth_audience_expiry_and_scope(tmp_path, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    file = tmp_path / "issuer.pem"
    file.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    monkeypatch.delenv("LOCUS_MCP_TOKEN", raising=False)
    for name, value in {
        "ISSUER": "https://issuer.example",
        "AUDIENCE": "desk",
        "PUBLIC_KEY": str(file),
    }.items():
        monkeypatch.setenv("LOCUS_JWT_" + name, value)
    guard = Access(None, "mcp")
    claims = {
        "sub": "sre",
        "aud": "desk",
        "iss": "https://issuer.example",
        "exp": int(time()) + 120,
        "scope": "locus:mcp",
    }
    assert guard.valid(jwt.encode(claims, key, algorithm="RS256"))
    for invalid in [{"scope": "locus:events"}, {"exp": 1}, {"aud": "different"}]:
        assert not guard.valid(jwt.encode(claims | invalid, key, algorithm="RS256"))
