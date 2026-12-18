#!/usr/bin/env python3
"""Offline tests for the safe legacy queue rebuild helpers."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import rebuild_verified_queue as rebuild  # noqa: E402


class TestRebuildHelpers(unittest.TestCase):
    def test_existing_stockcake_hero_is_preserved_and_captioned(self):
        html = (
            '<figure class="hero hero-stockcake" '
            'data-image-rights="StockCake CC0" data-image-license="CC0-1.0">'
            '<img src="https://images.stockcake.com/public/example.jpg" alt="Generic room scene"/>'
            '</figure>'
        )
        hero = rebuild._extract_permitted_existing_hero(html, "sample-post")
        self.assertIn('data-image-rights="StockCake CC0"', hero)
        self.assertIn('https://images.stockcake.com/public/example.jpg', hero)
        self.assertIn(
            "Illustrative image; this is not a photograph of the reviewed product.",
            hero,
        )

    def test_existing_caption_is_not_duplicated(self):
        caption = "Illustrative image; this is not a photograph of the reviewed product."
        html = (
            '<figure data-image-rights="StockCake CC0" data-image-license="CC0-1.0">'
            '<img src="https://images.stockcake.com/public/example.jpg" alt="Illustration"/>'
            f"<figcaption>{caption}</figcaption></figure>"
        )
        hero = rebuild._extract_permitted_existing_hero(html, "sample-post")
        self.assertEqual(hero.count(caption), 1)

    def test_unlicensed_or_wrong_host_image_is_rejected(self):
        html = (
            '<figure data-image-rights="StockCake CC0" data-image-license="CC0-1.0">'
            '<img src="https://example.com/product-photo.jpg" alt="Product"/>'
            '</figure>'
        )
        with self.assertRaises(rebuild.AIError):
            rebuild._extract_permitted_existing_hero(html, "sample-post")

    def test_retry_metadata_rotates_to_another_article(self):
        meta = {"slug": "sample-post", "rebuild_attempts": 1}
        attempted = rebuild._record_rebuild_attempt(meta, "insufficient trusted sources")
        self.assertEqual(attempted["rebuild_attempts"], 2)
        self.assertGreaterEqual(attempted["rebuild_last_attempt_at"], int(time.time()) - 2)
        self.assertIn("insufficient trusted sources", attempted["rebuild_last_reason"])
        self.assertEqual(meta["rebuild_attempts"], 1)  # helper must not mutate the input dict


if __name__ == "__main__":
    unittest.main(verbosity=2)
