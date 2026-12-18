#!/usr/bin/env python3
"""Read-only Creators API audit for four phase-one Honest Trove products.

Checks the exact existing ASIN first. If it is not explicitly in stock,
searches for possible in-stock alternatives. No candidate is automatically
selected, linked, or sent to Blogger; a human must compare the exact model,
variant, voltage/capacity and intended use before drafting an affiliate CTA.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib import request as urlrequest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from product_resolver import (  # noqa: E402
    CREATORS_GET_ITEMS_URL,
    ProductResolutionError,
    _creators_access_token,
    _creators_catalog_json,
    _creators_get_items_by_asin,
    _creators_partner_settings,
    _search_amazon_creators_api,
    title_matches,
)

OUTPUT = ROOT / "reports" / "affiliate-repair" / "phase-1-creators-api-results.json"

TARGETS = [
    {
        "post_id": "6523526296835249385",
        "post_title": "Plant Cages Review",
        "original_asin": "B0GW4YB5Q1",
        "identity_hint": "raised bed plant cover",
        "replacement_search": "raised bed mesh plant cover pop up frame 45 x 22 x 16 inches",
        "must_match": "raised-bed mesh cover for a garden bed; compare footprint and height",
    },
    {
        "post_id": "6410013470489610152",
        "post_title": "Soldering Iron Review",
        "original_asin": "B087767KNW",
        "identity_hint": "soldering iron",
        "replacement_search": "60W 110V adjustable temperature soldering iron kit interchangeable tips",
        "must_match": "corded soldering iron kit; 110V input compatibility is mandatory for this article",
    },
    {
        "post_id": "1031460333761474722",
        "post_title": "Slow Feeder Bowl Review",
        "original_asin": "B00L3O4JI6",
        "identity_hint": "outward hound fun feeder slo bowl",
        "replacement_search": "Outward Hound Fun Feeder medium 2 cup maze slow feeder dog bowl",
        "must_match": "single maze-style slow feeder bowl; confirm size and capacity, not an elevated two-bowl stand",
    },
    {
        "post_id": "5783439241591036712",
        "post_title": "Dr. Dennis Gross Advanced Retinol + Ferulic Serum Review",
        "original_asin": "B0H3XNGXQ4",
        "identity_hint": "dr dennis gross advanced retinol ferulic texture renewal serum",
        "replacement_search": "Dr Dennis Gross Advanced Retinol Ferulic Texture Renewal Serum 1 fl oz",
        "must_match": "leave-on retinol serum; a different formula or concentration must be labelled as a different product",
    },
]


def fetch_primary_images(asins: list[str]) -> dict[str, dict]:
    """Fetch Amazon-hosted primary image links; return only ephemeral image URLs.

    The resulting report is uploaded as a one-day artifact. Do not commit these
    URLs to Git or store them in a permanent Blogger post without a refresh
    process; Amazon permits storing an image link for up to 24 hours only.
    """
    unique = list(dict.fromkeys(
        str(value or "").strip().upper()
        for value in asins or []
        if str(value or "").strip()
    ))
    if not unique:
        return {}

    token = _creators_access_token()
    partner_tag, marketplace = _creators_partner_settings()
    images: dict[str, dict] = {}

    for offset in range(0, len(unique), 10):
        batch = unique[offset:offset + 10]
        payload = {
            "itemIds": batch,
            "itemIdType": "ASIN",
            "partnerTag": partner_tag,
            "marketplace": marketplace,
            "condition": "New",
            "resources": ["images.primary.large", "itemInfo.title"],
        }
        req = urlrequest.Request(
            CREATORS_GET_ITEMS_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-marketplace": marketplace,
                "User-Agent": "HonestTroveProductResolver/5.0",
            },
            method="POST",
        )
        data = _creators_catalog_json(req, "Creators API GetItems Images")
        container = data.get("itemResults")
        if not isinstance(container, dict):
            container = data.get("itemsResult")
        if not isinstance(container, dict):
            continue

        for item in container.get("items") or []:
            if not isinstance(item, dict):
                continue
            asin = str(item.get("asin") or "").strip().upper()
            primary = ((item.get("images") or {}).get("primary") or {}).get("large") or {}
            image_url = str(primary.get("url") or "").strip()
            if not asin or asin not in batch or not image_url.startswith("https://"):
                continue
            images[asin] = {
                "url": image_url,
                "width": int(primary.get("width") or 0),
                "height": int(primary.get("height") or 0),
                "fetched_at": int(datetime.now(timezone.utc).timestamp()),
                "source": "Amazon Creators API images.primary.large",
                "max_link_age_hours": 24,
            }
    return images


def safe_item(item: dict | None, identity_hint: str, image: dict | None = None) -> dict | None:
    if not isinstance(item, dict):
        return None
    title = str(item.get("title") or "").strip()
    row = {
        "asin": str(item.get("asin") or "").strip().upper(),
        "title": title,
        "availability_type": str(item.get("availability_type") or "UNKNOWN").upper(),
        "stock_source": str(item.get("stock_source") or "creators_api"),
        "stock_checked_at": int(item.get("stock_checked_at") or 0),
        "identity_token_match": bool(title and title_matches(identity_hint, title)),
        "product_url": str(item.get("url") or ""),
    }
    if image:
        row["amazon_image"] = image
    return row


def main() -> int:
    missing = [
        name for name in ("AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET")
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        raise SystemExit("ERROR: missing required GitHub Actions secret(s): " + ", ".join(missing))

    asins = [item["original_asin"] for item in TARGETS]
    print("Checking exact existing ASINs with Amazon Creators API GetItems.")
    print("No Blogger changes, affiliate-link changes or image changes will be made.")

    try:
        checked = _creators_get_items_by_asin(asins)
    except ProductResolutionError as exc:
        raise SystemExit(f"CREATORS API GETITEMS FAILED: {str(exc)[:700]}") from exc

    results = []
    for target in TARGETS:
        original = safe_item(checked.get(target["original_asin"]), target["identity_hint"])
        if not original:
            original = {
                "asin": target["original_asin"],
                "title": "",
                "availability_type": "UNKNOWN",
                "stock_source": "creators_api",
                "stock_checked_at": 0,
                "identity_token_match": False,
                "product_url": "",
            }

        row = {
            "post_id": target["post_id"],
            "post_title": target["post_title"],
            "original": original,
            "replacement_search_query": None,
            "replacement_candidates": [],
            "replacement_status": "NOT_NEEDED",
            "required_comparison": target["must_match"],
            "human_review_required": True,
            "automatic_replacement_allowed": False,
        }

        # Search only when the original ASIN is not explicitly in stock or
        # its returned product title does not match the expected identity.
        original_usable = (
            original["availability_type"] in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
            and original["identity_token_match"]
        )
        if not original_usable:
            row["replacement_search_query"] = target["replacement_search"]
            try:
                candidates = _search_amazon_creators_api(target["replacement_search"])
                seen = {target["original_asin"]}
                for candidate in candidates:
                    normalized = safe_item(candidate, target["identity_hint"])
                    if not normalized or not normalized["asin"] or normalized["asin"] in seen:
                        continue
                    seen.add(normalized["asin"])
                    # SearchItems is already filtered to explicit new-condition
                    # in-stock products. Similarity remains a human decision.
                    row["replacement_candidates"].append(normalized)
                row["replacement_status"] = (
                    "CANDIDATES_FOUND_REQUIRES_HUMAN_MATCH_REVIEW"
                    if row["replacement_candidates"] else "NO_IN_STOCK_CANDIDATES_RETURNED"
                )
            except ProductResolutionError as exc:
                row["replacement_status"] = "SEARCH_ERROR"
                row["replacement_error"] = str(exc)[:500]

        results.append(row)
        print(
            f'{target["post_title"]}: original={original["availability_type"]}; '
            f'title_match={original["identity_token_match"]}; '
            f'alternatives={len(row["replacement_candidates"])}; '
            f'replacement_status={row["replacement_status"]}'
        )

    # Only request images for exact-identity, explicitly in-stock originals or
    # exact-identity, in-stock replacement candidates. Never fetch images for
    # an unavailable or mismatched ASIN.
    image_asins = []
    for row in results:
        original = row["original"]
        if (
            original["availability_type"] in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
            and original["identity_token_match"]
        ):
            image_asins.append(original["asin"])
        for candidate in row["replacement_candidates"]:
            if (
                candidate["availability_type"] in {"IN_STOCK", "INSTOCK", "INSTOCKSCARCE"}
                and candidate["identity_token_match"]
            ):
                image_asins.append(candidate["asin"])

    try:
        image_map = fetch_primary_images(image_asins)
    except ProductResolutionError as exc:
        # Stock verification remains usable even when the optional image
        # resource is unavailable. The report explicitly records missing images.
        image_map = {}
        print("CREATORS_API_IMAGES_WARNING:", str(exc)[:500])

    for row in results:
        target = next(item for item in TARGETS if item["post_id"] == row["post_id"])
        original = row["original"]
        if original.get("asin") in image_map:
            original["amazon_image"] = image_map[original["asin"]]
        for candidate in row["replacement_candidates"]:
            if candidate.get("asin") in image_map:
                candidate["amazon_image"] = image_map[candidate["asin"]]

    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": "Amazon Creators API GetItems + SearchItems + Images",
        "image_link_policy": "Amazon image URLs are ephemeral Product Advertising Content links; maximum storage/use period is 24 hours. This report is retained as a GitHub Actions artifact for 1 day only.",
        "image_asins_requested": image_asins,
        "image_asins_returned": sorted(image_map),
        "scope": "read_only_phase1_four_articles",
        "blogger_posts_modified": 0,
        "affiliate_links_modified": 0,
        "images_modified": 0,
        "automatic_replacement_allowed": False,
        "results": results,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("CREATORS_API_PHASE1_AUDIT: COMPLETE")
    print("Report:", OUTPUT.relative_to(ROOT))
    print("Image links returned:", len(image_map), "of", len(image_asins), "(24-hour maximum)")
    print("No replacement was automatically approved or linked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
