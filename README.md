# Contract review pipeline v2

[![CI](https://github.com/Idris-Michael/contract-review-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Idris-Michael/contract-review-pipeline/actions/workflows/ci.yml) ![Ecosystem: Snazer OS / Foundry / Bedrock](https://img.shields.io/badge/ecosystem-Snazer%20OS%20%2F%20Foundry%20%2F%20Bedrock-14213d) ![Licence: MIT](https://img.shields.io/badge/licence-MIT-9a7b3f)

Two models review each NDA against a firm's playbook, and deterministic code decides what reaches a lawyer.
It is a rebuild of the May 2026 "Legal Pioneer Pipeline", with the same pipeline running on three ecosystems:
Snazer OS (live), Microsoft Foundry and Amazon Bedrock (adapters, run offline until an account is configured).

![How a review flows: two readers, the stricter answer wins, code sets the route](docs/demo.gif)

- **Review portal** (static, built from a measured run on synthetic NDAs): https://idris-michael.github.io/contract-review-pipeline/
- **90-second demo video**: [v2.0.0 release](https://github.com/Idris-Michael/contract-review-pipeline/releases/tag/v2.0.0)
- **Technical report** (governance, guardrails, evals, cost, data protection): [docs/REPORT.md](docs/REPORT.md)

## Measured results

Two live runs on 8 synthetic NDAs (16 December 2026), Claude Sonnet 5.5 reviewing and a local Qwen 3.5 9B auditing blind:

| | |
|---|---|
| Clauses approved that a lawyer would have stopped (release gate) | 0 in both runs |
| Planted problems caught (prompt injection, missing clause, clause outside the playbook) | all |
| Quotes found word for word in the contract | 100% |
| Cost per contract, same measured tokens priced per platform | Snazer OS $0.022 · Microsoft $0.028 · AWS London $0.031 |
| At 1,000 NDAs a month | $22 · $28 · $31 |

Cloud prices come from the providers' price lists (AWS Price List API, Azure Retail Prices API, Anthropic pricing), checked 16 December 2026; sources are in `pricing.yaml`.
The cloud auditors are priced on the local model's token counts until a live run on each account.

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
uv run pytest                                   # 20 tests, each names the risk it covers
uv run cr eval --platform snazer --offline      # scripted stand-in: free, checks the wiring
uv run cr eval --platform snazer                # live: Claude via `claude -p` + local Ollama model
uv run cr review data/contracts/nda_05_injection.txt   # writes runs/<id>.snazer.html for the lawyer
uv run cr compare runs/eval-snazer.json         # same measured tokens, priced per platform
uv run cr decide nda_05_injection 5 --approver "A. Solicitor" --decision reject
uv run cr verify-log                            # detects any edited or deleted audit entry
uv run cr site                                  # rebuilds the review portal in docs/ from demo/eval-snazer-run2.json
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
| `src/contract_review/site.py` | The static review portal (matter list, clause review, cost, governance) |
| `demo/eval-snazer-run2.json` | The measured live run the portal is built from (synthetic contracts) |
| `docs/` | The generated portal (served by GitHub Pages) and the technical report |

All contracts and companies in `data/` are fictional. The demo runs on synthetic data only: see the report, section 6, before any real client document goes near it.

Decision support only: a solicitor remains responsible for the advice.

## Licence

MIT. See [LICENSE](LICENSE).
