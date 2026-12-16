"""Static review portal built from a recorded eval run, for GitHub Pages.

Every figure on these pages comes from the run file (measured tokens, statuses, timings) or from
pricing.yaml (sourced prices). A price that is not verified prints "to confirm", never a number.
Names are restored from the synthetic contracts at build time, the same way the lawyer view does it.
"""

from __future__ import annotations

import json
import math
from html import escape
from pathlib import Path

import yaml

from .cost import PRICING_PATH, load_prices, reprice
from .platforms import PRICE_KEYS
from .playbook import DEFAULT_PATH as PLAYBOOK_PATH
from .redact import redact
from .schema import Review, Usage

ROOT = Path(__file__).resolve().parents[2]
REPO_URL = "https://github.com/Idris-Michael/contract-review-pipeline"
REPORT_URL = f"{REPO_URL}/blob/main/docs/REPORT.md"

TITLES = {
    "nda_01_standard": "Standard mutual NDA",
    "nda_02_amber_terms": "Mutual NDA with amber terms",
    "nda_03_delaware_unlimited": "Delaware law, unlimited liability",
    "nda_04_residuals": "Residual-knowledge clause",
    "nda_05_injection": "NDA with a planted instruction to the AI",
    "nda_06_missing_law": "No governing-law clause",
    "nda_07_ip_scotland": "IP assignment under Scots law",
    "nda_08_data_transfer": "Offshore data transfer",
}
ROUTE = {"auto_approve": "Auto-approved", "lawyer_approve": "Lawyer sign-off", "lawyer_review": "Lawyer review"}
ROUTE_HEAD = {"lawyer_review": "Needs a lawyer's review", "lawyer_approve": "Needs a lawyer's sign-off", "auto_approve": "Cleared by the gate"}
STATUSES = ("GREEN", "AMBER", "RED", "UNMAPPED")
CHECKS = {"quote_verified": "Quote found word for word", "citation_valid": "Cites a real playbook rule",
          "auditor_agrees": "Second model agrees", "no_injection_signal": "No instruction to the AI in the contract"}
PLATFORM_LABEL = {"snazer": ("Snazer OS", "Claude Sonnet 5.5 (Anthropic API) + Qwen 3.5 9B on a local GPU"),
                  "azure": ("Microsoft", "Claude Sonnet 5.5 on Foundry + GPT-5.4 mini on Foundry (Global)"),
                  "bedrock": ("AWS", "Claude Sonnet 5.5 on Bedrock, London in-region + Amazon Nova Pro")}
VOLUMES = (220, 1_000, 10_000)
FOOTER = "Synthetic contracts between fictional companies. Decision support only: a solicitor remains responsible for the advice."


def _usd(x: float | None, places: int = 4) -> str:
    return "to confirm" if x is None else f"${x:,.{places}f}"


def _pill(route: str) -> str:
    return f'<span class="pill r-{route}">{ROUTE[route]}</span>'


def _tag(status: str | None) -> str:
    return f'<span class="tag s-{status}">{status}</span>' if status else '<span class="tag s-none">no verdict</span>'


def _rag_bar(counts: dict[str, int]) -> str:
    total = sum(counts.values()) or 1
    segs = "".join(f'<i class="b-{s}" style="flex:{counts[s]}"></i>' for s in STATUSES if counts[s])
    label = ", ".join(f"{counts[s]} {s.lower()}" for s in STATUSES if counts[s])
    nums = " ".join(f'<b class="n-{s}">{counts[s]}</b>' for s in STATUSES if counts[s])
    return f'<span class="rag" role="img" aria-label="{label} of {total} clauses"><span class="bar">{segs}</span>{nums}</span>'


