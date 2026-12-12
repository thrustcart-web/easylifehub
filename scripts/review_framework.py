"""Niche Pursuits-informed editorial framework for product-review content.

This module creates buyer-focused briefs and consistent topic-cluster metadata.
Blogger Apps Script injects descriptive same-cluster internal links after
publication; the language model never fabricates or writes those URLs.
"""
from __future__ import annotations

import re
from util import slugify

FRAMEWORK_VERSION = "honest-trove-review-framework-2026-12-v1"

BRAND_CLUSTERS = [
    ("dr-dennis-gross", "Dr. Dennis Gross", ("dr. dennis gross", "dr dennis gross")),
    ("alastin", "ALASTIN", ("alastin",)),
    ("dermaflash", "DERMAFLASH", ("dermaflash",)),
    ("nuface", "NuFACE", ("nuface",)),
    ("sunday-riley", "Sunday Riley", ("sunday riley",)),
    ("roche-posay", "La Roche-Posay", ("la roche-posay", "roche posay")),
    ("pmd-beauty", "PMD Beauty", ("pmd beauty",)),
    ("dyson", "Dyson", ("dyson",)),
    ("t3", "T3", ("t3 ",)),
    ("ghd", "ghd", ("ghd ",)),
    ("drybar", "Drybar", ("drybar",)),
    ("murad", "Murad", ("murad",)),
    ("obagi", "Obagi", ("obagi",)),
    ("elemis", "ELEMIS", ("elemis",)),
]


def _cluster_identity(topic: dict, niche: str, family: str, keyword: str) -> tuple[str, str, list[str]]:
    """Prefer a real brand/product family over pack-size fragments such as '1 oz'."""
    items = topic.get("items") or []
    names = " ".join(
        _text(item.get("display_name") or item.get("name"))
        for item in items if isinstance(item, dict)
    )
    haystack = (names + " " + keyword).casefold()
    family_key = re.sub(r"\b\d+(?:\.\d+)?\s*(?:fl\s*)?(?:oz|ml|l|g|kg|count|ct|pack)\b", " ", family, flags=re.I)
    family_key = re.sub(r"\s+", " ", family_key).strip(" -")
    brand_id = ""
    brand_label = ""
    for candidate_id, candidate_label, markers in BRAND_CLUSTERS:
        if any(marker in haystack for marker in markers):
            brand_id, brand_label = candidate_id, candidate_label
            break
    identity = brand_id or family_key or keyword or "products"
    label_identity = brand_label or (family_key.title() if family_key else keyword.title())
    cluster_id = slugify(f"{niche}-{identity}", 56) or slugify(niche, 40)
    cluster_label = f"{niche.title()} · {label_identity}"
    terms = []
    for value in (brand_label, family_key, keyword):
        cleaned = _text(value)
        if cleaned and cleaned.casefold() not in {x.casefold() for x in terms}:
            terms.append(cleaned)
    return cluster_id, cluster_label, terms[:8]


def _text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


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

    inferred_id, inferred_label, inferred_terms = _cluster_identity(topic, niche, family, _text(topic.get("keyword") or ""))
    cluster_label = _text(topic.get("cluster_label") or inferred_label)
    cluster_id = _text(topic.get("cluster_id") or inferred_id)
    topic["cluster_id"] = cluster_id
    topic["cluster_label"] = cluster_label
    topic["cluster_terms"] = topic.get("cluster_terms") or inferred_terms
    topic["cluster_name"] = f"{niche} | {cluster_label}"
    topic["cluster_role"] = {
        "review": "individual-product-review",
        "comparison": "head-to-head-supporting-article",
        "bestof": "category-shortlist",
        "guide": "informational-supporting-guide",
    }.get(template, "supporting-article")
    topic["search_intent"] = intent
    topic["editorial_framework_version"] = FRAMEWORK_VERSION
    return topic


def build_editorial_brief(topic: dict) -> str:
    """Create a concise, topic-specific brief using reader-first review principles."""
    template = _text(topic.get("template") or "review").lower()
    keyword = _text(topic.get("primary_query") or topic.get("keyword") or "")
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
        "Do not write URLs or links in the article. The Blogger publisher adds descriptive internal links only to matching cluster pages after publication.",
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
    return "\n".join(f"- {line}" for line in lines)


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
