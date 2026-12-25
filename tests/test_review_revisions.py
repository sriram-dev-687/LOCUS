"""Exercise the dashboard review boundary with disk snapshots, never live inference."""

import base64
import io
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from core.graph import ROOT
from core.models import Package
from ui import app as web
from ui import intake
from ui.revisions import revision

NAME = "shipment-delay"
URL = "/reports/" + NAME
MORE = "request_more_investigation"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "OUT", tmp_path / "out")
    monkeypatch.setattr(web, "INPUT", tmp_path / "in")
    path = web.OUT / NAME
    path.mkdir(parents=True)
    package = (ROOT / "eval/results/demo" / NAME / "package.json").read_bytes()
    (path / "package.json").write_bytes(package)
    raw = tmp_path / "uploads"
    raw.mkdir()
    monkeypatch.setenv("LOCUS_UPLOAD_TMP", str(raw))

    def unexpected_run(*args, **kwargs):
        pytest.fail("A review must not invoke inference")

    monkeypatch.setattr(web, "run", unexpected_run)
    monkeypatch.setattr(intake, "run", unexpected_run)
    p = Package.model_validate_json(package)
    with TestClient(web.app) as client:
        yield SimpleNamespace(client=client, p=p, rev=revision(p), path=path, raw=raw)


def test_review_write_once_masking_and_approval_views(desk):
    before = (desk.path / "package.json").read_bytes()
    post = desk.client.post
    url = URL + "/decision"
    data = {
        "revision": desk.rev,
        "choice": "reject",
        "reviewer": "engineer@example.invalid",
        "comment": "Check password=not-for-storage before <b>retrying</b>",
    }
    for headers in (
        {"Origin": "https://elsewhere.invalid"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        assert post(url, headers=headers, json=data).status_code == 403
    invalid = post(url, json={**data, "comment": "private text " * 200})
    assert invalid.status_code == 422 and "private text" not in invalid.text
    assert post(url, json={**data, "revision": "stale"}).status_code == 409
    assert desk.client.get(URL + "/approval.json").json()["decision"] is None
    result = post(url, headers={"Origin": "http://testserver"}, json=data)
    assert result.status_code == 200 and not result.json()["applied"]
    assert post(url, json=data).status_code == 409
    record = json.loads((desk.path / "decision.json").read_bytes())
    assert record["reviewer"] == "[MASKED]" and "[MASKED]" in record["comment"]
    assert (desk.path / "package.json").read_bytes() == before
    assert desk.client.get(URL + "/approval.json").json()["decision"] == record
    for endpoint in ("", "/approval.html"):
        view = desk.client.get(URL + endpoint)
        assert view.headers["cache-control"] == "no-store"
        assert "&lt;b&gt;retrying&lt;/b&gt;" in view.text
        assert "not-for-storage" not in view.text and "example.invalid" not in view.text
    (desk.path / "decision.json").write_text(
        json.dumps({**record, "revision": "f" * 64})
    )
    assert desk.client.get(URL + "/approval.json").status_code == 409
    assert desk.client.get(URL).status_code == 409


@pytest.mark.parametrize(
    ("readiness", "scope"),
    [
        ("observe", "monitoring"),
        ("evidence_required", "evidence_request"),
        ("ready", "proposal"),
    ],
)
def test_acceptance_is_scoped_to_review(desk, monkeypatch, readiness, scope):
    monkeypatch.setattr(
        "core.approval.build_approval",
        lambda p: {"readiness": readiness},
    )
    result = desk.client.post(
        URL + "/decision", json={"choice": "approve", "revision": desk.rev}
    )
    assert result.json()["scope"] == scope
    assert not result.json()["applied"]


def test_deeper_pass_serializes_writes_and_preserves_complete_history(
    desk, monkeypatch
):
    (web.INPUT / NAME).mkdir(parents=True)
    (desk.path / "trace.json").write_text("original trace")
    (desk.path / "blocked_actions.json").write_text("[]")
    url = URL + "/decision"
    data = {"choice": MORE, "revision": desk.rev, "reviewer": "On-call"}
    revisions = []

    def deeper(source, output, *, deeper):
        assert deeper and source == web.INPUT / NAME
        assert output != web.OUT
        assert (output / NAME / "blocked_actions.json").read_text() == "[]"
        assert (
            desk.client.post(url, json={**data, "choice": "reject"}).status_code == 409
        )
        p = desk.p.model_copy(update={"ingestion_gaps": [f"pass {len(revisions)}"]})
        (output / NAME / "package.json").write_text(
            p.model_dump_json(), encoding="utf8"
        )
        return p

    monkeypatch.setattr(web, "run", deeper)
    for _ in range(2):
        revisions.append(data["revision"])
        previous = (desk.path / "package.json").read_bytes()
        result = desk.client.post(url, json=data).json()
        assert result["investigated"] and result["report"] == URL
        assert result["reviewed_revision"] == data["revision"]
        archive = web.OUT / ".revisions" / NAME / data["revision"]
        assert (archive / "package.json").read_bytes() == previous
        assert not (desk.path / "decision.json").exists()
        assert desk.client.post(url, json=data).status_code == 409
        data["revision"] = result["revision"]

    def repeat_first(source, output, *, deeper):
        (output / NAME / "package.json").write_text(
            desk.p.model_dump_json(), encoding="utf8"
        )
        return desk.p

    monkeypatch.setattr(web, "run", repeat_first)
    assert desk.client.post(url, json=data).status_code == 409
    assert revision(web.load_package(desk.path / "package.json")) == data["revision"]
    assert (
        web.OUT / ".revisions" / NAME / desk.rev / "trace.json"
    ).read_text() == "original trace"
    assert desk.client.post(url, json={**data, "choice": "approve"}).is_success
    monkeypatch.setattr(web, "render", lambda _, **kw: json.dumps(kw["history"]))
    history = desk.client.get(URL).json()
    assert [row["revision"] for row in history] == [*revisions, data["revision"]]
    assert all(isinstance(row["summary"], str) for row in history)


def test_failed_pass_does_not_publish_partial_output(desk, monkeypatch):
    (web.INPUT / NAME).mkdir(parents=True)

    def fail(source, output, **kwargs):
        (output / NAME).mkdir()
        (output / NAME / "package.json").write_text("partial")
        raise ValueError("internal error")

    monkeypatch.setattr(web, "run", fail)
    data = {"choice": MORE, "revision": desk.rev}
    assert desk.client.post(URL + "/decision", json=data).status_code == 409
    assert web.load_package(desk.path / "package.json") == desk.p
    assert not (desk.path / "decision.json").exists()
    assert not list(web.OUT.glob(".pending-*"))


def test_linked_upload_requires_matching_request_and_discards_raw_files(
    desk, monkeypatch
):
    wire = io.BytesIO()
    with ZipFile(wire, "w") as archive:
        archive.writestr("alert.json", '{"message":"temporary-alert-input"}')
    data = {
        "incident_id": "next",
        "parent_id": NAME,
        "parent_revision": desk.rev,
        "files": [
            {
                "name": "bundle.zip",
                "content": base64.b64encode(wire.getvalue()).decode(),
            }
        ],
    }
    post = desk.client.post
    route = "/incidents/stream"
    assert post(route, json=data).status_code == 409
    request = post(
        URL + "/decision", json={"choice": MORE, "revision": desk.rev}
    ).json()
    assert request["requires_reupload"] and not request["investigated"]
    assert "complete evidence bundle" in request["summary"]
    assert post(route, json={**data, "files": None}).status_code == 400
    assert post(route, json={**data, "parent_id": None}).status_code == 400
    assert post(route, json={**data, "parent_revision": "c" * 64}).status_code == 409
    assert post(route, json={**data, "incident_id": NAME}).status_code == 409

    def uploaded(source, output, *, create_only, on_stage):
        assert (
            create_only
            and "temporary-alert-input" in (source / "alert.json").read_text()
        )
        on_stage("READ")
        child = desk.p.model_copy(update={"incident_id": source.name})
        (output / source.name).mkdir()
        (output / source.name / "package.json").write_text(
            child.model_dump_json(), encoding="utf8"
        )
        return child

    monkeypatch.setattr(intake, "run", uploaded)
    stream = post(route, json=data)
    assert [json.loads(line) for line in stream.text.splitlines()] == [
        {"stage": "READ"},
        {"report": "/reports/next"},
    ]
    assert not list(desk.raw.iterdir())
    assert not any(
        b"temporary-alert-input" in f.read_bytes()
        for f in web.OUT.rglob("*")
        if f.is_file()
    )
    monkeypatch.setattr(web, "render", lambda _, **kw: json.dumps(kw["history"]))
    history = desk.client.get("/reports/next").json()
    assert history[0]["incident_id"] == NAME and history[0]["revision"] == desk.rev
    assert not (web.OUT / "next" / "decision.json").exists()
    assert post(route, json=data).status_code == 409
    # A subsequently mounted folder with this ID isn't the original evidence.
    (web.INPUT / "next").mkdir(parents=True)
    child = web.load_package(web.OUT / "next" / "package.json")
    follow = post(
        "/reports/next/decision", json={"choice": MORE, "revision": revision(child)}
    )
    assert follow.json()["requires_reupload"]
