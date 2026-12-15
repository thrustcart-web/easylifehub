from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from amazon_product_content import normalize_amazon_item  # noqa: E402


def sample_item(image_url: str = "https://m.media-amazon.com/images/I/abc._SL500_.jpg") -> dict:
    return {
        "asin": "B0CDF3MQKG",
        "images": {
            "primary": {
                "large": {"url": image_url, "width": 500, "height": 500}
            }
        },
        "itemInfo": {
            "title": {"displayValue": "DERMAFLASH DERMAPORE Ultrasonic Pore Extractor"},
            "byLineInfo": {"brand": {"displayValue": "DERMAFLASH"}},
            "features": {
                "displayValues": [
                    "Ultrasonic technology",
                    "Two modes for skincare use",
                ]
            },
            "manufactureInfo": {"model": {"displayValue": "DERMAPORE+"}},
            "productInfo": {
                "color": {"displayValue": "Blush"},
                "size": {"displayValue": "Standard"},
                "unitCount": {"displayValue": 1},
                "itemDimensions": {
                    "height": {"displayValue": 2.0, "unit": "inches"},
                    "weight": {"displayValue": 0.5, "unit": "Pounds"},
                },
            },
        },
        # Offers are deliberately present in the fixture to prove they are ignored.
        "offersV2": {
            "listings": [{"price": {"money": {"amount": 999, "currency": "USD"}}}]
        },
    }


class AmazonProductContentTests(unittest.TestCase):
    def test_extracts_exact_asin_image_and_useful_facts(self):
        item = normalize_amazon_item(sample_item())
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item["asin"], "B0CDF3MQKG")
        self.assertEqual(item["brand"], "DERMAFLASH")
        self.assertEqual(item["model"], "DERMAPORE+")
        self.assertEqual(item["color"], "Blush")
        self.assertEqual(item["features"], [
            "Ultrasonic technology",
            "Two modes for skincare use",
        ])
        self.assertEqual(item["dimensions"], [
            {"label": "Height", "value": "2.0 inches"},
            {"label": "Weight", "value": "0.5 Pounds"},
        ])
        self.assertNotIn("price", item)
        self.assertNotIn("offersV2", item)
        self.assertNotIn("availability", item)
        self.assertNotIn("rating", item)
        self.assertNotIn("review_count", item)

    def test_rejects_non_amazon_image_hosts(self):
        self.assertIsNone(
            normalize_amazon_item(sample_item("https://example.com/product.jpg"))
        )

    def test_rejects_missing_primary_image_or_title(self):
        item = sample_item()
        item["images"]["primary"]["large"].pop("url")
        self.assertIsNone(normalize_amazon_item(item))

        item = sample_item()
        item["itemInfo"]["title"].pop("displayValue")
        self.assertIsNone(normalize_amazon_item(item))

    def test_rejects_invalid_asin(self):
        item = sample_item()
        item["asin"] = "NOT-AN-ASIN"
        self.assertIsNone(normalize_amazon_item(item))


if __name__ == "__main__":
    unittest.main()
