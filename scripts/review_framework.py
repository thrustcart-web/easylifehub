"""Niche Pursuits-informed editorial framework for product-review content.

This module turns each planned topic into a buyer-focused brief and records its
topic-cluster role. It deliberately does not add internal links: Honest Trove's
current publishing rules allow Amazon product CTAs only.
"""
from __future__ import annotations

import re
from util import slugify

FRAMEWORK_VERSION = "honest-trove-review-framework-2026-12-v1"


def _text(value: object) -> str:
    return re.sub(r"\\s+", " ", str(value or "")).strip()


def decorate_topic(topic: dict) -> dict:
    """Attach stable topical-cluster and search-intent metadata in place."""
    niche = _text(topic.get("niche") or "general").lower()
    family = _text(topic.get("family") or topic.get("keyword") or "products").lower()
    template = _text(topic.get("template") or "review").lower()
    intent = _text(topic.get("search_intent") or "").lower()

    if not intent:
        intent = {
            "review": "commercial-investigation",
            "comparison": "commercial-comparison",
            "bestof": "commercial-roundup",
            "guide": "informational",
        }.get(template, "commercial-investigation")

    cluster_label = f"{niche} | {family}"
    cluster_id = slugify(f"{niche}-{family}", 56) or slugify(niche, 40)
    topic["cluster_id"] = cluster_id
    topic["cluster_name"] = cluster_label
    topic["cluster_role"] = {
        "review": "individual-product-review",
        "comparison": "head-to-head-supporting-article",
        "bestof": "category-shortlist",
        "guide": "informational-supporting-guide",
    }.get(template, "supporting-article")
    topic["search_intent"] = intent
    topic["editorial_framework_version"] = FRAMEWORK_VERSION
    topic.setdefault("editorial_brief", build_editorial_brief(topic))
    return topic


def build_editorial_brief(topic: dict) -> str:
    """Create a concise, topic-specific brief using reader-first review principles."""
    template = _text(topic.get("template") or "review").lower()
    keyword = _text(topic.get("keyword") or "")
    niche = _text(topic.get("niche") or "general")
    family = _text(topic.get("family") or keyword)
    intent = _text(topic.get("search_intent") or "commercial-investigation")
    items = topic.get("items") or []
    names = [ _text(i.get("display_name") or i.get("name")) for i in items if isinstance(i, dict) ]
    names = [n for n in names if n]

    common = [
        f"PRIMARY SEARCH INTENT: {intent}. Answer the actual question behind: {keyword}.",
        f"TOPICAL CLUSTER: {niche} / {family}. Keep the page tightly within this subject.",
        "Open with a direct, qualified answer. Do not repeat the headline as the introduction.",
        "Explain what a verified feature changes for a real user; do not merely recite specifications.",
        "Separate confirmed product-specific facts from general category advice and buyer checks.",
        "Explain practical use cases, fit, compatibility/setup checks, limitations and ownership considerations where relevant.",
        "State drawbacks only when supported by supplied evidence. Otherwise describe the trade-off or what the buyer should verify.",
        "Never claim hands-on use, testing, measurements, professional experience, customer sentiment or results that were not supplied.",
        "Use alternatives or comparisons only when the products are genuinely comparable and the supporting facts are available.",
        "Use the primary phrase naturally and cover closely related questions without keyword stuffing.",
        "Do not include prices, discounts, star ratings, review counts, customer-review summaries, a table of contents, or non-Amazon links.",
        "Do not add internal links. Cluster membership is planning metadata only under the current site-link rules.",
        "Finish with 3-5 useful FAQs that answer distinct buyer questions rather than repeat the article."
    ]

    if template == "comparison" and len(names) >= 2:
        shape = [
            f"COMPARE THESE PRODUCTS ONLY: {names[0]} and {names[1]}.",
            "Use the same decision criteria for both products so the comparison is fair.",
            "Identify where each option fits better; do not force a universal winner when evidence does not justify one.",
            "Explain the meaningful differences first, then give scenario-based guidance."
        ]
    elif template == "bestof":
        shape = [
            "This is a shortlist, not a claim that the products were physically tested or ranked in a lab.",
            "Give every included item a distinct, defensible use case; do not pad the list or invent a ranking.",
            "State the selection criteria and explain why a reader might choose one option over another."
        ]
    else:
        shape = [
            f"FOCUS PRODUCT: {names[0] if names else keyword}.",
            "Explain the product's identity and purpose using verified information only.",
            "Translate each confirmed feature into its practical benefit and explain who benefits from it.",
            "Include a careful 'what to check before buying' discussion for facts that remain unverified.",
            "Explain who may find it suitable and who should consider a different type of solution."
        ]

    if intent == "informational":
        shape.append(
            "Because the query is informational, answer the how/what/why question first; keep any product mention secondary and useful, not forced."
        )

    extra = _text(topic.get("editorial_brief"))
    lines = common + shape
    if extra and extra not in lines:
        lines.append("ADDITIONAL CURATED BRIEF: " + extra)
    return "\\n".join(f"- {line}" for line in lines)


def research_source_manifest(topic: dict) -> list[dict]:
    """Return compact source provenance for queue metadata, never for post links."""
    out = []
    for note in topic.get("tavily_research_notes") or []:
        if not isinstance(note, dict):
            continue
        url = _text(note.get("source_url"))
        domain = _text(note.get("source_domain"))
        if not (url.startswith("https://") or url.startswith("http://")):
            url = ""
        out.append({
            "matched_product": _text(note.get("matched_product")),
            "source_title": _text(note.get("source_title")),
            "source_domain": domain,
            "source_url": url,
            "source_type": _text(note.get("source_type") or "external-reference"),
        })
    return out[:4]
