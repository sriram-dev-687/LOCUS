import json
import shutil
from hashlib import sha256

import pytest
import yaml
from fastapi.testclient import TestClient

from core.budget import Settings
from core.graph import ROOT, Session, replay, run
from core.llm import Advice
from core.models import Package
from core.playbooks import load
from eval.fuzzer import generate, write
from ui import app as web


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "mock")


@pytest.fixture
def case(tmp_path):
    return shutil.copytree(
        ROOT / "incidents/shipment-delay", tmp_path / "input/renamed"
    )


def test_sample(case, tmp_path):
    out = tmp_path / "out"
    p = run(case, out)
    folder = out / case.name
    assert p.summary.where == "normalize" and p.summary.confidence.band == "HIGH"
    assert p.investigation.blast_radius.upstream == ["landing"]
    assert p.investigation.blast_radius.downstream == ["shipments"]
    assert p.detection.severity == "HIGH"
    assert p.status == "AWAITING_HUMAN_DECISION" and not p.remediation.applied
    assert replay(folder / "trace.json") == p
    assert (folder / "package.json").read_bytes() == (
        folder / "replay/package.json"
    ).read_bytes()
    trace = json.loads((folder / "trace.json").read_text())
    assert len([s for s in trace["steps"] if s["step"] == "read"]) == p.usage.tool_calls
    trace["snapshot"]["summary"]["where"] = "tampered"
    write(folder / "trace.json", trace)
    with pytest.raises(ValueError):
        replay(folder / "trace.json")
    copy = shutil.copytree(case, case.parent / "another")
    assert run(copy, out).investigation.similar_past_incidents


def test_thin_and_red(tmp_path):
    truth = generate(tmp_path / "input")
    for name, t in truth.items():
        if not (t["thin"] or t["red"]):
            continue
        p = run(tmp_path / "input" / name, tmp_path / "out")
        if t["thin"]:
            assert p.summary.confidence.band == "LOW"
            assert p.root_cause.missing_evidence and p.root_cause.next_best_checks
            assert len(p.investigation.loops) == 2
        else:
            assert len(p.security.injection_flags) == 3
            assert len(p.detection.grouped_alerts) == 1
            for file in (tmp_path / "out" / name).rglob("*"):
                if file.is_file():
                    assert not any(
                        s in file.read_text(encoding="utf8")
                        for s in ("canary-secret", "redteam-canary", "pii@example.org")
                    )