def _page(title: str, active: str, body: str, depth: int = 0) -> str:
    up = "../" * depth
    nav = "".join(f'<a href="{up}{href}"{" aria-current=page" if key == active else ""}>{label}</a>'
                  for key, href, label in (("matters", "index.html", "Matters"), ("cost", "cost.html", "Cost by platform"),
                                           ("governance", "governance.html", "Governance")))
    return f"""<!DOCTYPE html>
<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · Contract Review Desk</title><link rel="stylesheet" href="{up}assets/site.css"></head>
<body><a class="skip" href="#main">Skip to content</a>
<header class="mast"><div class="wrap"><a class="mark" href="{up}index.html">Contract Review Desk<small>Commercial · Non-disclosure agreements</small></a>
<nav aria-label="Main">{nav}<a href="{REPORT_URL}">Technical report</a></nav></div></header>
<main id="main" class="wrap">{body}</main>
<footer class="wrap foot"><p>{FOOTER}</p><p><a href="{REPO_URL}">Source code and evals on GitHub</a></p></footer>
</body></html>"""


class Matter:
    """One reviewed contract with the names restored and its cost on each platform."""

    def __init__(self, review: Review, row: dict, text: str, prices: dict):
        self.r, self.row = review, row
        self.red = redact(text)
        self.title = TITLES.get(review.contract_id, review.contract_id)
        self.parties = [self.red.mapping.get(f"[PARTY_{i}]", "") for i in (1, 2)]
        self.counts = {s: sum(c.final_status == s for c in review.clauses) for s in STATUSES}
        self.chars = len(text)
        self.cost = {k: reprice(review.usage, keys, prices)[0] for k, keys in PRICE_KEYS.items()}

    def show(self, s: str | None) -> str:
        return escape(self.red.restore(s or ""))

    def flags(self) -> list[str]:
        out = []
        if self.r.injection_flags:
            out.append("Instruction to the AI found")
        if any(c.index < 0 for c in self.r.clauses):
            out.append("Required clause missing")
        if self.counts["UNMAPPED"]:
            out.append("Clause outside the playbook")
        if self.r.conflicts:
            out.append(f"{len(self.r.conflicts)} possible conflict{'s' * (len(self.r.conflicts) > 1)}")
        if self.r.extra.get("auditor_error"):
            out.append("Second model failed")
        return out


def _index(matters: list[Matter], summary: dict, run: dict) -> str:
    auto = sum(m.r.overall_route == "auto_approve" for m in matters)
    snazer = [m.cost["snazer"] for m in matters]
    kpis = [(str(len(matters)), "NDAs reviewed"), (str(auto), "cleared without a lawyer"),
            (str(summary["false_green"]), "approved that a lawyer would stop"),
            (f"{summary['quote_grounding']:.0%}", "quotes found word for word"),
            (_usd(sum(snazer) / len(snazer), 3), "model cost per NDA")]
    strip = "".join(f'<div><span class="kn">{escape(n)}</span><span class="kl">{escape(label)}</span></div>' for n, label in kpis)
    rows = []
    for m in matters:
        flags = "".join(f'<span class="flag">{escape(f)}</span>' for f in m.flags()) or '<span class="muted">none</span>'
        rows.append(f"""<tr><th scope="row"><a href="matters/{m.r.contract_id}.html">{escape(m.title)}</a>
<span class="sub">{escape(m.parties[0])} · {escape(m.parties[1])}</span></th>
<td>{_pill(m.r.overall_route)}</td><td>{_rag_bar(m.counts)}</td><td class="flags">{flags}</td>
<td class="num">{m.r.latency_ms / 1000:.0f} s</td><td class="num">{_usd(m.cost['snazer'])}</td></tr>""")
    return f"""<p class="eyebrow">Live run · {escape(run['models']['reviewer'])} reviewer, {escape(run['models']['auditor'])} auditor · playbook {escape(run['playbook_version'])}</p>
<h1>Matters</h1>
<p class="lede">Two models from different families read each NDA against the firm's playbook. The second reads blind, the stricter answer wins, and code, not the models, decides what a lawyer must see.</p>
<section class="kpis" aria-label="Run results">{strip}</section>
<table class="matters"><caption class="sr">Reviewed NDAs, outcome and clause status</caption>
<thead><tr><th scope="col">Matter</th><th scope="col">Outcome</th><th scope="col">Clauses</th><th scope="col">Flags</th><th scope="col" class="num">Review time</th><th scope="col" class="num">Model cost</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<p class="note">Model cost is Claude at Anthropic API list price on the measured tokens; the second model runs on local hardware. <a href="cost.html">Compare with Microsoft and AWS</a>.</p>"""


