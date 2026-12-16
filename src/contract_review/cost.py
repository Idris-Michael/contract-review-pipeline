"""Turns measured token counts into money. Unverified prices give None, never a guessed number."""

from __future__ import annotations

from pathlib import Path

import yaml

from .schema import Usage

PRICING_PATH = Path(__file__).resolve().parents[2] / "pricing.yaml"
CLI_NAME_TO_KEY = {"claude-sonnet-5-5": "claude-sonnet-5-5", "claude-haiku-5-5": "claude-haiku-5-5", "claude-opus-5-5": "claude-opus-5-5"}


def load_prices(path: Path = PRICING_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def usage_cost(u: Usage, key: str, prices: dict) -> float | None:
    p = prices["models"].get(key)
    if not p or not p.get("verified") or p.get("input") is None:
        return None
    return (u.input_tokens * p["input"] + u.output_tokens * p["output"]
            + u.cache_read_tokens * p.get("cache_read", p["input"]) + u.cache_write_tokens * p.get("cache_write", p["input"])) / 1e6


def price_key(u: Usage, platform_keys: dict[str, str]) -> str:
    """CLI runs report the real model names (including Claude Code's own small helper call)."""
    if u.model in CLI_NAME_TO_KEY:
        return CLI_NAME_TO_KEY[u.model]
    return platform_keys.get(u.role, u.model)


def review_cost(usage: list[Usage], platform_keys: dict[str, str], prices: dict) -> tuple[float | None, list[str]]:
    total, unknown = 0.0, []
    for u in usage:
        key = price_key(u, platform_keys)
        c = usage_cost(u, key, prices)
        if c is None:
            unknown.append(key)
        else:
            total += c
    return (None if unknown else round(total, 6)), sorted(set(unknown))


def reprice(usage: list[Usage], target_keys: dict[str, str], prices: dict) -> tuple[float | None, list[str]]:
    """Same measured tokens, another platform's prices. Drops CLI helper calls (an API call has none)."""
    core = [u for u in usage if u.model not in ("claude-haiku-5-5",)]
    total, unknown = 0.0, []
    for u in core:
        key = target_keys[u.role]
        c = usage_cost(u, key, prices)
        if c is None:
            unknown.append(key)
        else:
            total += c
    return (None if unknown else round(total, 6)), sorted(set(unknown))
