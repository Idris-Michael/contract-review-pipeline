"""cr review | eval | compare | site | decide | verify-log"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audit, evals
from . import playbook as playbook_mod
from .cost import load_prices, reprice
from .pipeline import record_decision, review
from .platforms import PLATFORMS, PRICE_KEYS, snazer
from .redact import redact
from .render import to_html
from .schema import Usage

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "audit" / "audit.jsonl"
RUNS = ROOT / "runs"


def _platform(name: str, offline: bool):
    return snazer(live=not offline) if name == "snazer" else PLATFORMS[name]()


def cmd_review(a: argparse.Namespace) -> int:
    text = Path(a.contract).read_text(encoding="utf-8")
    pb = playbook_mod.load()
    r = review(text, Path(a.contract).stem, _platform(a.platform, a.offline), pb, AUDIT)
    RUNS.mkdir(exist_ok=True)
    out = Path(a.out or RUNS / f"{r.contract_id}.{r.platform}.html")
    out.write_text(to_html(r, redact(text)), encoding="utf-8")  # names restored locally, at render time only
    (out.with_suffix(".json")).write_text(r.model_dump_json(indent=2), encoding="utf-8")
    print(f"{r.contract_id}: {r.overall_route}  ({len(r.clauses)} clauses, {r.latency_ms / 1000:.1f}s)  -> {out}")
    return 0


def cmd_eval(a: argparse.Namespace) -> int:
    res = evals.run(_platform(a.platform, a.offline), playbook_mod.load(), a.only, AUDIT if a.log else None)
    RUNS.mkdir(exist_ok=True)
    tag = f"{res['platform']}{'-offline' if res['offline'] else ''}"
    path = Path(a.out or RUNS / f"eval-{tag}.json")
    path.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res["summary"], indent=2))
    for row in res["rows"]:
        if row.get("crashed") or row.get("errors") or row.get("false_green"):
            print(f"  {row['contract']}: {row.get('crashed') or '; '.join(row['errors'])} {('FALSE GREEN ' + str(row['false_green'])) if row.get('false_green') else ''}")
    print(f"written {path}")
    return 0 if res["summary"]["gate_passed"] else 1


def cmd_compare(a: argparse.Namespace) -> int:
    """Re-price the measured tokens of a live Snazer eval on each platform's price list."""
    res = json.loads(Path(a.eval_file).read_text(encoding="utf-8"))
    prices = load_prices()
    targets = {"snazer (API billing)": PRICE_KEYS["snazer"], "azure": PRICE_KEYS["azure"], "bedrock": PRICE_KEYS["bedrock"]}
    per = {k: [] for k in targets}
    for rv in res["reviews"]:
        usage = [Usage(**u) for u in rv["usage"]]
        for name, keys in targets.items():
            per[name].append(reprice(usage, keys, prices))
    print(f"Measured tokens from {a.eval_file} ({len(res['reviews'])} contracts), priced per platform:")
    for name, vals in per.items():
        costs = [c for c, _ in vals if c is not None]
        unknown = sorted({k for _, u in vals for k in u})
        line = f"${sum(costs) / len(costs):.5f} per contract" if costs and not unknown else "to confirm: " + ", ".join(unknown)
        print(f"  {name:22s} {line}")
    return 0


def cmd_site(a: argparse.Namespace) -> int:
    from .site import build  # imported here so the core CLI does not depend on the portal

    written = build(Path(a.run), Path(a.out))
    print(f"wrote {len(written)} files to {a.out}")
    return 0


def cmd_decide(a: argparse.Namespace) -> int:
    e = record_decision(AUDIT, a.contract_id, a.clause, a.approver, a.decision, a.note or "")
    print(f"logged {e['hash'][:12]}")
    return 0


def cmd_verify(a: argparse.Namespace) -> int:
    ok, msg = audit.verify(Path(a.path or AUDIT))
    print(msg)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cr", description="Dual-model NDA review")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("review", "eval"):
        s = sub.add_parser(name)
        s.add_argument("--platform", choices=list(PLATFORMS), default="snazer")
        s.add_argument("--offline", action="store_true", help="snazer only: scripted stand-in instead of live models")
        s.add_argument("--out")
        if name == "review":
            s.add_argument("contract")
        else:
            s.add_argument("--only", nargs="*")
            s.add_argument("--log", action="store_true", help="write eval runs to the audit log")
    c = sub.add_parser("compare")
    c.add_argument("eval_file")
    st = sub.add_parser("site", help="build the static review portal from a recorded eval run")
    st.add_argument("--run", default=str(ROOT / "demo" / "eval-snazer-run2.json"))
    st.add_argument("--out", default=str(ROOT / "docs"))
    d = sub.add_parser("decide")
    d.add_argument("contract_id")
    d.add_argument("clause", type=int)
    d.add_argument("--approver", required=True)
    d.add_argument("--decision", choices=["accept", "reject", "edit"], required=True)
    d.add_argument("--note")
    v = sub.add_parser("verify-log")
    v.add_argument("--path")
    a = p.parse_args(argv)
    return {"review": cmd_review, "eval": cmd_eval, "compare": cmd_compare, "site": cmd_site, "decide": cmd_decide, "verify-log": cmd_verify}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