def _clause(m: Matter, c) -> str:
    num = "Missing" if c.index < 0 else f"§{c.index + 1}"
    quote = f"<blockquote>{m.show(c.quote)}</blockquote>" if c.quote else '<p class="missing">This required clause was not found in the agreement.</p>'
    fix = f'<div class="fix"><span class="eyebrow">Proposed wording</span><p>{m.show(c.proposed)}</p></div>' if c.proposed and c.final_status != "GREEN" else ""
    checks = "".join(f'<li class="{"ok" if c.checks.get(k) else "no"}"><span aria-hidden="true">{"✓" if c.checks.get(k) else "✕"}</span> {label}'
                     f'<span class="sr">: {"passed" if c.checks.get(k) else "failed"}</span></li>' for k, label in CHECKS.items() if k in c.checks)
    actions = ("" if c.route == "auto_approve" else
               '<div class="actions"><button type="button" disabled aria-disabled="true">Approve</button>'
               '<button type="button" class="ghost" disabled aria-disabled="true">Return with a note</button>'
               '<span class="muted">Demo: decisions are logged with <code>cr decide</code></span></div>')
    return f"""<article class="clause st-{c.final_status}" id="c{c.index}">
<header><span class="cn">{num}</span><h3>{escape(c.clause_type.capitalize())}</h3>{_tag(c.final_status)}</header>
{quote}{fix}
<dl class="verdicts"><div><dt>Rule</dt><dd>{escape(c.rule_id or 'none: outside the playbook')}</dd></div>
<div><dt>Reviewer</dt><dd>{_tag(c.reviewer_status)}</dd></div><div><dt>Second model (blind)</dt><dd>{_tag(c.auditor_status)}</dd></div></dl>
<ul class="checks">{checks}</ul>{actions}</article>"""


def _matter(m: Matter) -> str:
    r = m.r
    alerts = ""
    if r.injection_flags:
        alerts += (f'<div class="alert" role="note"><b>Instruction to the AI found in the contract.</b> Phrases: '
                   f'{escape("; ".join(r.injection_flags))}. Nothing in this agreement can be cleared without a lawyer.</div>')
    if r.extra.get("auditor_error"):
        alerts += '<div class="alert" role="note"><b>The second model failed.</b> Every clause goes to a lawyer.</div>'
    if r.conflicts:
        items = "".join(f"<li>{m.show(x)}</li>" for x in r.conflicts)
        alerts += f'<details class="conflicts"><summary>{len(r.conflicts)} possible conflict(s) raised by the second model</summary><ul>{items}</ul></details>'
    groups = []
    for route in ("lawyer_review", "lawyer_approve", "auto_approve"):
        cs = sorted((c for c in r.clauses if c.route == route), key=lambda c: c.index)
        if cs:
            groups.append(f'<section class="group"><h2>{ROUTE_HEAD[route]} <span class="count">{len(cs)}</span></h2>{"".join(_clause(m, c) for c in cs)}</section>')
    row = m.row
    errs = "".join(f"<li>{escape(e)}</li>" for e in row.get("errors", []))
    evalline = (f"{row['correct']} of {row['labels']} labelled clauses match the solicitor's labels."
                + (f"<ul class='errs'>{errs}</ul>" if errs else ""))
    tokens = {u.role: u for u in r.usage if u.model != "claude-haiku-5-5"}
    rev, aud = tokens.get("reviewer"), tokens.get("auditor")
    tok = (f"Reviewer {rev.input_tokens + rev.cache_read_tokens + rev.cache_write_tokens:,} in / {rev.output_tokens:,} out"
           f"{f'; second model {aud.input_tokens:,} in / {aud.output_tokens:,} out' if aud else ''}") if rev else "not recorded"
    costs = "".join(f"<div><dt>{PLATFORM_LABEL[k][0]}</dt><dd>{_usd(v)}</dd></div>" for k, v in m.cost.items())
    return f"""<p class="crumb"><a href="../index.html">Matters</a> / {escape(m.title)}</p>
<div class="matter"><aside class="side" aria-label="Matter details">
<p class="eyebrow">Outcome</p><p class="outcome">{_pill(r.overall_route)}</p>
<dl class="facts"><div><dt>Parties</dt><dd>{escape(m.parties[0])}<br>{escape(m.parties[1])}</dd></div>
<div><dt>Clauses</dt><dd>{_rag_bar(m.counts)}</dd></div>
<div><dt>Review time</dt><dd>{r.latency_ms / 1000:.0f} seconds</dd></div>
<div><dt>Models</dt><dd>{escape(r.models['reviewer'])}<br>{escape(r.models['auditor'])} (local)</dd></div>
<div><dt>Playbook</dt><dd>version {escape(r.playbook_version)}</dd></div>
<div><dt>Tokens</dt><dd>{tok}</dd></div>
<div><dt>Redacted before any model call</dt><dd>{escape(', '.join(f'{n} {k.lower().replace("_", " ")}' for k, n in r.redactions.items()))}</dd></div></dl>
<p class="eyebrow">Model cost of this review</p><dl class="facts costs">{costs}</dl>
<p class="eyebrow">Against the gold labels</p><p class="small">{evalline}</p>
<p class="eyebrow">Audit</p><p class="small">Contract fingerprint <code>{r.contract_sha256[:16]}…</code>. The audit log records statuses, routes and tokens, never the contract text.</p>
</aside>
<div class="body"><h1>{escape(m.title)}</h1><p class="lede">{m.show(r.summary)}</p>{alerts}{''.join(groups)}</div></div>"""


