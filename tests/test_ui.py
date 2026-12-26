"""Regression checks for the read-only desk, review screen and framework report."""

import json
import re
import shutil

import pytest
from fastapi.testclient import TestClient

from core.graph import ROOT
from integrations import slack_config, slack_notice
from ui import app as web


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "INPUT", tmp_path / "in")
    monkeypatch.setattr(web, "OUT", tmp_path / "out")
    shutil.copytree(ROOT / "incidents/shipment-delay", web.INPUT / "sample")
    return TestClient(web.app)


def test_empty_desk_and_invalid_package(desk):
    broken = web.OUT / "broken"
    broken.mkdir(parents=True)
    (broken / "package.json").write_text("{")
    page = desk.get("/").text
    assert "No investigations yet" in page and "1 invalid" in page
    assert 'id="incident-id"' not in page and 'for="incident-id"' not in page
    assert "<option>sample</option>" in page
    assert "qwen3:4b-instruct" in page


def test_review_state_and_offline_snapshot(desk):
    assert desk.post("/incidents", json={"incident_id": "sample"}).is_success
    url = "/reports/sample"
    path = web.OUT / "sample"
    snapshot = (path / "report.html").read_text(encoding="utf8")
    live = desk.get(url).text
    assert 'data-choice="approve"' not in snapshot
    assert 'data-choice="approve"' in live
    assert "Export Report JSON" in live and "Package JSON" not in live
    assert "Export Report JSON" in snapshot and "Package JSON" not in snapshot
    assert 'href="/reports/sample/report.json"' in live
    assert 'href="report.json"' in snapshot
    expected = {
        section: json.loads((path / f"{section}.json").read_bytes())
        for section in ("package", "trace", "responses")
    }
    assert expected["responses"]
    assert json.loads((path / "report.json").read_bytes()) == expected
    download = desk.get(url + "/report.json")
    assert download.json() == expected
    assert download.headers["content-type"] == "application/json"
    assert (
        download.headers["content-disposition"]
        == 'attachment; filename="LOCUS-sample.json"'
    )
    assert desk.get(url + "/package.json").json() == expected["package"]
    assert "reported a delay of 48 minutes" in live
    assert "schema.parcel_id" in live and "First bad" in live
    for page in (live, snapshot):
        assert "parcel_id changed from a whole number to text" in page
        assert "18 min over target" in page
        assert "successful run listed parcel_id as a whole number" in page
        assert "failed run listed parcel_id as text" in page
        assert "Possible instructions in this record" in page
        assert 'id="peek"' in page and "Original masked record" in page
    for ref in re.findall('href="#(E-[a-f0-9]+)"', live):
        assert f'id="{ref}"' in live
    revision = re.search('data-revision="([a-f0-9]+)"', live)[1]
    before = (path / "package.json").read_bytes()
    assert desk.post(
        url + "/decision", json={"choice": "reject", "revision": revision}
    ).is_success
    reviewed = desk.get(url).text
    assert "Decision on file · Rejected" in reviewed
    assert 'data-choice="approve"' not in reviewed
    assert "<option>sample</option>" not in desk.get("/").text
    assert (path / "package.json").read_bytes() == before
    assert desk.get(url + "/report.json").json() == expected
    (path / "responses.json").write_text("{}")
    assert desk.get(url + "/report.json").status_code == 404


def test_export_existing_report_requires_matching_artifacts(desk):
    demo = ROOT / "eval/results/demo/shipment-delay"
    path = web.OUT / demo.name
    path.mkdir(parents=True)
    url = f"/reports/{demo.name}/report.json"
    for name in ("package.json", "trace.json"):
        shutil.copyfile(demo / name, path / name)
    assert desk.get(url).status_code == 404
    (path / "responses.json").write_text("[]")
    assert desk.get(url).status_code == 404
    shutil.copyfile(demo / "responses.json", path / "responses.json")
    response = desk.get(url)
    assert response.json() == json.loads((demo / "report.json").read_bytes())
    trace = response.json()["trace"]
    trace["snapshot"]["summary"]["where"] = "different run"
    (path / "trace.json").write_text(json.dumps(trace))
    assert desk.get(url).status_code == 404


