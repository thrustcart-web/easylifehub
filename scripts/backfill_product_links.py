#!/usr/bin/env python3
"""Daily Amazon ASIN/availability audit for unpublished Honest Trove queue articles."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from daily_product_link_review import (  # noqa: E402
    _anchor_asins, build_product_inventory, load_published_feed,
)
from product_resolver import (  # noqa: E402
    _provider_api_key,
    _provider_spending_enabled,
    _serpapi_api_keys,
    backfill_queue,
)


def load_blogger_reservations() -> None:
    """Protect live Blogger titles, slugs and ASINs before queue products are audited."""
    posts = load_published_feed(os.environ.get("BLOG_URL", "https://www.honesttrove.com"))
    titles: set[str] = set()
    slugs: set[str] = set()
    asins: set[str] = set()
    for post in posts:
        title = str(post.get("title") or "").strip()
        if title:
            titles.add(title)
        path = urlsplit(str(post.get("url") or "")).path
        slug = path.rsplit("/", 1)[-1]
        if slug.endswith(".html"):
            slugs.add(slug[:-5])
        asins.update(_anchor_asins(str(post.get("content") or "")))

    # Build exact product-name evidence for live Blogger links so an unavailable
    # ASIN can only be replaced with a title-matching, currently available item.
    index_path = ROOT / "content" / "queue" / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        index = {"posts": []}
    inventory = build_product_inventory(posts, index)
    product_names = {
        str(row.get("asin") or "").upper(): str(
            row.get("verified_product_title") or row.get("product_name") or ""
        ).strip()
        for row in inventory
        if row.get("asin") and (row.get("verified_product_title") or row.get("product_name"))
    }

    # Apps Script and GitHub both reserve live products; the daily audit now
    # checks these ASINs as well as queue ASINs.
    os.environ["BLOGGER_TITLES_JSON"] = json.dumps(sorted(titles))
    os.environ["PUBLISHED_SLUGS_JSON"] = json.dumps(sorted(slugs))
    os.environ["EXTERNAL_ASINS_JSON"] = json.dumps(sorted(asins))
    os.environ["BLOGGER_ASINS_JSON"] = json.dumps(sorted(asins))
    os.environ["BLOGGER_PRODUCT_NAMES_JSON"] = json.dumps(product_names)
    print(
        "Blogger reservations loaded: "
        f"{len(titles)} titles, {len(slugs)} published slugs, {len(asins)} ASINs, "
        f"{len(product_names)} product names available for exact replacement matching."
    )


if __name__ == "__main__":
    creators_ready = bool(_provider_api_key("creators_api")) and _provider_spending_enabled("creators_api")
    apify_ready = bool(_provider_api_key("apify")) and _provider_spending_enabled("apify")
    serpapi_ready = bool(_serpapi_api_keys()) and _provider_spending_enabled("serpapi")
    if not creators_ready and not apify_ready and not serpapi_ready:
        print("SKIPPED: Creators API, Apify, and SerpApi are not enabled for today's stock audit.")
        print("The queue is unchanged. Article generation remains independent of these subscriptions.")
        raise SystemExit(0)

    load_blogger_reservations()
    summary = backfill_queue()
    print(json.dumps(summary, indent=2))
