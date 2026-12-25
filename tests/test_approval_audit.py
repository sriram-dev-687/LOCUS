"""Recheck published artifacts without asking the model to repeat a decision."""

import json
from pathlib import Path

import pytest

from core.approval import build_approval
from core.models import Package
from eval.grade_reports import audit_approval, read_recording, recording

EXAMPLES = Path(__file__).parents[1] / "eval/results/reviews"


@pytest.mark.parametrize("case", ["harbor-27", "inventory-03", "shipment-delay"])
def test_handoff_preserves_the_original_review(case, tmp_path):
    folder = EXAMPLES / case
    data = json.loads((folder / "report.json").read_bytes())
    package = Package.model_validate(data["package"])
    sheet = json.loads((folder / "approval.json").read_bytes())
    assert audit_approval(folder, package, data) == "conditional"
    assert sheet["decision"] is None and not sheet["applied"]
    assert not package.usage.cache_hits and data["trace"]["steps"][0]["isolated"]
    assert sheet["review_reference"] in sheet["evidence"]
    assert not any(e["quarantined"] for e in sheet["records"])
    path = tmp_path / "recording.json"
    archive = recording(data, sheet)
    path.write_text(json.dumps(archive))
    assert read_recording(path) == (data, sheet)
    archive["responses"].clear()
    path.write_text(json.dumps(archive))
    with pytest.raises(ValueError, match="inconsistent recording"):
        read_recording(path)


def test_projection_requires_a_supported_mechanism_and_never_runs_a_change():
    folder = EXAMPLES / "harbor-27"
    data = json.loads((folder / "report.json").read_bytes())
    package = Package.model_validate(data["package"])
    sheet = build_approval(package)
    assert "9 distinct IDs in 3 pages" in sheet["counterfactual"]["expected"]
    assert sheet["validation_status"] == "not_performed"
    with pytest.raises(ValueError, match="different report"):
        build_approval(package, {"revision": "previous"})
    sheet["rollback"].clear()
    with pytest.raises(ValueError, match="stale approval sheet"):
        audit_approval(folder, package, data, sheet)


def test_legacy_report_without_plan_review_cannot_approve_a_change():
    data = json.loads((EXAMPLES.parent / "demo/harbor-27/report.json").read_bytes())
    sheet = build_approval(Package.model_validate(data["package"]))
    assert sheet["readiness"] == "evidence_required"
    assert sheet["action"] == "escalate" and sheet["counterfactual"] is None
