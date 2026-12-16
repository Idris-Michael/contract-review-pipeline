"""One pipeline, three ecosystems. A platform supplies two models and names the managed service
that does each stage. The pipeline code, prompts, guardrails and evals are identical across all three.

snazer   - Snazer OS (the operator's stack): Claude via `claude -p` + local Qwen via Ollama. Runs live.
azure    - Microsoft: Claude on Microsoft Foundry + an OpenAI model on Foundry. Offline stand-in unless configured.
bedrock  - AWS: Claude on Amazon Bedrock + Amazon Nova via the Converse API. Offline stand-in unless configured.

Offline runs use the scripted stand-in and are labelled offline in every result. The live cloud
connectors below are written against the documented SDKs but have NOT been run: no cloud account
is configured for this project.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any

from .llm import LLM, ClaudeCliLLM, OllamaLLM, ScriptedLLM
from .schema import Usage


@dataclass
class Platform:
    name: str
    reviewer: LLM
    auditor: LLM
    offline: bool
    # stage -> managed service that does it on this platform
    stages: dict[str, str] = field(default_factory=dict)
    # pricing.yaml keys for the reviewer and auditor models on this platform
    price_keys: dict[str, str] = field(default_factory=dict)


STAGES = {
    "snazer": {
        "pii_redaction": "regex pseudonymiser in-process (upgrade: Microsoft Presidio, local)",
        "injection_screen": "pattern screen in-process + delimiter neutralising",
        "reviewer_model": "Claude Sonnet 5.5 via claude -p (subscription) or the Claude API",
        "auditor_model": "Qwen3.5 9B on local Ollama (GTX 1080 Ti) - contract text never leaves the machine",
        "policy_gate": "guardrails.route_for (code)",
        "human_approval": "hub approval gate + Telegram card (approvalGate.ts)",
        "audit_log": "hash-chained JSONL",
        "evals": "evals.py gold set + false-GREEN gate in CI",
        "secrets": "Windows user env / .env.local (not in repo)",
        "data_residency": "auditor: on-device. reviewer: Anthropic API, global by default; inference_geo='us' is the only pin offered",
    },
    "azure": {
        "pii_redaction": "Azure AI Language PII detection (or Presidio in a container)",
        "injection_screen": "Azure AI Content Safety Prompt Shields (document attacks)",
        "reviewer_model": "Claude Sonnet 5.5 on Microsoft Foundry (billed via Microsoft Marketplace)",
        "auditor_model": "OpenAI model deployed on Foundry (e.g. a GPT-5.4 mini deployment) in a UK/EU region",
        "policy_gate": "same code, hosted on Azure Container Apps / Functions",
        "human_approval": "Teams Adaptive Card via Power Automate Approvals",
        "audit_log": "same chain, written to immutable Blob storage (WORM policy); Purview for data map",
        "evals": "Foundry evaluation SDK + the same gold set",
        "secrets": "Key Vault + managed identity (Entra ID), no keys in code",
        "data_residency": "region choice per deployment; Private Link; check each model's deployment type (Global / Data Zone / Regional)",
    },
    "bedrock": {
        "pii_redaction": "Bedrock Guardrails sensitive-information filter (or Amazon Comprehend PII)",
        "injection_screen": "Bedrock Guardrails prompt-attack filter",
        "reviewer_model": "Claude Sonnet 5.5 on Amazon Bedrock",
        "auditor_model": "Amazon Nova via the Converse API",
        "policy_gate": "same code, hosted on Lambda; Step Functions for the flow",
        "human_approval": "Step Functions waitForTaskToken + an approval UI or Slack/Teams message",
        "audit_log": "same chain, written to S3 with Object Lock; CloudTrail for API calls",
        "evals": "Bedrock model evaluation + the same gold set",
        "secrets": "IAM roles (no keys), KMS for encryption at rest, Secrets Manager",
        "data_residency": "eu-west-2 (London) where the model is offered there; cross-region inference profiles move data, check before enabling",
    },
}


# pricing.yaml keys per platform: who bills each model call. Used by `cr compare` and the portal.
PRICE_KEYS = {
    "snazer": {"reviewer": "claude-sonnet-5-5", "auditor": "local-ollama"},
    "azure": {"reviewer": "foundry:claude-sonnet-5-5", "auditor": "foundry:gpt-5.4-mini"},
    "bedrock": {"reviewer": "bedrock:claude-sonnet-5-5", "auditor": "bedrock:nova-pro"},
}


def snazer(live: bool = True) -> Platform:
    if live:
        rev, aud = ClaudeCliLLM("claude-sonnet-5-5"), OllamaLLM()
    else:
        rev, aud = ScriptedLLM("scripted-reviewer"), ScriptedLLM("scripted-auditor")
    return Platform("snazer", rev, aud, offline=not live, stages=STAGES["snazer"],
                    price_keys=PRICE_KEYS["snazer"])


def azure() -> Platform:
    if os.environ.get("AZURE_FOUNDRY_RESOURCE") and os.environ.get("AZURE_AI_PROJECT_ENDPOINT"):
        rev: LLM = AnthropicSdkLLM(_foundry_client(), os.environ.get("AZURE_CLAUDE_DEPLOYMENT", "claude-sonnet-5-5"))
        aud: LLM = FoundryResponsesLLM(os.environ["AZURE_AI_PROJECT_ENDPOINT"], os.environ.get("AZURE_AUDITOR_DEPLOYMENT", "gpt-5.4-mini"))
        offline = False
    else:
        rev, aud, offline = ScriptedLLM("offline:claude-sonnet-5-5@foundry"), ScriptedLLM("offline:gpt-5.4-mini@foundry"), True
    return Platform("azure", rev, aud, offline, STAGES["azure"],
                    PRICE_KEYS["azure"])


def bedrock() -> Platform:
    if os.environ.get("BEDROCK_LIVE") == "1":
        region = os.environ.get("AWS_REGION", "eu-west-2")
        rev: LLM = AnthropicSdkLLM(_bedrock_client(region), "anthropic.claude-sonnet-5-5")
        aud: LLM = ConverseLLM(region, os.environ.get("BEDROCK_AUDITOR_MODEL", "amazon.nova-pro-v1:0"),
                               os.environ.get("BEDROCK_GUARDRAIL_ID"), os.environ.get("BEDROCK_GUARDRAIL_VERSION"))
        offline = False
    else:
        rev, aud, offline = ScriptedLLM("offline:claude-sonnet-5-5@bedrock"), ScriptedLLM("offline:nova-pro@bedrock"), True
    return Platform("bedrock", rev, aud, offline, STAGES["bedrock"],
                    PRICE_KEYS["bedrock"])


PLATFORMS = {"snazer": snazer, "azure": azure, "bedrock": bedrock}


# ── Live cloud connectors (untested: no cloud account configured) ─────────────

def _bedrock_client(region: str) -> Any:
    from anthropic import AnthropicBedrockMantle  # extra: bedrock
    return AnthropicBedrockMantle(aws_region=region)


def _foundry_client() -> Any:
    from anthropic import AnthropicFoundry  # extra: azure
    return AnthropicFoundry(api_key=os.environ["ANTHROPIC_FOUNDRY_API_KEY"], resource=os.environ["AZURE_FOUNDRY_RESOURCE"])


class AnthropicSdkLLM:
    """Claude through the Anthropic SDK's platform client (Bedrock Mantle or Foundry), structured output."""

    measured = True

    def __init__(self, client: Any, model: str) -> None:
        self.client, self.model = client, model

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]:
        t0 = time.perf_counter()
        r = self.client.messages.create(
            model=self.model, max_tokens=16000,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],  # playbook prefix is cached
            messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
        if r.stop_reason == "refusal":
            raise RuntimeError(f"model refused: {getattr(r.stop_details, 'category', None)}")
        text = next(b.text for b in r.content if b.type == "text")
        u = r.usage
        return json.loads(text), [Usage(role=role, model=self.model, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                                        cache_read_tokens=u.cache_read_input_tokens or 0, cache_write_tokens=u.cache_creation_input_tokens or 0,
                                        latency_ms=round((time.perf_counter() - t0) * 1000, 1))]


