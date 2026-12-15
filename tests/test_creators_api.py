from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import product_resolver as resolver


class CreatorsApiOfflineTests(unittest.TestCase):
    def test_credential_version_endpoints(self):
        expected = {
            "3.1": "https://api.amazon.com/auth/o2/token",
            "3.2": "https://api.amazon.co.uk/auth/o2/token",
            "3.3": "https://api.amazon.co.jp/auth/o2/token",
        }
        for version, url in expected.items():
            self.assertEqual(resolver._creators_token_endpoint(version), url)
        with self.assertRaises(resolver.ProductResolutionError):
            resolver._creators_token_endpoint("9.9")

    def test_environment_version_and_provider_gate(self):
        with patch.dict(os.environ, {
            "AMAZON_CREATORS_CREDENTIAL_VERSION": "3.2",
            "PRODUCT_DISCOVERY_PROVIDER": "creators_api",
            "CREATORS_API_ENABLED": "true",
            "AMAZON_CREATORS_CLIENT_ID": "test-client",
            "AMAZON_CREATORS_CLIENT_SECRET": "test-secret",
        }, clear=False):
            self.assertEqual(resolver._creators_token_endpoint(), "https://api.amazon.co.uk/auth/o2/token")
            self.assertEqual(resolver._selected_provider(), "creators_api")
            self.assertTrue(resolver._provider_spending_enabled("creators_api"))
        with patch.dict(os.environ, {"CREATORS_API_ENABLED": "false"}, clear=False):
            self.assertFalse(resolver._provider_spending_enabled("creators_api"))

    def test_parse_usd_offer_and_reject_foreign_currency(self):
        usd = [{"condition": {"value": "New"}, "price": {"money": {"amount": 79.95, "currency": "USD"}}}]
        cad = [{"condition": {"value": "New"}, "price": {"money": {"amount": 79.95, "currency": "CAD"}}}]
        self.assertEqual(resolver._creators_usd_price_from_listings(usd), 79.95)
        self.assertIsNone(resolver._creators_usd_price_from_listings(cad))

    def test_normalize_creators_item_and_unknown_availability(self):
        item = {
            "asin": "B012345678",
            "parentASIN": "B012345678",
            "detailPageURL": "https://www.amazon.com/dp/B012345678",
            "itemInfo": {"title": {"displayValue": "Example Device Model"}},
            "offersV2": {"listings": [{
                "availability": {"type": "IN_STOCK"},
                "condition": {"value": "New"},
                "price": {"money": {"amount": 99.0, "currency": "USD"}},
            }]},
            "images": {"primary": {"large": {"url": "https://example.invalid/image.jpg"}}},
        }
        row = resolver._creators_rows_from_items([item])[0]
        self.assertEqual(row["stock_source"], "creators_api")
        self.assertEqual(row["availability_type"], "IN_STOCK")
        self.assertEqual(row["price_source"], "creators_api")
        self.assertEqual(row["price_usd"], 99.0)
        self.assertNotIn("images", row)

        item["offersV2"]["listings"][0]["availability"]["type"] = "UNKNOWN"
        self.assertEqual(resolver._creators_rows_from_items([item]), [])
        unknown = resolver._creators_rows_from_items([item], include_unavailable=True)[0]
        self.assertEqual(unknown["availability_type"], "UNKNOWN")

    def test_creators_offer_freshness_is_one_hour(self):
        now = 2_000_000_000
        with patch("product_resolver.time.time", return_value=now):
            self.assertTrue(resolver._stock_check_fresh({
                "stock_checked_at": now - 3599, "stock_source": "creators_api",
            }))
            self.assertFalse(resolver._stock_check_fresh({
                "stock_checked_at": now - 3601, "stock_source": "creators_api",
            }))
            self.assertTrue(resolver._stock_check_fresh({
                "stock_checked_at": now - 23 * 3600, "stock_source": "apify",
            }))

    def test_creators_cache_content_expires_after_24_hours(self):
        now = 2_000_000_000
        data = {
            "Old product": {
                "asin": "B012345678", "stock_source": "creators_api",
                "stock_checked_at": now - 25 * 3600,
            },
            "Fresh product": {
                "asin": "B012345679", "stock_source": "creators_api",
                "stock_checked_at": now - 23 * 3600,
            },
        }
        with tempfile.TemporaryDirectory() as folder:
            cache_path = Path(folder) / "cache.json"
            cache_path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(resolver, "CACHE_PATH", cache_path), patch(
                "product_resolver.time.time", return_value=now
            ):
                loaded = resolver._load_cache()
            self.assertNotIn("Old product", loaded)
            self.assertIn("Fresh product", loaded)


    def test_getitems_preserves_explicit_out_of_stock_and_item_not_found(self):
        def item(asin, availability):
            return {
                "asin": asin,
                "parentASIN": asin,
                "itemInfo": {"title": {"displayValue": "Example Device Model"}},
                "offersV2": {"listings": [{
                    "condition": {"value": "New"},
                    "availability": {"type": availability},
                }]},
            }

        response = {
            "itemsResult": {
                "items": [
                    item("B012345679", "IN_STOCK"),
                    item("B012345680", "OUTOFSTOCK"),
                ]
            },
            "errors": [{
                "code": "ItemNotFound",
                "message": "Item B012345678 was not found.",
            }],
        }
        with patch.object(resolver, "_creators_access_token", return_value="token"), patch.object(
            resolver, "_creators_partner_settings", return_value=("tag-20", "www.amazon.com")
        ), patch.object(resolver, "_creators_catalog_json", return_value=response):
            rows = resolver._creators_get_items_by_asin([
                "B012345678", "B012345679", "B012345680"
            ])

        self.assertEqual(rows["B012345678"]["availability_type"], "ITEM_NOT_FOUND")
        self.assertEqual(rows["B012345678"]["stock_error_code"], "ItemNotFound")
        self.assertEqual(rows["B012345679"]["availability_type"], "IN_STOCK")
        self.assertEqual(rows["B012345680"]["availability_type"], "OUTOFSTOCK")

    def test_getitems_all_invalid_404_marks_requested_asins_not_found(self):
        error = resolver.ProductResolutionError(
            'Creators API GetItems HTTP 404: '
            '{"__type":"com.amazon.creators#ResourceNotFoundException",'
            '"message":"No items found"}'
        )
        with patch.object(resolver, "_creators_access_token", return_value="token"), patch.object(
            resolver, "_creators_partner_settings", return_value=("tag-20", "www.amazon.com")
        ), patch.object(resolver, "_creators_catalog_json", side_effect=error):
            rows = resolver._creators_get_items_by_asin(["B012345678", "B012345679"])

        self.assertEqual(rows["B012345678"]["availability_type"], "ITEM_NOT_FOUND")
        self.assertEqual(rows["B012345679"]["availability_type"], "ITEM_NOT_FOUND")

    def test_getitems_transport_or_throttle_error_is_not_item_not_found(self):
        error = resolver.ProductResolutionError("Creators API GetItems HTTP 429: throttled")
        with patch.object(resolver, "_creators_access_token", return_value="token"), patch.object(
            resolver, "_creators_partner_settings", return_value=("tag-20", "www.amazon.com")
        ), patch.object(resolver, "_creators_catalog_json", side_effect=error):
            with self.assertRaises(resolver.ProductResolutionError):
                resolver._creators_get_items_by_asin(["B012345678"])


if __name__ == "__main__":
    unittest.main()
