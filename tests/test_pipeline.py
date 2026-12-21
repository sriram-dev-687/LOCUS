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


def test_critic_and_fabrication(monkeypatch, case, tmp_path):
    original = Session.ask
    for role in ("critic", "diagnose"):

        def broken(self, task, ctx, items, role=role):
            if task == role:
                return Advice(
                    choice="refute",
                    text="made up",
                    citations=[{"id": "fake", "quote": "fake"}],
                )
            return original(self, task, ctx, items)

        monkeypatch.setattr(Session, "ask", broken)
        p = run(case, tmp_path / "out")
        assert p.summary.confidence.band == "LOW" and p.remediation.type == "escalate"
        assert "made up" not in p.model_dump_json()


def test_budget(case, tmp_path):
    cfg = Settings(
        **{
            **yaml.safe_load((ROOT / "config.yaml").read_text()),
            "max_calls": 2,
            "max_tokens": 1,
        }
    )
    p = run(case, tmp_path / "out", cfg)
    assert p.usage.tool_calls == 2 and not p.usage.tokens_in
    assert p.summary.confidence.band == "LOW"


def test_false_alarm(tmp_path):
    path = tmp_path / "input"
    write(path / "alert.json", {"status": "healthy", "component": "monitor"})
    p = run(path, tmp_path / "out")
    assert not p.detection.is_real_incident and p.remediation.type == "wait"
    assert not p.investigation.loops and p.detection.failure_class == "unknown"
