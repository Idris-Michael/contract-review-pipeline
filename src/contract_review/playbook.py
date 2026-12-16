"""Loads the playbook, drops expired overrides in code, and fingerprints the version used for each review."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "playbook" / "playbook.yaml"


@dataclass(frozen=True)
class Rule:
    id: str
    clause_type: str
    required: bool
    auto_approve: bool
    green: str
    amber: str
    amber_fix: str
    red: str


@dataclass(frozen=True)
class Playbook:
    rules: dict[str, Rule]
    active_overrides: list[dict]
    version: str  # sha256 prefix of the file, recorded in every audit entry

    def render(self) -> str:
        """Stable text for prompts. Stable order keeps the prompt prefix cacheable."""
        lines = ["PLAYBOOK RULES"]
        for r in self.rules.values():
            lines += [
                f"[{r.id}] {r.clause_type}",
                f"  GREEN if: {r.green}",
                f"  AMBER if: {r.amber}",
                f"  AMBER standard wording: {r.amber_fix}",
                f"  RED if: {r.red}",
            ]
        if self.active_overrides:
            lines.append("ACTIVE OVERRIDES")
            lines += [f"[{o['id']}] applies to {o['rule_id']}: {o['effect']}" for o in self.active_overrides]
        return "\n".join(lines)


def load(path: Path = DEFAULT_PATH, today: date | None = None) -> Playbook:
    raw_bytes = path.read_bytes()
    data = yaml.safe_load(raw_bytes)
    today = today or date.today()
    rules = {r["id"]: Rule(**{k: r[k] for k in Rule.__dataclass_fields__}) for r in data["rules"]}
    active = []
    for o in data.get("overrides") or []:
        expires = o["expires"] if isinstance(o["expires"], date) else date.fromisoformat(str(o["expires"]))
        if o["rule_id"] not in rules:
            raise ValueError(f"override {o['id']} points at unknown rule {o['rule_id']}")
        if expires >= today:
            active.append({**o, "expires": expires.isoformat()})
    return Playbook(rules=rules, active_overrides=active, version=hashlib.sha256(raw_bytes).hexdigest()[:12])
