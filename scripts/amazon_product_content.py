"""Fetch short-lived Amazon Creators API product content for Blogger display.

The output is intentionally transient: image URLs and Product Advertising Content
must be refreshed within Amazon's license time limits. Never add this file to a
long-lived article/cache backup; the refresh workflow replaces it every 12 hours.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib import request

import product_resolver as resolver


def _display(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    value = node.get("displayValue")
    if value is None:
        return ""
    return str(value).strip()


def _display_values(node: Any, limit: int = 5) -> list[str]:
    if not isinstance(node, dict):
        return []
    values = node.get("displayValues") or []
    if not isinstance(values, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value or "").strip()
        if text and text not in seen:
            result.append(text)
            seen.add(text)
        if len(result) >= limit:
            break
    return result


def _dimension_value(node: Any) -> str:
    if not isinstance(node, dict):
        return ""
    value = _display(node)
    unit = str(node.get("unit") or "").strip()
    if not value:
        return ""
    return (value + (" " + unit if unit else "")).strip()


def normalize_amazon_item(item: dict[str, Any]) -> dict[str, Any] | None:
    """Extract only the fields intended for the article's Amazon product box."""
    asin = str(item.get("asin") or "").strip().upper()
    if not resolver.ASIN_RE.fullmatch(asin):
        return None

    images = item.get("images") or {}
    primary = images.get("primary") or {}
    large = primary.get("large") or {}
    image_url = str(large.get("url") or "").strip()
    # Creators API image URLs must be used unchanged and only from Amazon's CDN.
    if not re.match(r"^https://", image_url, re.I):
        return None
    image_host = (image_url.split("/", 3)[2] if "://" in image_url else "").lower()
    if not (
        image_host == "m.media-amazon.com"
        or image_host.endswith(".media-amazon.com")
        or image_host in {"images-na.ssl-images-amazon.com", "images-eu.ssl-images-amazon.com"}
    ):
        return None

    info = item.get("itemInfo") or {}
    brand = _display((info.get("byLineInfo") or {}).get("brand"))
    model = _display((info.get("manufactureInfo") or {}).get("model"))
    product_info = info.get("productInfo") or {}
    color = _display(product_info.get("color"))
    size = _display(product_info.get("size"))
    unit_count = _display(product_info.get("unitCount"))
    dimensions = product_info.get("itemDimensions") or {}
    dimension_labels = (
        ("Height", "height"),
        ("Length", "length"),
        ("Width", "width"),
        ("Weight", "weight"),
    )
    dimension_values = []
    for label, key in dimension_labels:
        value = _dimension_value(dimensions.get(key))
        if value:
            dimension_values.append({"label": label, "value": value})

    features = _display_values(info.get("features"), limit=5)
    title = _display(info.get("title"))
    if not title:
        return None

    return {
        "asin": asin,
        "title": title,
        "image_url": image_url,
        "image_width": int(large.get("width") or 0) if str(large.get("width") or "").isdigit() else 0,
        "image_height": int(large.get("height") or 0) if str(large.get("height") or "").isdigit() else 0,
        "brand": brand,
        "model": model,
        "color": color,
        "size": size,
        "unit_count": unit_count,
        "dimensions": dimension_values,
        "features": features,
        "source": "Amazon Creators API",
    }


def fetch_product_content_by_asins(asins: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch fresh image and descriptive fields for up to 10 ASINs per request.

    No offers, prices, ratings, review counts, stock text, or customer data are
    requested or returned by this content-only operation.
    """
    unique: list[str] = []
    seen: set[str] = set()
    for value in asins or []:
        asin = str(value or "").strip().upper()
        if resolver.ASIN_RE.fullmatch(asin) and asin not in seen:
            unique.append(asin)
            seen.add(asin)
    if not unique:
        return {}

    token = resolver._creators_access_token()
    partner_tag, marketplace = resolver._creators_partner_settings()
    found: dict[str, dict[str, Any]] = {}

    for offset in range(0, len(unique), 10):
        batch = unique[offset:offset + 10]
        payload = {
            "itemIds": batch,
            "itemIdType": "ASIN",
            "partnerTag": partner_tag,
            "marketplace": marketplace,
            "condition": "New",
            "resources": [
                "images.primary.large",
                "itemInfo.title",
                "itemInfo.byLineInfo",
                "itemInfo.features",
                "itemInfo.manufactureInfo",
                "itemInfo.productInfo",
            ],
        }
        req = request.Request(
            resolver.CREATORS_GET_ITEMS_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "x-marketplace": marketplace,
                "User-Agent": "HonestTroveAmazonContent/1.0",
            },
            method="POST",
        )
        data = resolver._creators_catalog_json(req, "Creators API GetItems product content")
        result = data.get("itemResults")
        if not isinstance(result, dict):
            result = data.get("itemsResult")
        if not isinstance(result, dict):
            result = {}
        for item in result.get("items") or []:
            if not isinstance(item, dict):
                continue
            normalized = normalize_amazon_item(item)
            if normalized and normalized["asin"] in batch:
                found[normalized["asin"]] = normalized

        errors = data.get("errors") or []
        if errors:
            resolver.log.warning(
                "Creators API product-content partial response: returned=%d requested=%d errors=%s",
                len([asin for asin in batch if asin in found]),
                len(batch),
                str(errors)[:300],
            )
    return found
