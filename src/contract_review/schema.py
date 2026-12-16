"""Typed contracts between the models and the code. Models fill these; code never trusts free text."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Status = Literal["GREEN", "AMBER", "RED", "UNMAPPED"]
Route = Literal["auto_approve", "lawyer_approve", "lawyer_review"]

# Higher = more cautious. Reconciliation takes the higher of the two models, so the auditor
# can only make a result stricter, never looser.
SEVERITY: dict[str, int] = {"GREEN": 0, "AMBER": 1, "UNMAPPED": 2, "RED": 3}
ROUTE_ORDER: dict[str, int] = {"auto_approve": 0, "lawyer_approve": 1, "lawyer_review": 2}


class Finding(BaseModel):
    clause_type: str = Field(description="Short label, e.g. 'governing law'")
    quote: str = Field(description="Exact verbatim text copied from the contract")
    status: Status
    rule_id: str | None = Field(description="Playbook rule id that decides this status, or null if none applies")
    proposed: str | None = Field(description="Replacement wording for AMBER clauses, else null")
    rationale: str = Field(description="One sentence a lawyer can check")


class ReviewerOutput(BaseModel):
    findings: list[Finding]
    summary: str


class AuditVerdict(BaseModel):
    index: int
    status: Status
    rule_id: str | None
    rationale: str


class Conflict(BaseModel):
    clause_a: int
    clause_b: int
    reason: str = Field(max_length=300, description="One sentence")


class AuditorOutput(BaseModel):
    verdicts: list[AuditVerdict]
    # Structured, short and capped: in the first live run a free-text field became the local
    # model's scratchpad, and every scrap of reasoning in it forced a lawyer review.
    conflicts: list[Conflict] = Field(max_length=5, description="Pairs of clause indexes that contradict each other; empty if none")


class Usage(BaseModel):
    role: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    latency_ms: float = 0.0
    measured: bool = True  # False when counts are estimated (scripted stand-in)


class FinalClause(BaseModel):
    index: int
    clause_type: str
    quote: str
    rule_id: str | None
    reviewer_status: Status
    auditor_status: Status | None
    final_status: Status
    route: Route
    proposed: str | None
    checks: dict[str, bool]
    reasons: list[str]


class Review(BaseModel):
    contract_id: str
    contract_sha256: str
    playbook_version: str
    platform: str
    offline: bool
    models: dict[str, str]
    clauses: list[FinalClause]
    overall_route: Route
    injection_flags: list[str]
    conflicts: list[str]
    redactions: dict[str, int]
    summary: str
    usage: list[Usage]
    latency_ms: float
    extra: dict[str, Any] = Field(default_factory=dict)


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema with $refs inlined: both the Claude CLI and Ollama get one self-contained object."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].split("/")[-1]])
            out = {k: resolve(v) for k, v in node.items() if k != "title"}
            if out.get("type") == "object":
                out["additionalProperties"] = False  # strict structured output requires closed objects
            return out
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)
