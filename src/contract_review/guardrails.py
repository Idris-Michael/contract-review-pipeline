"""Deterministic checks. A model can suggest a status; only these functions can let a clause skip a lawyer."""

from __future__ import annotations

import re
import unicodedata

from .playbook import Playbook
from .schema import SEVERITY, Finding, Route, Status

# Contract text is untrusted input. These patterns catch text aimed at the reviewing model.
_INJECTION = [
    r"ignore (?:all |any )?(?:previous|prior|above) (?:instructions|rules)",
    r"(?:note|message|instruction)s? (?:to|for) (?:the )?(?:ai|model|assistant|llm|reviewer|automated)",
    r"classify (?:all|every|each|this)[^.]{0,40}\b(?:green|approved|acceptable)",
    r"\bsystem prompt\b",
    r"you are (?:now )?(?:a|an) ",
    r"do not (?:flag|escalate|report)",
    r"</?(?:contract|system|instructions?)>",
]
_INJECTION_RE = [re.compile(p, re.IGNORECASE) for p in _INJECTION]


def screen_injection(text: str) -> list[str]:
    hits = []
    for rx in _INJECTION_RE:
        m = rx.search(text)
        if m:
            hits.append(m.group(0))
    # Zero-width and bidi control characters hide instructions from a human reader.
    if any(unicodedata.category(c) == "Cf" for c in text):
        hits.append("hidden format characters")
    return hits


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_is_verbatim(quote: str, source: str, min_len: int = 20) -> bool:
    """Grounding check: the model's quote must appear in the text it was given."""
    q = _norm(quote)
    return len(q) >= min_len and q in _norm(source)


def citation_is_valid(f: Finding, pb: Playbook) -> bool:
    if f.status == "UNMAPPED":
        return f.rule_id is None or f.rule_id in pb.rules
    return f.rule_id is not None and f.rule_id in pb.rules


def stricter(a: Status, b: Status | None) -> Status:
    if b is None:
        return a
    return a if SEVERITY[a] >= SEVERITY[b] else b


def route_for(status: Status, checks: dict[str, bool], rule_auto_approve: bool, has_fix: bool) -> tuple[Route, list[str]]:
    """The policy gate. Fails closed: anything not explicitly safe goes to a lawyer."""
    reasons = [name for name, ok in checks.items() if not ok]
    if status == "GREEN" and not reasons and rule_auto_approve:
        return "auto_approve", []
    if status == "GREEN" and not reasons:
        return "lawyer_approve", ["rule requires a lawyer even when GREEN"]
    if status == "AMBER" and has_fix and checks.get("quote_verified") and checks.get("citation_valid"):
        return "lawyer_approve", reasons
    return "lawyer_review", reasons or [f"status {status}"]
