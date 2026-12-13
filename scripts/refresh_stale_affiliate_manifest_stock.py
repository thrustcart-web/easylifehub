#!/usr/bin/env python3
"""Refresh expired stock evidence for ten existing, still-unlinked Blogger products.

This performs only capped Amazon product-detail checks and updates matching
manifest rows. It never edits Blogger. Every returned item must match the
expected product identity and report fresh, explicit IN_STOCK evidence.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from product_resolver import (
    ProductResolutionError,
    STOCK_ALLOWED,
    _apify_get_items_by_asin,
    title_matches,
)

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "content" / "affiliate-repair" / "live-repair-manifest.json"
REPORT_PATH = ROOT / "reports" / "affiliate-repair" / "stale-manifest-refresh.json"

# These are precisely the ten manifest rows that the latest Blogger repair
# skipped because their stock evidence had aged beyond the 24-hour limit.
TARGETS = {
    "B0FR8Q9PSG": "3 Pack Legal Pads",
    "B0G2D1R15Q": "Ring Battery Doorbell 2K",
    "B0HQCDLJP9": "Stud Finder",
    "B0DXTY57D2": "Fit Simplify Resistance Loop Exercise Bands",
    "B0DDXNWMQC": "G4Free 20L Foldable Daypack",
    "B0B9NNWXVP": "MNN 15.6 1080P Portable Monitor",
    "B0BHSX8PYZ": "3 Pack 10 inch Plant Pots",
    "B08QXB9BH5": "Ninja CREAMi NC301",
    "B0084O4LIG": "HIC Kitchen Mortar and Pestle Set",
    "B0DGXS5SKL": "Stainless Steel Cat Litter Scoop",
}
MAX_AGE_SECONDS = 24 * 60 * 60


def utc_iso(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    if os.environ.get("ALLOW_PAID_LOOKUP", "").strip().lower() != "true":
        raise SystemExit("SKIPPED: manual workflow input did not authorize paid lookup.")
    if os.environ.get("APIFY_SPEND_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        raise SystemExit("SKIPPED: APIFY_SPEND_ENABLED is not enabled.")

    token = (os.environ.get("TEST_API") or os.environ.get("APIFY_API_TOKEN") or "").strip()
    if not token:
        raise SystemExit("ERROR: TEST_API / APIFY_API_TOKEN secret is missing.")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if manifest.get("version") != 1 or not isinstance(manifest.get("products"), list):
        raise SystemExit("ERROR: live repair manifest has an invalid structure.")

    rows_by_asin = {}
    for row in manifest["products"]:
        asin = str(row.get("asin") or "").strip().upper()
        if asin in TARGETS:
            if asin in rows_by_asin:
                raise SystemExit(f"ERROR: duplicate manifest row for target ASIN {asin}.")
            rows_by_asin[asin] = row

    missing_rows = sorted(set(TARGETS) - set(rows_by_asin))
    if missing_rows:
        raise SystemExit("ERROR: target ASINs missing from manifest: " + ", ".join(missing_rows))

    asins = list(TARGETS)
    actor_runs = (len(asins) + 2) // 3
    max_charge = actor_runs * 0.015
    print(f"Target existing manifest rows: {len(asins)}")
    print(f"Apify product-detail actor runs: at most {actor_runs}")
    print(f"Maximum aggregate actor charge: USD {max_charge:.3f}")

    stock_by_asin = _apify_get_items_by_asin(asins, token)
    now = int(datetime.now(timezone.utc).timestamp())

    # A parent ASIN cannot be shared with another post's product.
    other_parent_asins = set()
    for row in manifest["products"]:
        asin = str(row.get("asin") or "").strip().upper()
        if asin in TARGETS:
            continue
        parent = str(row.get("parent_asin") or asin).strip().upper()
        if parent:
            other_parent_asins.add(parent)

    results = []
    refreshed = []
    assigned_parent_asins = set(other_parent_asins)
    for asin, expected_terms in TARGETS.items():
        row = rows_by_asin[asin]
        found = stock_by_asin.get(asin)
        if not found:
            results.append({
                "post_title": row.get("post_title", ""),
                "asin": asin,
                "status": "NOT_RETURNED",
                "refreshed": False,
                "reason": "Apify did not return a product-detail record."
            })
            continue

        observed_title = str(found.get("title") or "").strip()
        availability = str(found.get("availability_type") or "UNKNOWN").upper()
        checked_at = int(found.get("stock_checked_at") or 0)
        age = now - checked_at
        fresh = checked_at > 0 and 0 <= age <= MAX_AGE_SECONDS
        identity_ok = bool(observed_title and title_matches(expected_terms, observed_title))
        parent_asin = str(found.get("parent_asin") or asin).strip().upper()

        reasons = []
        if not identity_ok:
            reasons.append("Amazon title did not match the expected product identity.")
        if availability not in STOCK_ALLOWED:
            reasons.append(f"Availability is {availability}, not an allowed in-stock state.")
        if not fresh:
            reasons.append("Stock evidence is missing, future-dated, or older than 24 hours.")
        if parent_asin in assigned_parent_asins:
            reasons.append("Parent ASIN is already assigned to another post or refreshed candidate.")

        eligible = not reasons
        if eligible:
            row["verified_product_title"] = observed_title
            row["observed_amazon_title"] = observed_title
            row["identity_mode"] = "exact_title"
            row["availability_type"] = availability
            row["stock_source"] = "apify"
            row["stock_checked_at"] = checked_at
            row["parent_asin"] = parent_asin
            row["stock_evidence"] = str(
                found.get("availability_text") or found.get("inStockText") or
                found.get("availability") or availability
            )
            refreshed.append({"post_title": row.get("post_title", ""), "asin": asin})
            assigned_parent_asins.add(parent_asin)

        results.append({
            "post_title": row.get("post_title", ""),
            "asin": asin,
            "observed_title": observed_title,
            "availability_type": availability,
            "stock_checked_at": checked_at,
            "stock_checked_at_utc": utc_iso(checked_at) if checked_at else "",
            "identity_match": identity_ok,
            "fresh_stock_evidence": fresh,
            "refreshed": eligible,
            "reason": "; ".join(reasons)
        })

    if refreshed:
        manifest["generated_at"] = utc_iso(now)
        manifest["source"] = (
            str(manifest.get("source") or "").rstrip(".") +
            f"; refreshed stale stock evidence for {len(refreshed)} existing products at {utc_iso(now)}"
        )
        MANIFEST_PATH.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    report = {
        "checked_at": now,
        "checked_at_utc": utc_iso(now),
        "stock_valid_hours": 24,
        "candidate_count": len(asins),
        "asin_checks_returned": len(stock_by_asin),
        "refreshed_existing_manifest_entries": len(refreshed),
        "rejected_or_unresolved": len(asins) - len(refreshed),
        "actor_runs_maximum": actor_runs,
        "max_total_actor_charge_usd": round(max_charge, 3),
        "results": results,
        "refreshed_entries": refreshed,
        "blogger_modified": False
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print("STALE MANIFEST STOCK REFRESH COMPLETE")
    print(json.dumps({
        key: report[key] for key in (
            "candidate_count", "asin_checks_returned",
            "refreshed_existing_manifest_entries", "rejected_or_unresolved",
            "actor_runs_maximum", "max_total_actor_charge_usd"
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
        raise SystemExit(f"APIFY STOCK REFRESH FAILED: {exc}") from exc
