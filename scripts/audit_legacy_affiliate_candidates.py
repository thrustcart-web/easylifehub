#!/usr/bin/env python3
"""Freshly audit curated legacy affiliate ASIN candidates with capped Apify runs.

This script only adds fresh, exact-title-matched IN_STOCK products to the
Blogger repair manifest. It never edits Blogger posts or article HTML.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from product_resolver import (
    ProductResolutionError,
    STOCK_ALLOWED,
    _apify_get_items_by_asin,
    title_matches,
)

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES_PATH = ROOT / "content" / "affiliate-repair" / "legacy-candidate-audit.json"
MANIFEST_PATH = ROOT / "content" / "affiliate-repair" / "live-repair-manifest.json"
REPORT_PATH = ROOT / "reports" / "affiliate-repair" / "legacy-candidate-audit.json"
STOCK_MAX_AGE_SECONDS = 24 * 60 * 60


def utc_iso(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    if os.environ.get("ALLOW_PAID_LOOKUP", "").strip().lower() != "true":
        raise SystemExit(
            "SKIPPED: set ALLOW_PAID_LOOKUP=true by explicitly enabling the manual workflow input."
        )
    if os.environ.get("APIFY_SPEND_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        raise SystemExit("SKIPPED: APIFY_SPEND_ENABLED is not enabled for this manual run.")

    token = (os.environ.get("TEST_API") or os.environ.get("APIFY_API_TOKEN") or "").strip()
    if not token:
        raise SystemExit("ERROR: TEST_API / APIFY_API_TOKEN secret is missing.")

    candidates = json.loads(CANDIDATES_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if candidates.get("version") != 1 or not isinstance(candidates.get("products"), list):
        raise SystemExit("ERROR: candidate file has an invalid structure.")
    if manifest.get("version") != 1 or not isinstance(manifest.get("products"), list):
        raise SystemExit("ERROR: live repair manifest has an invalid structure.")

    rows = candidates["products"]
    asins = [str(row.get("asin") or "").strip().upper() for row in rows]
    if len(set(asins)) != len(asins):
        raise SystemExit("ERROR: duplicate ASINs exist in the candidate file.")
    if not rows:
        raise SystemExit("ERROR: there are no candidate ASINs to audit.")

    actor_runs = (len(rows) + 2) // 3
    print(f"Candidate products: {len(rows)}")
    print(f"Apify detail checks: {actor_runs} actor runs maximum")
    print(f"Maximum total actor charge: USD {actor_runs * 0.015:.3f}")

    stock_by_asin = _apify_get_items_by_asin(asins, token)
    now = int(datetime.now(timezone.utc).timestamp())
    existing_asins = {
        str(row.get("asin") or "").strip().upper()
        for row in manifest["products"]
        if row.get("asin")
    }
    existing_titles = {
        " ".join(str(row.get("post_title") or "").lower().split())
        for row in manifest["products"]
        if row.get("post_title")
    }
    seen_parent_asins: set[str] = set()
    for row in manifest["products"]:
        parent = str(row.get("parent_asin") or "").strip().upper()
        if parent:
            seen_parent_asins.add(parent)

    added = []
    results = []
    for candidate in rows:
        asin = str(candidate.get("asin") or "").strip().upper()
        expected = str(candidate.get("expected_product_terms") or "").strip()
        post_title = str(candidate.get("post_title") or "").strip()
        product_name = expected or str(candidate.get("product_name") or asin)
        result = stock_by_asin.get(asin)
        if not result:
            results.append({
                "post_title": post_title, "asin": asin, "status": "NOT_RETURNED",
                "eligible": False, "reason": "Apify did not return a product-detail record."
            })
            continue

        observed_title = str(result.get("title") or "").strip()
        availability = str(result.get("availability_type") or "UNKNOWN").upper()
        checked_at = int(result.get("stock_checked_at") or 0)
        age = now - checked_at
        fresh = checked_at > 0 and 0 <= age <= STOCK_MAX_AGE_SECONDS
        identity_ok = bool(observed_title and expected and title_matches(expected, observed_title))
        parent_asin = str(result.get("parent_asin") or asin).strip().upper()

        reason_parts = []
        if not identity_ok:
            reason_parts.append("Amazon title did not contain every expected product term.")
        if availability not in STOCK_ALLOWED:
            reason_parts.append(f"Availability is {availability}, not an allowed in-stock state.")
        if not fresh:
            reason_parts.append("Stock evidence is missing, future-dated, or older than 24 hours.")
        if asin in existing_asins:
            reason_parts.append("ASIN already exists in the repair manifest.")
        if " ".join(post_title.lower().split()) in existing_titles:
            reason_parts.append("Article already has a manifest entry.")
        if parent_asin in seen_parent_asins:
            reason_parts.append("Parent ASIN is already assigned in the repair manifest.")

        eligible = not reason_parts
        entry = {
            "post_title": post_title,
            "required_phrase": str(candidate.get("required_phrase") or "").strip(),
            "asin": asin,
            "product_name": product_name,
            "verified_product_title": observed_title,
            "observed_amazon_title": observed_title,
            "identity_mode": "exact_title",
            "availability_type": availability,
            "stock_source": "apify",
            "stock_checked_at": checked_at,
            "parent_asin": parent_asin,
            "stock_evidence": str(
                result.get("availability_text") or result.get("inStockText") or
                result.get("availability") or availability
            )
        }
        results.append({
            "post_title": post_title,
            "asin": asin,
            "observed_title": observed_title,
            "availability_type": availability,
            "stock_checked_at": checked_at,
            "stock_checked_at_utc": utc_iso(checked_at) if checked_at else "",
            "identity_match": identity_ok,
            "fresh_stock_evidence": fresh,
            "eligible": eligible,
            "reason": "; ".join(reason_parts),
            "editorial_note": candidate.get("editorial_note", "")
        })
        if eligible:
            added.append(entry)
            existing_asins.add(asin)
            existing_titles.add(" ".join(post_title.lower().split()))
            seen_parent_asins.add(parent_asin)

    if added:
        manifest["products"].extend(added)
        manifest["generated_at"] = utc_iso(now)
        manifest["source"] = (
            str(manifest.get("source") or "").rstrip(".") +
            f"; fresh Apify legacy candidate audit at {utc_iso(now)}"
        )
        manifest["rule"] = (
            "Exact Amazon product-title identity plus explicit fresh IN_STOCK evidence "
            "from Apify; user_amazon_page entries require manual_verified=true and the "
            "same 24-hour freshness limit; unique ASIN and parent ASIN across posts."
        )
        MANIFEST_PATH.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    report = {
        "checked_at": now,
        "checked_at_utc": utc_iso(now),
        "stock_valid_hours": 24,
        "candidate_count": len(rows),
        "asin_checks_returned": len(stock_by_asin),
        "eligible_and_added_to_manifest": len(added),
        "rejected_or_unresolved": len(rows) - len(added),
        "actor_runs_maximum": actor_runs,
        "max_total_actor_charge_usd": round(actor_runs * 0.015, 3),
        "results": results,
        "added_manifest_entries": added,
        "excluded_articles": candidates.get("exclusions", []),
        "blogger_modified": False
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("LEGACY AFFILIATE CANDIDATE AUDIT COMPLETE")
    print(json.dumps({
        key: report[key] for key in (
            "candidate_count", "asin_checks_returned", "eligible_and_added_to_manifest",
            "rejected_or_unresolved", "actor_runs_maximum", "max_total_actor_charge_usd"
        )
    }, indent=2))
    print(f"Report: {REPORT_PATH.relative_to(ROOT)}")
    print(f"Manifest: {MANIFEST_PATH.relative_to(ROOT)}")
    print("Blogger modified: NO")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ProductResolutionError as exc:
        raise SystemExit(f"APIFY PRODUCT AUDIT FAILED: {exc}") from exc
