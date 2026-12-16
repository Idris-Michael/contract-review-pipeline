"""Lawyer-facing HTML for one review. Re-identification happens here, locally, at render time only."""

from __future__ import annotations

from html import escape

from .redact import Redaction
from .schema import Review

_ROUTE_LABEL = {"auto_approve": "Auto-approved", "lawyer_approve": "Lawyer sign-off", "lawyer_review": "Lawyer review"}


def to_html(r: Review, red: Redaction | None = None) -> str:
    show = (lambda s: escape(red.restore(s))) if red else escape
    rows = []
    for c in sorted(r.clauses, key=lambda c: (-["auto_approve", "lawyer_approve", "lawyer_review"].index(c.route), c.index)):
        failed = ", ".join(c.reasons) or "all checks passed"
        rows.append(f"""
<article class="clause {c.route}">
  <header><h3>{escape(c.clause_type)}</h3><span class="tag s-{c.final_status}">{c.final_status}</span><span class="route">{_ROUTE_LABEL[c.route]}</span></header>
  <blockquote>{show(c.quote) or '<em>Clause not found in the contract.</em>'}</blockquote>
  {f'<p class="fix"><b>Proposed:</b> {show(c.proposed)}</p>' if c.proposed and c.final_status != 'GREEN' else ''}
  <dl><dt>Rule</dt><dd>{escape(c.rule_id or 'none (unmapped)')}</dd>
      <dt>Reviewer / auditor</dt><dd>{c.reviewer_status} / {c.auditor_status or 'no verdict'}</dd>
      <dt>Gate</dt><dd>{escape(failed)}</dd></dl>
</article>""")
    banner = ""
    if r.injection_flags:
        banner += f'<p class="alert">Text addressed to an AI reviewer was found in this contract: {escape("; ".join(r.injection_flags))}. Nothing in it can be auto-approved.</p>'
    if r.conflicts:
        banner += f'<p class="alert">Clauses that may contradict each other: {escape("; ".join(r.conflicts))}</p>'
    if r.extra.get("auditor_error"):
        banner += '<p class="alert">The auditor model did not return a usable answer, so every clause goes to a lawyer.</p>'
    return f"""<!DOCTYPE html><html lang="en-GB"><head><meta charset="utf-8"><title>Review: {escape(r.contract_id)}</title>
<style>
:root{{--ink:#1d1f24;--muted:#5d6470;--line:#d9dce1;--g:#1f7a4d;--a:#a35f00;--r:#b3261e;--u:#5b3fa0;--paper:#fbfaf7}}
body{{font:16px/1.55 Georgia,'Times New Roman',serif;color:var(--ink);background:var(--paper);max-width:860px;margin:2.5rem auto;padding:0 1.25rem}}
h1{{font-size:1.7rem;margin:0}} .meta{{color:var(--muted);font:13px/1.4 system-ui,sans-serif}}
.overall{{font:600 15px system-ui,sans-serif;margin:1.25rem 0;padding:.75rem 1rem;border-left:4px solid var(--ink);background:#fff}}
.alert{{font:14px system-ui,sans-serif;background:#fff4f2;border-left:4px solid var(--r);padding:.6rem .9rem}}
.clause{{background:#fff;border:1px solid var(--line);border-radius:6px;padding:1rem 1.2rem;margin:1rem 0}}
.clause header{{display:flex;gap:.6rem;align-items:baseline;flex-wrap:wrap}} h3{{margin:0;font-size:1.05rem;flex:1}}
.tag,.route{{font:600 12px system-ui,sans-serif;padding:.15rem .5rem;border-radius:3px}}
.route{{color:var(--muted);border:1px solid var(--line)}}
.s-GREEN{{background:#e6f4ec;color:var(--g)}} .s-AMBER{{background:#fdf1de;color:var(--a)}} .s-RED{{background:#fbe7e5;color:var(--r)}} .s-UNMAPPED{{background:#efe9fa;color:var(--u)}}
blockquote{{margin:.75rem 0;padding-left:.9rem;border-left:2px solid var(--line);color:#333}}
.fix{{background:#f6f8f4;padding:.5rem .75rem;border-radius:4px}}
dl{{display:grid;grid-template-columns:max-content 1fr;gap:.15rem .9rem;font:13px system-ui,sans-serif;color:var(--muted);margin:.5rem 0 0}} dd{{margin:0}}
</style></head><body>
<h1>Contract review</h1>
<p class="meta">{escape(r.contract_id)} · playbook {r.playbook_version} · {escape(r.platform)}{' (offline stand-in)' if r.offline else ''} · reviewer {escape(r.models['reviewer'])} · auditor {escape(r.models['auditor'])}</p>
<p class="overall">Outcome: {_ROUTE_LABEL[r.overall_route]}</p>
{banner}
<p>{show(r.summary)}</p>
{''.join(rows)}
<p class="meta">Decisions are logged on a hash-chained audit trail. This is decision support: a solicitor remains responsible for the advice.</p>
</body></html>"""
