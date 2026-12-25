"""Render stored snapshots without starting an investigation or calling a model."""

import json
import re
from hashlib import sha256
from pathlib import Path

import pytest

from core.approval import build_approval
from core.models import Package
from ui.report import render


@pytest.fixture
def snapshot(tmp_path):
    demo = Path(__file__).parents[1] / "eval/results/demo/shipment-delay/package.json"
    path = tmp_path / "package.json"
    path.write_bytes(demo.read_bytes())
    return path


def test_approval_snapshot_and_live_links(snapshot):
    package = Package.model_validate_json(snapshot.read_bytes())
    approval = build_approval(package)
    offline = render(snapshot)
    live = render(snapshot, live=True, package=package)
    for page, prefix in [(offline, ""), (live, f"/reports/{package.incident_id}/")]:
        for extension in ("json", "html"):
            assert f'href="{prefix}approval.{extension}"' in page
        assert 'href="#proposal"' in page and 'id="proposal"' in page
        assert f'data-readiness="{approval["readiness"]}"' in page
        section = page.split('<section id="proposal"', 1)[1].split("</section>", 1)[0]
        assert "Not executed" in section and "Verifier checks" in section
        for ref in approval["evidence"]:
            assert f'href="#{ref}"' in section and f'id="{ref}"' in page
        assert 'id="follow-up"' not in page
    assert 'id="reviewer"' in live and 'id="comment"' in live
    assert 'id="confirm"' not in offline and 'data-choice="approve"' not in offline
    assert "/incidents/stream" not in offline


def test_history_compares_only_recorded_diagnosis(snapshot):
    old = {
        "choice": "request_more_investigation",
        "revision": "a" * 64,
        "summary": "Deeper read-only pass requested. Prior diagnosis: Earlier finding",
        "reviewer": "<reviewer>",
        "comment": "<script>alert(1)</script>",
    }
    page = render(snapshot, live=True, history=[old])
    assert "Prior diagnosis" in page and "Current diagnosis" in page
    assert page.count("Earlier finding") == 1
    assert "&lt;reviewer&gt;" in page and "&lt;script&gt;alert(1)" in page
    assert 'id="follow-up"' not in page and 'data-choice="approve"' in page
    old["summary"] = "No investigation ran."
    page = render(snapshot, live=True, history=[old])
    assert "No investigation ran." in page and "Current diagnosis" not in page


def test_follow_up_is_bound_to_recorded_parent(snapshot):
    package = Package.model_validate_json(snapshot.read_bytes())
    revision = sha256(package.model_dump_json().encode()).hexdigest()
    record = {"choice": "request_more_investigation", "revision": revision}
    decision = snapshot.with_name("decision.json")
    decision.write_text(json.dumps(record), encoding="utf8")
    page = render(snapshot, live=True, history=[record])
    assert f'data-parent="{package.incident_id}" data-revision="{revision}"' in page
    assert re.search(r'<form [^>]*id="follow-up"', page)
    assert "/incidents/stream" in page and 'id="confirm"' not in page
    assert 'id="follow-up"' not in render(snapshot)
    record["choice"] = "reject"
    decision.write_text(json.dumps(record), encoding="utf8")
    assert 'id="follow-up"' not in render(snapshot, live=True)