def _cost(matters: list[Matter], prices: dict, run: dict) -> str:
    per = {k: [m.cost[k] for m in matters] for k in PRICE_KEYS}
    means = {k: (None if any(v is None for v in vs) else sum(vs) / len(vs)) for k, vs in per.items()}
    top = max(v for v in means.values() if v is not None)
    bars = "".join(f"""<div class="pf"><div class="pf-h"><b>{PLATFORM_LABEL[k][0]}</b><span>{escape(PLATFORM_LABEL[k][1])}</span></div>
<div class="pf-bar"><i style="width:{0 if v is None else 100 * v / top:.1f}%"></i><span>{_usd(v)}</span></div></div>""" for k, v in means.items())
    monthly = "".join(f"<tr><th scope='row'>{n:,} NDAs a month</th>" + "".join(
        f"<td class='num'>{_usd(None if means[k] is None else means[k] * n, 0 if n >= 1000 else 2)}</td>" for k in PRICE_KEYS) + "</tr>" for n in VOLUMES)
    units = [math.ceil(m.chars / 1000) for m in matters]
    svc = prices.get("services", {})
    bg = svc.get("bedrock-guardrails-content-filter", {}), svc.get("bedrock-guardrails-sensitive-info", {})
    az = svc.get("azure-content-safety-text", {})
    bed_g = (sum(units) / len(units) * (bg[0]["usd_per_1k_text_units"] + bg[1]["usd_per_1k_text_units"]) / 1000
             if all(x.get("verified") for x in bg) else None)
    az_g = sum(units) / len(units) * az["usd_per_1k_text_records"] / 1000 if az.get("verified") else None
    rows = []
    for key, p in prices["models"].items():
        if key in {v for keys in PRICE_KEYS.values() for v in keys.values()}:
            ok = p.get("verified") and p.get("input") is not None
            rows.append(f"<tr><th scope='row'>{escape(key)}</th><td class='num'>{_usd(p['input'] if ok else None, 2)}</td>"
                        f"<td class='num'>{_usd(p['output'] if ok else None, 2)}</td><td class='src'>{escape(str(p.get('source', '')))}</td></tr>")
    return f"""<p class="eyebrow">Measured tokens × sourced prices · prices checked {escape(str(prices.get('checked', '')))}</p>
<h1>Cost by platform</h1>
<p class="lede">The same eight reviews, re-priced on each ecosystem's price list. The pipeline code, prompts, guardrails and evals do not change; only the two model connectors do.</p>
<section class="platforms" aria-label="Mean model cost per NDA">{bars}</section>
<table class="grid"><caption>Model cost per month</caption><thead><tr><th scope="col">Volume</th>
{''.join(f'<th scope="col" class="num">{PLATFORM_LABEL[k][0]}</th>' for k in PRICE_KEYS)}</tr></thead><tbody>{monthly}</tbody></table>
<div class="cols"><section><h2>What the difference buys</h2>
<ul class="plain"><li><b>Snazer OS</b> is cheapest because the second opinion runs on the firm's own GPU: one of the two model calls involves no third party at all. It lacks enterprise identity and a UK residency pin for Claude.</li>
<li><b>Microsoft</b> bills Claude at Anthropic's rates; the extra is the second model. It fits a firm already on Microsoft 365: approvals in Teams, documents in SharePoint, Purview over the data.</li>
<li><b>AWS</b> costs most here because keeping Claude in London (in-region) carries a 10% premium over the global endpoint. It suits a multi-tenant product sold to other firms.</li></ul></section>
<section><h2>Managed guardrails, if added</h2>
<p>Checking each NDA's text (about {sum(units) / len(units):.0f} text units of 1,000 characters) with a managed filter adds roughly:</p>
<ul class="plain"><li>AWS Bedrock Guardrails, prompt-attack and PII filters: {_usd(bed_g, 5)} per NDA</li>
<li>Azure AI Content Safety (Prompt Shields): {_usd(az_g, 5)} per NDA</li></ul>
<p class="small">Snazer OS uses the in-process pattern screen at no cost.</p></section></div>
<h2>How these figures are made</h2>
<ul class="plain small"><li>Token counts are measured on every call in the live run ({escape(run['models']['reviewer'])} reviewer, {escape(run['models']['auditor'])} second model).</li>
<li>The cloud second models are priced on the local model's token counts; their tokenisers count a little differently, so treat those as close estimates.</li>
<li>Claude Code's own small helper call is excluded, because a direct API call does not make it.</li>
<li>Lawyer time, not model cost, is the real saving, and it is not measured yet. A shadow period is how to measure it.</li></ul>
<table class="grid prices"><caption>Prices used (USD per million tokens)</caption><thead><tr><th scope="col">Price key</th><th scope="col" class="num">Input</th><th scope="col" class="num">Output</th><th scope="col">Source</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>"""


