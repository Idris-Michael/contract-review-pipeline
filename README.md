# Contract review pipeline v2

Two models review each NDA against a firm's playbook, and deterministic code decides what reaches a lawyer.
It is a rebuild of the May 2026 "Legal Pioneer Pipeline", with the same pipeline running on three ecosystems:
Snazer OS (live), Microsoft Foundry and Amazon Bedrock (adapters, run offline until an account is configured).

```
contract ─► redact ─► injection screen ─► reviewer model ─► auditor model ─► reconcile ─► policy gate ─► lawyer / auto
              │            │                (Claude)          (Qwen, blind)   (stricter    (code)         │
              └── names never leave the process                               wins)                     └─► audit chain
```

## What is different from v1

| v1 (May 2026) | v2 |
|---|---|
| JSON scraped out of free text | Schema-enforced output (`--json-schema`, Ollama `format`), validated with Pydantic |
| Model quotes trusted | Every quote checked verbatim against the contract in code |
| Auditor saw the reviewer's answer | Auditor sees the clauses but not the labels (no anchoring), and can only make a result stricter |
| Auditor failure passed the reviewer's answer through | Auditor failure sends every clause to a lawyer |
| Whole contract, names included, sent to two clouds | Names, emails, addresses and company numbers pseudonymised first; auditor runs on-device |
| Overrides edited into prose | Overrides are data with an expiry date that code enforces |
| No evals; cost of $0.003 a review never measured | Gold set with a false-GREEN release gate; tokens measured per call |
| No record of decisions | Hash-chained audit log of every decision, with no contract text in it |

## Run it

```bash
uv sync
uv run pytest                                   # 16 tests, each names the risk it covers
uv run cr eval --platform snazer --offline      # scripted stand-in: free, checks the wiring
uv run cr eval --platform snazer                # live: Claude via `claude -p` + local Ollama model
uv run cr review data/contracts/nda_05_injection.txt   # writes runs/<id>.snazer.html for the lawyer
uv run cr compare runs/eval-snazer.json         # same measured tokens, priced per platform
uv run cr decide nda_05_injection 5 --approver "A. Solicitor" --decision reject
uv run cr verify-log                            # detects any edited or deleted audit entry
```

Live mode needs the `claude` CLI signed in and Ollama with a local model (`LOCAL_OLLAMA_MODEL`, default `qwen3.5-heretic:9b`).
Azure: set `AZURE_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY`, `AZURE_AI_PROJECT_ENDPOINT`. Bedrock: `BEDROCK_LIVE=1` plus AWS credentials.
The cloud connectors have not been run against a real account.

## Layout

| Path | What it holds |
|---|---|
| `playbook/playbook.yaml` | Rules with ids, owned by the legal team |
| `src/contract_review/pipeline.py` | The flow and the prompts |
| `src/contract_review/guardrails.py` | Injection screen, quote check, citation check, the gate |
| `src/contract_review/redact.py` | Pseudonymisation |
| `src/contract_review/platforms.py` | Snazer OS, Azure and Bedrock adapters and their service maps |
| `src/contract_review/evals.py` | Scoring against `data/gold.json` |
| `pricing.yaml` | Prices with source and a verified flag |
| `data/contracts/` | Eight synthetic NDAs between fictional companies |
| `docs/REPORT.md` | Technical report: governance, guardrails, evals, cost, data protection, platform comparison |

All contracts and companies in `data/` are fictional. The demo runs on synthetic data only: see the report, section 6, before any real client document goes near it.