def test_sparse_report(desk):
    source = web.INPUT / "sparse"
    source.mkdir()
    (source / "alert.json").write_text(
        json.dumps({"component": "source", "status": "firing"})
    )
    assert desk.post("/incidents", json={"incident_id": "sparse"}).is_success
    report = desk.get("/reports/sparse").text
    assert "Investigation gaps" in report and "Run comparison" not in report
    assert "No dated observations" in report
    assert 'class="meter"' not in report and "Why we think this" not in report


def test_framework_navigation(desk):
    guide = desk.get("/framework").text
    assert 'href="#human-review"' in guide and 'id="input-bundles"' in guide
    assert "Ollama handoff" in guide
    for target in re.findall('href="#([^"]+)"', guide):
        assert f'id="{target}"' in guide


def test_walkthrough_and_local_assets(desk):
    """The example is usable on a fresh install without an investigation or external assets."""
    home = desk.get("/").text
    assert 'id="walkthrough"' in home and 'id="motion"' in home
    assert "Example</span>" in home
    targets = re.findall(r'aria-controls="(chapter[0-9]+)"', home)
    assert len(set(targets)) == 4
    for target in targets:
        assert f'id="{target}"' in home
    for path in ("orbit.webp", "mark.svg", "geist-latin-wght-normal.woff2"):
        assert f"/static/{path}" in home
        assert desk.get(f"/static/{path}").is_success
    assert not web.OUT.exists()


def test_playbook_previews_and_guide_links(desk):
    home = desk.get("/").text
    guide = desk.get("/framework").text
    targets = re.findall('aria-controls="(book-[0-9]+)"', home)
    assert len(set(targets)) == 4
    for index, target in enumerate(targets, 1):
        assert f'id="{target}" aria-labelledby="pick-{index}"' in home
        assert f'id="pick-{index}" aria-controls="{target}"' in home
    assert home.count('<svg class="model"') == len(targets)
    for path_id in re.findall('<use href="#([^"]+)"', home):
        assert home.count(f'id="{path_id}"') == 1
    books = web.load_playbooks(ROOT / "playbooks")
    for key in ("contract", "pipeline", "quality", "sql"):
        assert books[key].hypothesis_templates[0].statement in home
        assert books[key].description in home
    for target in re.findall('href="/framework#([^"]+)"', home):
        assert f'id="{target}"' in guide
    assert not web.OUT.exists()


def test_bad_playbooks_do_not_block_the_desk(desk, monkeypatch):
    def broken(_):
        raise ValueError("invalid playbook")

    monkeypatch.setattr(web, "load_playbooks", broken)
    home = desk.get("/").text
    assert 'href="#playbooks"' not in home
    assert 'id="investigations"' in home and 'id="faq"' in home
    assert "<option>sample</option>" in home


def test_stream_upload_and_cleanup(desk, tmp_path, monkeypatch):
    from core.graph import STAGES

    notices = []

    def capture(body):
        assert (web.OUT / "new-shipment" / "package.json").is_file()
        notices.append(body)
        raise ValueError("Slack unavailable")

    monkeypatch.setenv(slack_config.AUTO, "1")
    monkeypatch.setattr(slack_notice, "send", capture)
    raw = tmp_path / "staging"
    raw.mkdir()
    monkeypatch.setenv("LOCUS_UPLOAD_TMP", str(raw))
    sample = web.INPUT / "sample"
    files = [
        {
            "name": f.relative_to(sample).as_posix(),
            "content": f.read_text(encoding="utf8"),
        }
        for f in sample.rglob("*")
        if f.is_file()
    ]
    body = {"incident_id": "new-shipment", "files": files}
    response = desk.post("/incidents/stream", json=body)
    assert response.is_success
    records = [json.loads(event) for event in response.text.splitlines()]
    assert records[-1] == {"report": "/reports/new-shipment"}
    assert tuple(dict.fromkeys(event["stage"] for event in records[:-1])) == STAGES
    assert "parcel_id" not in response.text
    assert "schema.parcel_id" in desk.get(records[-1]["report"]).text
    assert not list(raw.iterdir())
    assert not (web.INPUT / "new-shipment").exists()
    package = web.OUT / "new-shipment" / "package.json"
    snapshot = package.read_bytes()
    assert desk.post("/incidents/stream", json=body).status_code == 409
    assert package.read_bytes() == snapshot
    assert len(notices) == 1 and "new-shipment" in str(notices[0])
    assert "parcel_id" not in str(notices[0])
    assert not (package.parent / "decision.json").exists()