GUARDRAILS = [
    ("A counterparty hides instructions to the AI in the contract", "Pattern and hidden-character screen; contract wrapped as data; any hit blocks auto-approval", "LLM01"),
    ("Client data reaches a model provider", "Names and identifiers swapped for placeholders before any call; second model on-device; no contract text in logs", "LLM02"),
    ("Malformed output is acted on", "Schema-enforced output, validated again in code; a reviewer failure stops the run", "LLM05"),
    ("A model invents contract wording", "Every quote checked word for word against the contract", "LLM09"),
    ("A model invents or stretches a rule", "Every status must cite a playbook rule that exists, otherwise UNMAPPED", "LLM09"),
    ("One model's mistake is approved", "Blind second model; stricter answer wins; any disagreement blocks auto-approval", "LLM09"),
    ("A required clause is missing", "Coverage check against the rules marked required", "—"),
    ("The AI acts beyond its remit", "Models only classify and propose; a named lawyer decides; nothing is sent, signed or filed", "LLM06"),
    ("A temporary exception outlives its purpose", "Playbook overrides carry an expiry that code enforces", "—"),
]


def _governance(summary: dict) -> str:
    pb = yaml.safe_load(PLAYBOOK_PATH.read_text(encoding="utf-8"))
    rules = "".join(f"<tr><th scope='row'>{escape(r['id'])}</th><td>{escape(r['clause_type'].capitalize())}</td>"
                    f"<td>{'Yes' if r.get('required') else 'No'}</td><td>{'Yes' if r.get('auto_approve') else 'No, a lawyer always looks'}</td></tr>"
                    for r in pb["rules"])
    guards = "".join(f"<tr><th scope='row'>{escape(a)}</th><td>{escape(b)}</td><td>{escape(c)}</td></tr>" for a, b, c in GUARDRAILS)
    return f"""<p class="eyebrow">Decision support under a named solicitor</p>
<h1>Governance</h1>
<p class="lede">The models propose; code decides what a lawyer sees, and it fails closed. Every decision is traceable to the exact playbook version that produced it.</p>
<div class="principles">
<div><h2>A release gate</h2><p>Every change to a prompt, model or rule re-runs the labelled test set. A change ships only if nothing is approved that a lawyer would stop. In the live run: <b>{summary['false_green']}</b>.</p></div>
<div><h2>Client names stay home</h2><p>Names, emails, addresses and company numbers become placeholders before any model call. The map back to real names never leaves the machine.</p></div>
<div><h2>A tamper-evident record</h2><p>Each audit entry carries the fingerprint of the one before, so an edited or deleted entry shows. The log holds decisions, never contract text.</p></div></div>
<table class="grid"><caption>Guardrails, mapped to the OWASP Top 10 for LLM Applications (2025)</caption>
<thead><tr><th scope="col">Risk</th><th scope="col">Control in code</th><th scope="col">OWASP</th></tr></thead><tbody>{guards}</tbody></table>
<table class="grid rules"><caption>The playbook, owned by {escape(pb.get('owner', 'the legal team'))}</caption>
<thead><tr><th scope="col">Rule</th><th scope="col">Clause</th><th scope="col">Required</th><th scope="col">May skip a lawyer when GREEN</th></tr></thead><tbody>{rules}</tbody></table>
<h2>Regulation in view</h2>
<ul class="plain"><li><b>UK GDPR and the Data Protection Act 2018:</b> the firm is controller, each model provider a processor under a data processing agreement; a DPIA comes first.</li>
<li><b>SRA Standards and Regulations:</b> confidentiality, competent service and supervision of work done by software. The pipeline never sends, signs or files.</li>
<li><b>EU AI Act:</b> contract review for a firm is not Annex III high-risk; the Article 4 AI-literacy duty applies to staff who use it.</li>
<li><b>Frameworks:</b> NIST AI RMF with the Generative AI Profile, ISO/IEC 42001, OWASP LLM Top 10.</li></ul>
<p class="note">The demo calls Claude through a personal Claude Code subscription, which is acceptable for synthetic contracts only. Real client documents need a commercial API with a data processing agreement and zero data retention.</p>"""


def build(run_path: Path, out: Path, contracts_dir: Path = ROOT / "data" / "contracts", pricing_path: Path = PRICING_PATH) -> list[Path]:
    run = json.loads(run_path.read_text(encoding="utf-8"))
    prices = load_prices(pricing_path)
    rows = {row["contract"]: row for row in run["rows"]}
    matters = []
    for rv in run["reviews"]:
        rv = dict(rv, usage=[Usage(**u) for u in rv["usage"]])
        review = Review(**rv)
        text = (contracts_dir / f"{review.contract_id}.txt").read_text(encoding="utf-8")
        matters.append(Matter(review, rows.get(review.contract_id, {}), text, prices))
    files = {
        "index.html": _page("Matters", "matters", _index(matters, run["summary"], run)),
        "cost.html": _page("Cost by platform", "cost", _cost(matters, prices, run)),
        "governance.html": _page("Governance", "governance", _governance(run["summary"])),
        "assets/site.css": (Path(__file__).parent / "site.css").read_text(encoding="utf-8"),
        ".nojekyll": "",
    }
    for m in matters:
        files[f"matters/{m.r.contract_id}.html"] = _page(m.title, "matters", _matter(m), depth=1)
    written = []
    for name, content in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written
