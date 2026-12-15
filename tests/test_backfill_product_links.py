from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import backfill_product_links as backfill  # noqa: E402


class PublishedBloggerASINExportTests(unittest.TestCase):
    def test_live_asins_and_exact_product_names_are_passed_to_daily_audit(self):
        posts = [{
            "title": "Example Device Review",
            "url": "https://www.honesttrove.com/2026/12/example-device-review.html",
            "content": (
                '<p>Review text.</p>'
                '<a href="https://www.amazon.com/dp/B012345678?tag=hotr0e-20">Check on Amazon</a>'
            ),
        }]
        inventory = [{
            "asin": "B012345678",
            "product_name": "Example Device Model",
            "verified_product_title": "Example Device Model with Exact Product Name",
        }]
        with patch.object(backfill, "load_published_feed", return_value=posts), patch.object(
            backfill, "build_product_inventory", return_value=inventory
        ), patch.dict(os.environ, {}, clear=True):
            backfill.load_blogger_reservations()
            self.assertEqual(json.loads(os.environ["BLOGGER_ASINS_JSON"]), ["B012345678"])
            self.assertEqual(
                json.loads(os.environ["BLOGGER_PRODUCT_NAMES_JSON"]),
                {"B012345678": "Example Device Model with Exact Product Name"},
            )
            self.assertEqual(
                json.loads(os.environ["EXTERNAL_ASINS_JSON"]),
                ["B012345678"],
            )
            self.assertEqual(
                json.loads(os.environ["PUBLISHED_SLUGS_JSON"]),
                ["2026/12/example-device-review"],
            )


if __name__ == "__main__":
    unittest.main()