def test_mounted_stream_respects_review(desk):
    body = {"incident_id": "sample"}
    events = desk.post("/incidents/stream", json=body).text.splitlines()
    assert json.loads(events[-1]) == {"report": "/reports/sample"}
    (web.OUT / "sample" / "decision.json").write_text("{}")
    blocked = desk.post("/incidents/stream", json=body)
    assert "error" in json.loads(blocked.text)


def test_intake_rejections(desk, monkeypatch):
    from ui import intake

    name = "/incidents/stream"
    alert = {"name": "alert.json", "content": '{"component":"example"}'}

    def post(*entries, incident="test"):
        return desk.post(name, json={"incident_id": incident, "files": entries})

    for filename in (
        "../other",
        "logs/../other.log",
        "C:/other",
        "logs/aux.log",
        "unknown.py",
        "logs/link.exe",
    ):
        assert post(alert, {"name": filename, "content": "x"}).status_code == 400
    assert post(alert, alert).status_code == 400
    assert post(alert, incident="../x").status_code == 400
    assert post(alert, incident="sample").status_code == 409
    assert post({"name": "metrics.json", "content": "[]"}).status_code == 400
    for invalid in ("[]", "{}", "not json", "[{}]"):
        assert post({"name": "alert.json", "content": invalid}).status_code == 400
    assert (
        desk.post(
            name, json={}, headers={"origin": "https://other.invalid"}
        ).status_code
        == 403
    )
    monkeypatch.setattr(intake, "MAX_BYTES", 8)
    assert post(alert).status_code == 413
    monkeypatch.setattr(intake, "MAX_WIRE", 12)
    assert post(alert).status_code == 413
    assert not web.OUT.exists()


def test_temporary_upload_removed_on_failure(desk, monkeypatch, tmp_path):
    from ui import intake

    def fail(source, *args, **kwargs):
        assert (source / "alert.json").is_file()
        raise RuntimeError("internal information")

    stage = tmp_path / "stage"
    stage.mkdir()
    monkeypatch.setenv("LOCUS_UPLOAD_TMP", str(stage))
    monkeypatch.setattr(intake, "run", fail)
    res = desk.post(
        "/incidents/stream",
        json={
            "incident_id": "failure",
            "files": [{"name": "alert.json", "content": '{"component":"sample"}'}],
        },
    )
    assert "error" in json.loads(res.text)
    assert "internal information" not in res.text
    assert not list(stage.iterdir())


def test_non_report_and_corrupt_directories_return_404(desk):
    (web.OUT / "motion").mkdir(parents=True)
    broken = web.OUT / "broken"
    broken.mkdir(parents=True)
    (broken / "package.json").write_text("{")
    for name in ("motion", "broken"):
        assert desk.get(f"/reports/{name}").status_code == 404
        assert desk.get(f"/reports/{name}/evidence/E-1").status_code == 404
        assert (
            desk.post(
                f"/reports/{name}/decision",
                json={"choice": "approve", "revision": "abc"},
            ).status_code
            == 404
        )
    assert desk.get("/reports/motion/package.json").status_code == 404


def test_other_groups_without_status_renders(desk):
    assert desk.post("/incidents", json={"incident_id": "sample"}).is_success
    path = web.OUT / "sample" / "package.json"
    data = json.loads(path.read_text(encoding="utf8"))
    data["detection"]["other_groups"] = [
        {
            "component": "downstream",
            "assessment": "recovered",
            "evidence": data["evidence"][0]["id"],
        }
    ]
    path.write_text(json.dumps(data), encoding="utf8")
    res = desk.get("/reports/sample")
    assert res.status_code == 200
    assert "Other signal groups" in res.text
    assert "Recovered" in res.text


def test_request_more_investigation_runs_deeper_pass_and_hides_prompt_versions(desk):
    assert desk.post("/incidents", json={"incident_id": "sample"}).is_success
    initial = desk.get("/reports/sample").text
    assert "Prompt versions" not in initial
    assert "Agent checks" in initial
    assert "get_metric_window" in initial
    revision = re.search('data-revision="([a-f0-9]+)"', initial)[1]
    more = desk.post(
        "/reports/sample/decision",
        json={"choice": "request_more_investigation", "revision": revision},
    )
    assert more.status_code == 200
    payload = more.json()
    assert payload["investigated"] is True
    assert not (web.OUT / "sample" / "decision.json").exists()
    updated = desk.get("/reports/sample").text
    assert "Deeper investigation pass:" in updated
    assert 'data-choice="approve"' in updated
