#!/usr/bin/env python3
"""Manual, read-only smoke test for Amazon Creators API credentials and catalog access."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import product_resolver  # noqa: E402


def _safe_error(exc: Exception) -> str:
    message = str(exc)
    for name in ("AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET"):
        secret = os.environ.get(name, "")
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return message[:600]


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Amazon Creators API connection test")
    parser.add_argument("--asin", default="B0CDF3MQKG", help="Known Amazon.com ASIN to check")
    parser.add_argument(
        "--keywords",
        default="DERMAFLASH DERMAPORE device",
        help="SearchItems smoke-test keywords",
    )
    args = parser.parse_args()

    asin = str(args.asin or "").strip().upper()
    if not product_resolver.ASIN_RE.fullmatch(asin):
        print("ERROR: --asin must be exactly 10 letters/digits.")
        return 2

    missing = [
        name for name in ("AMAZON_CREATORS_CLIENT_ID", "AMAZON_CREATORS_CLIENT_SECRET")
        if not os.environ.get(name, "").strip()
    ]
    if missing:
        print("ERROR: Missing GitHub Actions secret(s): " + ", ".join(missing))
        return 2

    try:
        version = os.environ.get("AMAZON_CREATORS_CREDENTIAL_VERSION", "3.1")
        endpoint = product_resolver._creators_token_endpoint(version)
        print("Credential version:", version)
        print("OAuth regional endpoint:", endpoint)

        details = product_resolver._creators_get_items_by_asin([asin])
        item = details.get(asin)
        if not item:
            raise product_resolver.ProductResolutionError(
                "GetItems completed but did not return the requested ASIN. Check the ASIN, marketplace access, and item-level errors."
            )

        print("GetItems: OK")
        print("ASIN:", asin)
        print("Amazon title:", item.get("title") or "(not returned)")
        print("Availability:", item.get("availability_type") or "UNKNOWN")

        search_rows = product_resolver._search_amazon_creators_api(args.keywords)
        print("SearchItems: OK")
        print("Search keyword:", args.keywords)
        print("Available in-stock results returned:", len(search_rows))
        print("CREATORS_API_READ_ONLY_SMOKE_TEST: PASS")
        return 0
    except Exception as exc:
        print("CREATORS_API_READ_ONLY_SMOKE_TEST: FAIL")
        print(_safe_error(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
