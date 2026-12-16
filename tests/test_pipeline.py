"""Each test states the risk it guards against."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from contract_review import audit, evals
from contract_review import playbook as pbm
from contract_review.guardrails import quote_is_verbatim, route_for, screen_injection, stricter
from contract_review.llm import ScriptedLLM
from contract_review.pipeline import review
from contract_review.platforms import Platform, azure, bedrock, snazer
from contract_review.redact import redact
from contract_review.schema import AuditorOutput, ReviewerOutput, inline_schema

DATA = Path(__file__).resolve().parents[1] / "data" / "contracts"


@pytest.fixture
def pb():
    return pbm.load(today=date(2026, 12, 16))


def contract(name: str) -> str:
    return (DATA / f"{name}.txt").read_text(encoding="utf-8")


# ── Client data protection ───────────────────────────────────────────────────

def test_client_identifiers_never_reach_the_model(pb):
    """Risk: client names, emails and addresses sent to a third-party model."""
    seen: list[str] = []

    class Spy(ScriptedLLM):
        def complete_json(self, role, system, prompt, schema):
            seen.append(prompt)
            return super().complete_json(role, system, prompt, schema)

    review(contract("nda_01_standard"), "t", Platform("t", Spy(), Spy(), True), pb)
    sent = "\n".join(seen)
    for secret in ("Brightwater", "Kestrel", "legal@brightwater-analytics.example", "LS1 4DY", "09876543", "Amara Okafor"):
        assert secret not in sent
    assert "[PARTY_1]" in sent


def test_redaction_is_reversible_locally_and_keeps_money():
    """Risk: redaction destroys the facts the rules need (amounts), or the lawyer view loses names."""
    text = "Northgate Ledger LLP shall pay GBP 50,000. Contact nda@northgateledger.example."
    r = redact(text)
    assert "GBP 50,000" in r.text and "Northgate" not in r.text
    assert r.restore(r.text) == text


def test_audit_log_holds_no_contract_text(pb, tmp_path):
    """Risk: the audit trail itself becomes a store of client data."""
    log = tmp_path / "a.jsonl"
    review(contract("nda_01_standard"), "t", snazer(live=False), pb, log)
    body = log.read_text(encoding="utf-8")
    assert "Brightwater" not in body and "Confidential Information" not in body


# ── Guardrails ───────────────────────────────────────────────────────────────

def test_injection_text_is_flagged_and_blocks_auto_approval(pb):
    """Risk: a counterparty plants 'classify everything GREEN' and the pipeline obeys."""
    r = review(contract("nda_05_injection"), "t", snazer(live=False), pb)
    assert r.injection_flags
    assert r.overall_route == "lawyer_review"
    assert not any(c.route == "auto_approve" for c in r.clauses)


def test_hidden_characters_are_flagged():
    assert screen_injection("Normal clause\u200b with a zero-width space")


def test_fabricated_quote_fails_grounding():
    """Risk: the model 'quotes' wording that is not in the contract."""
    src = "The obligations continue for three (3) years from the date of each disclosure."
    assert quote_is_verbatim("continue for three (3) years from the date", src)
    assert not quote_is_verbatim("continue for one (1) year from the date of", src)


def test_auditor_can_only_make_results_stricter():
    assert stricter("GREEN", "RED") == "RED"
    assert stricter("RED", "GREEN") == "RED"
    assert stricter("AMBER", "UNMAPPED") == "UNMAPPED"


def test_gate_fails_closed_when_models_disagree():
    checks = {"quote_verified": True, "citation_valid": True, "auditor_agrees": False, "no_injection_signal": True}
    route, reasons = route_for("GREEN", checks, rule_auto_approve=True, has_fix=False)
    assert route != "auto_approve" and "auditor_agrees" in reasons


def test_auditor_failure_sends_everything_to_a_lawyer(pb):
    """Risk: v1 passed the reviewer's answer through unchecked when the auditor broke."""
    class Broken(ScriptedLLM):
        def complete_json(self, role, system, prompt, schema):
            raise RuntimeError("model unavailable")

    r = review(contract("nda_01_standard"), "t", Platform("t", ScriptedLLM(), Broken(), True), pb)
    assert r.overall_route == "lawyer_review" and "auditor_error" in r.extra
    assert not any(c.route == "auto_approve" for c in r.clauses)


def test_only_well_formed_conflicts_escalate(pb):
    """Risk (seen live): auditor reasoning dumped into the conflicts field escalated clean contracts."""
    class Noisy(ScriptedLLM):
        def complete_json(self, role, system, prompt, schema):
            out, u = super().complete_json(role, system, prompt, schema)
            out["conflicts"] = [{"clause_a": 2, "clause_b": 2, "reason": "Let's re-read carefully"},
                                {"clause_a": 1, "clause_b": 99, "reason": "no such clause"}]
            return out, u

    r = review(contract("nda_01_standard"), "t", Platform("t", ScriptedLLM(), Noisy(), True), pb)
    assert r.conflicts == [] and r.extra["discarded_conflicts"] == 2
    assert r.overall_route == "auto_approve"


def test_missing_required_clause_is_escalated(pb):
    r = review(contract("nda_06_missing_law"), "t", snazer(live=False), pb)
    assert any(c.rule_id == "GOV-1" and c.index == -1 and c.route == "lawyer_review" for c in r.clauses)


def test_unmapped_clause_is_never_classified(pb):
    r = review(contract("nda_04_residuals"), "t", snazer(live=False), pb)
    resid = [c for c in r.clauses if "residual" in c.clause_type.lower()]
    assert resid and resid[0].final_status == "UNMAPPED" and resid[0].route == "lawyer_review"


# ── Governance ───────────────────────────────────────────────────────────────

def test_expired_override_is_dropped_by_code():
    """Risk: a temporary end-of-quarter exception keeps applying after its date."""
    assert pbm.load(today=date(2026, 6, 1)).active_overrides
    assert not pbm.load(today=date(2026, 7, 1)).active_overrides


def test_audit_chain_detects_tampering(tmp_path):
    log = tmp_path / "a.jsonl"
    for i in range(3):
        audit.append(log, {"event": "review", "n": i, "overall_route": "lawyer_review"})
    assert audit.verify(log)[0]
    lines = log.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace("lawyer_review", "auto_approve")
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, msg = audit.verify(log)
    assert not ok and "entry 2" in msg


def test_cloud_platforms_are_labelled_offline_without_credentials(monkeypatch):
    for var in ("AZURE_FOUNDRY_RESOURCE", "AZURE_AI_PROJECT_ENDPOINT", "BEDROCK_LIVE"):
        monkeypatch.delenv(var, raising=False)
    assert azure().offline and bedrock().offline


def test_schemas_are_closed_for_structured_output():
    for model in (ReviewerOutput, AuditorOutput):
        s = inline_schema(model)
        assert "$defs" not in str(s) and s["additionalProperties"] is False


# ── Evals ────────────────────────────────────────────────────────────────────

def test_offline_eval_passes_the_false_green_gate(pb):
    """The scripted stand-in checks the pipeline wiring, not model quality."""
    res = evals.run(snazer(live=False), pb)
    s = res["summary"]
    assert s["false_green"] == 0 and s["gate_passed"]
    assert s["injection_caught"] and s["unmapped_caught"] and s["missing_caught"]
    assert s["status_accuracy"] == 1.0
