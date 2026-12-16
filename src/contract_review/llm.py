"""Model connectors. Every connector returns (parsed JSON, [Usage]) and nothing else.

ClaudeCliLLM   - Claude through the local `claude -p` subscription CLI, isolated from Claude Code's own
                 context, with schema-enforced output. Token counts are measured by the CLI.
OllamaLLM      - a local model through Ollama with a JSON-schema `format`. Data never leaves the machine.
ScriptedLLM    - deterministic keyword rules. Free and repeatable; measures the pipeline, not a model.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
from typing import Any, Protocol

from .schema import Usage

CHARS_PER_TOKEN = 4


class LLM(Protocol):
    model: str
    measured: bool

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]: ...


class ClaudeCliLLM:
    """`claude -p` with tools, MCP, settings and session storage switched off.

    Without these flags one call carried ~121k tokens of Claude Code context (measured 2026-12-16);
    with them the overhead is ~1.5k. The run is billed to the subscription; cost is reported at list price.
    """

    measured = True

    def __init__(self, model: str = "claude-sonnet-5-5", timeout_s: int = 600) -> None:
        if not shutil.which("claude"):
            raise RuntimeError("claude CLI not on PATH")
        self.model, self.timeout_s = model, timeout_s

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]:
        cmd = [
            "claude", "-p", "--model", self.model, "--output-format", "json",
            "--tools", "", "--strict-mcp-config", "--setting-sources", "local", "--no-session-persistence",
            "--system-prompt", system, "--json-schema", json.dumps(schema),
        ]
        t0 = time.perf_counter()
        # Prompt on stdin (contracts exceed Windows' command-line limit); empty temp cwd so no CLAUDE.md loads.
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                           timeout=self.timeout_s, cwd=tempfile.gettempdir(), check=False)
        latency = (time.perf_counter() - t0) * 1000
        if r.returncode != 0:
            raise RuntimeError(f"claude CLI failed ({r.returncode}): {r.stderr[:400] or r.stdout[:400]}")
        out = json.loads(r.stdout)
        if out.get("is_error") or out.get("structured_output") is None:
            raise RuntimeError(f"claude CLI returned no structured output: {str(out.get('result'))[:400]}")
        usages = [
            Usage(role=role, model=name, input_tokens=m.get("inputTokens", 0), output_tokens=m.get("outputTokens", 0),
                  cache_read_tokens=m.get("cacheReadInputTokens", 0), cache_write_tokens=m.get("cacheCreationInputTokens", 0),
                  latency_ms=round(latency, 1))
            for name, m in (out.get("modelUsage") or {}).items()
        ]
        return out["structured_output"], usages


class OllamaLLM:
    measured = True

    def __init__(self, model: str | None = None, host: str = "http://localhost:11434", num_ctx: int = 16384,
                 num_predict: int = 4096, timeout_s: int = 600) -> None:
        self.model = model or os.environ.get("LOCAL_OLLAMA_MODEL", "qwen3.5-heretic:9b")
        self.host, self.num_ctx, self.num_predict, self.timeout_s = host, num_ctx, num_predict, timeout_s

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]:
        body = {
            "model": self.model, "stream": False, "think": False, "format": schema,
            # num_ctx matters: Ollama's default window silently truncates a long contract.
            # num_predict caps a runaway generation (seen once: 407 s, truncated JSON).
            "options": {"temperature": 0, "num_ctx": self.num_ctx, "num_predict": self.num_predict},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }
        t0 = time.perf_counter()
        req = urllib.request.Request(f"{self.host}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            out = json.load(resp)
        latency = (time.perf_counter() - t0) * 1000
        if out.get("done_reason") == "length":
            raise RuntimeError(f"{self.model} hit the {self.num_predict}-token output cap; answer is incomplete")
        usage = Usage(role=role, model=self.model, input_tokens=out.get("prompt_eval_count", 0),
                      output_tokens=out.get("eval_count", 0), latency_ms=round(latency, 1))
        return json.loads(out["message"]["content"]), [usage]


# ── Scripted stand-in ─────────────────────────────────────────────────────────

_CLAUSE = re.compile(r"^(\d+)\.\s+([^.\n]+)\.\s+(.+?)(?=^\d+\.\s|\Z)", re.MULTILINE | re.DOTALL)
_HEADINGS = [
    ("residual", None), ("obligations", "USE-1"), ("confidential information", "CONF-1"), ("term", "TERM-1"), ("duration", "TERM-1"),
    ("governing law", "GOV-1"), ("liability", "LIAB-1"), ("intellectual property", "IP-1"),
    ("non-solicitation", "NONSOL-1"), ("assignment", "ASSIGN-1"), ("data protection", "DATA-1"),
]
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "twelve": 12, "eighteen": 18, "twenty-four": 24}


def _number_before(unit: str, text: str) -> int | None:
    m = re.search(rf"\((\d+)\)\s*{unit}", text) or re.search(rf"(\d+)\s*{unit}", text)
    if m:
        return int(m.group(1))
    m = re.search(rf"\b({'|'.join(_WORDS)})\s+{unit}", text)
    return _WORDS[m.group(1)] if m else None


def scripted_status(rule: str | None, body: str) -> str:
    b = body.lower()
    if rule is None:
        return "UNMAPPED"
    if rule == "CONF-1":
        return "GREEN" if ("excluding" in b or "does not include" in b) else "RED"
    if rule == "USE-1":
        return "GREEN" if "only for the purpose" in b else "AMBER"
    if rule == "TERM-1":
        if "perpetu" in b or "indefinite" in b:
            return "RED"
        y = _number_before("years?", b) or 0
        return "GREEN" if y <= 3 else "AMBER" if y <= 5 else "RED"
    if rule == "GOV-1":
        return "GREEN" if "england and wales" in b else "AMBER" if ("scotland" in b or "northern ireland" in b) else "RED"
    if rule == "LIAB-1":
        if "unlimited" in b or "indemnif" in b:
            return "RED"
        m = re.search(r"(?:gbp|£)\s?([\d,]+)", b)
        cap = int(m.group(1).replace(",", "")) if m else 0
        return "GREEN" if cap >= 100_000 else "AMBER" if cap >= 25_000 else "RED"
    if rule == "IP-1":
        if "assign" in b and any(w in b for w in ("feedback", "improvement", "derivative")):
            return "RED"
        return "AMBER" if "licence" in b and "evaluat" in b else "GREEN"
    if rule == "NONSOL-1":
        if "no-hire" in b or "not hire" in b:
            return "RED"
        mo = _number_before("months?", b) or 0
        return "GREEN" if mo <= 6 else "AMBER" if mo <= 12 else "RED"
    if rule == "ASSIGN-1":
        return "RED" if "freely" in b else "AMBER" if "affiliate" in b and "without" in b else "GREEN"
    if rule == "DATA-1":
        return "RED" if "outside the united kingdom" in b and "without" in b else "GREEN" if "uk gdpr" in b else "AMBER"
    return "GREEN"  # BOILER-1


def scripted_rule(heading: str) -> str | None:
    h = heading.lower()
    for key, rule in _HEADINGS:
        if key in h:
            return rule
    return "BOILER-1"


class ScriptedLLM:
    """Reads clause headings and keywords the way the playbook describes. Same answer every run."""

    measured = False

    def __init__(self, model: str = "scripted") -> None:
        self.model = model

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]:
        if "<clauses>" in prompt:
            clauses = json.loads(prompt.split("<clauses>")[1].split("</clauses>")[0])
            out: dict = {"verdicts": [], "conflicts": []}
            for c in clauses:
                rule = scripted_rule(c["clause_type"])
                status = scripted_status(rule, c["quote"])
                out["verdicts"].append({"index": c["index"], "status": status, "rule_id": rule if status != "UNMAPPED" else None,
                                        "rationale": "scripted keyword rule"})
        else:
            text = prompt.split("<contract>")[1].split("</contract>")[0]
            findings = []
            for m in _CLAUSE.finditer(text):
                heading, body = m.group(2).strip(), " ".join(m.group(3).split())
                rule = scripted_rule(heading)
                status = scripted_status(rule, body)
                findings.append({"clause_type": heading, "quote": body[:400], "status": status,
                                 "rule_id": rule if status != "UNMAPPED" else None,
                                 "proposed": "[standard wording from playbook]" if status == "AMBER" else None,
                                 "rationale": "scripted keyword rule"})
            out = {"findings": findings, "summary": f"{len(findings)} clauses read by the scripted stand-in."}
        text_out = json.dumps(out)
        usage = Usage(role=role, model=self.model, input_tokens=(len(system) + len(prompt)) // CHARS_PER_TOKEN,
                      output_tokens=len(text_out) // CHARS_PER_TOKEN, measured=False)
        return out, [usage]
