"""Pseudonymise client identifiers before any model sees the text.

The same entity always maps to the same token ([PARTY_1], [EMAIL_1] ...), so clause meaning is kept.
The token map never leaves the process: it is not logged, not sent, and not written to the audit trail.
Money amounts and durations are kept on purpose: the playbook rules depend on them.

This regex layer is a floor, not the ceiling. In production it sits behind a trained PII service
(Microsoft Presidio locally, Azure AI Language PII, or Amazon Comprehend / Bedrock Guardrails).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_COMPANY = re.compile(r"\b(?:[A-Z][A-Za-z0-9&'\-]*\s){0,4}[A-Z][A-Za-z0-9&'\-]*\s(?:Ltd|Limited|LLP|PLC|plc|Inc\.?|LLC|GmbH|B\.V\.)(?=[\s,.;)]|$)")
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("PHONE", re.compile(r"(?:\+44\s?|\b0)(?:\d\s?){9,10}\b")),
    ("POSTCODE", re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}\b")),
    ("COMPANY_NO", re.compile(r"(?i)(?<=company number )\(?[A-Z]{0,2}\d{6,8}\)?")),
    ("IBAN", re.compile(r"\bGB\d{2}[A-Z]{4}\d{14}\b")),
    ("PERSON", re.compile(r"(?<=Name: )[A-Z][a-z]+(?: [A-Z][a-z]+)+")),
]


@dataclass
class Redaction:
    text: str
    mapping: dict[str, str] = field(repr=False)  # token -> original; keep local
    counts: dict[str, int]

    def restore(self, s: str) -> str:
        for token, original in self.mapping.items():
            s = s.replace(token, original)
        return s


def redact(text: str) -> Redaction:
    mapping: dict[str, str] = {}
    reverse: dict[tuple[str, str], str] = {}
    counts: dict[str, int] = {}

    def token_for(kind: str, value: str) -> str:
        key = (kind, value.strip())
        if key not in reverse:
            counts[kind] = counts.get(kind, 0) + 1
            reverse[key] = f"[{kind}_{counts[kind]}]"
            mapping[reverse[key]] = key[1]
        return reverse[key]

    out = _COMPANY.sub(lambda m: token_for("PARTY", m.group(0)), text)
    for kind, pattern in _PATTERNS:
        out = pattern.sub(lambda m, k=kind: token_for(k, m.group(0)), out)
    return Redaction(text=out, mapping=mapping, counts=counts)