class ConverseLLM:
    """Bedrock Converse API, optionally with a Bedrock Guardrail attached to the call."""

    measured = True

    def __init__(self, region: str, model: str, guardrail_id: str | None = None, guardrail_version: str | None = None) -> None:
        import boto3  # extra: bedrock
        self.client, self.model = boto3.client("bedrock-runtime", region_name=region), model
        self.guardrail = {"guardrailIdentifier": guardrail_id, "guardrailVersion": guardrail_version} if guardrail_id else None

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]:
        kwargs: dict[str, Any] = {
            "modelId": self.model,
            "system": [{"text": f"{system}\n\nReply with JSON only, matching this schema:\n{json.dumps(schema)}"}],
            "messages": [{"role": "user", "content": [{"text": prompt}]}],
            "inferenceConfig": {"maxTokens": 8000, "temperature": 0},
        }
        if self.guardrail:
            kwargs["guardrailConfig"] = self.guardrail
        t0 = time.perf_counter()
        r = self.client.converse(**kwargs)
        if r.get("stopReason") == "guardrail_intervened":
            raise RuntimeError("Bedrock guardrail intervened")
        text = r["output"]["message"]["content"][0]["text"]
        u = r.get("usage", {})
        return json.loads(text.strip().removeprefix("```json").removesuffix("```")), [
            Usage(role=role, model=self.model, input_tokens=u.get("inputTokens", 0), output_tokens=u.get("outputTokens", 0),
                  latency_ms=round((time.perf_counter() - t0) * 1000, 1))]


class FoundryResponsesLLM:
    """OpenAI model deployed in a Foundry project, through azure-ai-projects 2.x."""

    measured = True

    def __init__(self, endpoint: str, deployment: str) -> None:
        from azure.ai.projects import AIProjectClient  # extra: azure
        from azure.identity import DefaultAzureCredential
        self.client = AIProjectClient(endpoint=endpoint, credential=DefaultAzureCredential()).get_openai_client()
        self.model = deployment

    def complete_json(self, role: str, system: str, prompt: str, schema: dict[str, Any]) -> tuple[dict, list[Usage]]:
        t0 = time.perf_counter()
        r = self.client.responses.create(
            model=self.model, instructions=system, input=prompt,
            text={"format": {"type": "json_schema", "name": "audit", "schema": schema, "strict": True}},
        )
        u = r.usage
        return json.loads(r.output_text), [Usage(role=role, model=self.model, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
                                                 latency_ms=round((time.perf_counter() - t0) * 1000, 1))]
