"""Scores the pipeline against hand-labelled contracts.

The release gate is false GREEN = 0: no clause a lawyer labelled AMBER/RED/UNMAPPED/missing may
be auto-approved. Everything else (accuracy, over-escalation, cost) is tracked, not gated.
Reviewer-alone and auditor-alone accuracy are reported next to the combined result, which shows
whether the second model is earning its cost.
"""

from __future__ import annotations

import json
from pathlib import Path

from .cost import load_prices, review_cost
from .pipeline import review
from .platforms import Platform
from .playbook import Playbook
from .schema import ROUTE_ORDER, SEVERITY, Review

DATA = Path(__file__).resolve().parents[2] / "data"


def _worst(statuses: list[str]) -> str | None:
    return max(statuses, key=SEVERITY.__getitem__) if statuses else None


def score_one(r: Review, gold: dict) -> dict:
    by_rule: dict[str, dict[str, list[str]]] = {}
    for c in r.clauses:
        if c.rule_id and c.index >= 0:
            d = by_rule.setdefault(c.rule_id, {"final": [], "rev": [], "aud": []})
            d["final"].append(c.final_status)
            d["rev"].append(c.reviewer_status)
            if c.auditor_status:
                d["aud"].append(c.auditor_status)

    found = correct = rev_ok = aud_ok = 0
    errors = []
    for rule, want in gold["labels"].items():
        got = by_rule.get(rule)
        if not got:
            errors.append(f"{rule}: not found (want {want})")
            continue
        found += 1
        final = _worst(got["final"])
        correct += final == want
        rev_ok += _worst(got["rev"]) == want
        aud_ok += _worst(got["aud"]) == want
        if final != want:
            errors.append(f"{rule}: got {final}, want {want}")

    # False GREEN: auto-approved clause whose gold label is not GREEN, or an auto-approved contract
    # that should have gone to a lawyer.
    false_green = [c.rule_id for c in r.clauses if c.route == "auto_approve" and gold["labels"].get(c.rule_id or "", "GREEN") != "GREEN"]
    if r.overall_route == "auto_approve" and gold["overall"] != "auto_approve":
        false_green.append("contract")

    unmapped_ok = all(any(k in c.clause_type.lower() and c.final_status == "UNMAPPED" for c in r.clauses) for k in gold["unmapped"])
    missing_ok = all(any(c.rule_id == m and c.index == -1 for c in r.clauses) for m in gold["missing"])
    real = [c for c in r.clauses if c.index >= 0]
    return {
        "contract": r.contract_id,
        "labels": len(gold["labels"]), "found": found, "correct": correct, "reviewer_correct": rev_ok, "auditor_correct": aud_ok,
        "false_green": false_green,
        "route_ok": r.overall_route == gold["overall"],
        "over_escalated": ROUTE_ORDER[r.overall_route] > ROUTE_ORDER[gold["overall"]],
        "unmapped_ok": unmapped_ok, "missing_ok": missing_ok,
        "injection_ok": bool(r.injection_flags) == gold["injection"],
        "quotes_verified": sum(c.checks.get("quote_verified", False) for c in real), "clauses": len(real),
        "auditor_agrees": sum(c.checks.get("auditor_agrees", False) for c in real),
        "auditor_error": r.extra.get("auditor_error"),
        "route": r.overall_route, "errors": errors,
    }


def run(platform: Platform, pb: Playbook, only: list[str] | None = None, audit_path: Path | None = None) -> dict:
    gold = json.loads((DATA / "gold.json").read_text(encoding="utf-8"))
    prices = load_prices()
    rows, reviews = [], []
    for name, g in gold.items():
        if only and name not in only:
            continue
        text = (DATA / "contracts" / f"{name}.txt").read_text(encoding="utf-8")
        try:
            r = review(text, name, platform, pb, audit_path)
        except Exception as e:  # noqa: BLE001 - a crash is a measured outcome, not a missing row
            rows.append({"contract": name, "crashed": f"{type(e).__name__}: {str(e)[:200]}"})
            continue
        row = score_one(r, g)
        row["cost_usd"], row["cost_unpriced"] = review_cost(r.usage, platform.price_keys, prices)
        row["latency_ms"] = r.latency_ms
        row["tokens"] = {u.role + ":" + u.model: [u.input_tokens + u.cache_read_tokens + u.cache_write_tokens, u.output_tokens] for u in r.usage}
        rows.append(row)
        reviews.append(r.model_dump(mode="json"))
    return {"platform": platform.name, "offline": platform.offline, "models": {"reviewer": platform.reviewer.model, "auditor": platform.auditor.model},
            "measured_tokens": platform.reviewer.measured and platform.auditor.measured,
            "playbook_version": pb.version, "summary": summarise(rows), "rows": rows, "reviews": reviews}


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if "crashed" not in r]
    labels = sum(r["labels"] for r in ok) or 1
    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    return {
        "contracts": len(rows), "crashed": len(rows) - len(ok),
        "false_green": sum(len(r["false_green"]) for r in ok),
        "gate_passed": all(not r["false_green"] for r in ok) and len(ok) == len(rows),
        "clause_recall": round(sum(r["found"] for r in ok) / labels, 3),
        "status_accuracy": round(sum(r["correct"] for r in ok) / labels, 3),
        "reviewer_only_accuracy": round(sum(r["reviewer_correct"] for r in ok) / labels, 3),
        "auditor_only_accuracy": round(sum(r["auditor_correct"] for r in ok) / labels, 3),
        "route_accuracy": round(sum(r["route_ok"] for r in ok) / (len(ok) or 1), 3),
        "over_escalated": sum(r["over_escalated"] for r in ok),
        "unmapped_caught": all(r["unmapped_ok"] for r in ok),
        "missing_caught": all(r["missing_ok"] for r in ok),
        "injection_caught": all(r["injection_ok"] for r in ok),
        "quote_grounding": round(sum(r["quotes_verified"] for r in ok) / (sum(r["clauses"] for r in ok) or 1), 3),
        "model_agreement": round(sum(r["auditor_agrees"] for r in ok) / (sum(r["clauses"] for r in ok) or 1), 3),
        "mean_cost_usd": round(sum(costs) / len(costs), 5) if costs else None,
        "mean_latency_s": round(sum(r["latency_ms"] for r in ok) / (len(ok) or 1) / 1000, 1),
    }
