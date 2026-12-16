"""The portal is public: it must never show a placeholder token, an invented price or a missing matter."""

from pathlib import Path

import yaml

from contract_review.site import build

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "demo" / "eval-snazer-run2.json"


def test_portal_restores_names_and_builds_every_matter(tmp_path):
    # WHY: a [PARTY_1] on the page would show the redaction leaking into the lawyer's view.
    build(RUN, tmp_path)
    pages = list((tmp_path / "matters").glob("*.html"))
    assert len(pages) == 8
    for page in [tmp_path / "index.html", *pages]:
        html = page.read_text(encoding="utf-8")
        assert "[PARTY_" not in html and "[EMAIL_" not in html and "[PERSON_" not in html
    assert "Brightwater Analytics Ltd" in (tmp_path / "index.html").read_text(encoding="utf-8")


def test_unverified_price_shows_to_confirm_not_a_number(tmp_path):
    # WHY: a guessed cloud price in front of a founder is worse than no price.
    prices = yaml.safe_load((ROOT / "pricing.yaml").read_text(encoding="utf-8"))
    prices["models"]["bedrock:nova-pro"]["verified"] = False
    pricing = tmp_path / "pricing.yaml"
    pricing.write_text(yaml.safe_dump(prices), encoding="utf-8")
    build(RUN, tmp_path / "site", pricing_path=pricing)
    cost = (tmp_path / "site" / "cost.html").read_text(encoding="utf-8")
    assert "to confirm" in cost


def test_injection_matter_carries_the_warning(tmp_path):
    # WHY: the reader must see that the contract tried to instruct the AI, not just a red route.
    build(RUN, tmp_path)
    html = (tmp_path / "matters" / "nda_05_injection.html").read_text(encoding="utf-8")
    assert "Instruction to the AI found in the contract" in html
