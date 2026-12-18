#!/usr/bin/env python3
"""Offline regression tests for grouped Honest Trove category navigation."""
from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import categories  # noqa: E402


class TestGroupedCategories(unittest.TestCase):
    def test_every_niche_is_in_exactly_one_public_navigation_group(self):
        seen = []
        for group in categories.NICHE_GROUPS:
            seen.extend(group["niches"])
        self.assertEqual(set(seen), set(categories.NICHES))
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(len(categories.NICHE_GROUPS), 8)

    def test_hub_renders_grouped_sections_and_preserves_label_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            csv_path = root / "keywords.csv"
            state_path = root / "state.json"
            with csv_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=["keyword", "niche"])
                writer.writeheader()
                for niche in categories.NICHES:
                    writer.writerow({"keyword": "sample topic", "niche": niche})
            state_path.write_text(json.dumps({
                "published": [{"niche": "kitchen"}, {"niche": "pets"}]
            }), encoding="utf-8")

            old_csv, old_state = categories.KEYWORDS_CSV, categories.STATE_PATH
            categories.KEYWORDS_CSV, categories.STATE_PATH = csv_path, state_path
            try:
                output = categories.build_hub({
                    "categories": {"enabled": True, "page_title": "Categories"}
                })
                self.assertIsNotNone(output)
                html = output.read_text(encoding="utf-8")
                self.assertIn("Explore Honest Trove", html)
                self.assertIn("Home &amp; Living", html)
                self.assertIn("Technology &amp; Entertainment", html)
                self.assertIn("/search/label/Kitchen", html)
                self.assertIn("/search/label/Pets", html)
                self.assertIn("not a hands-on product test", html)
                self.assertNotIn("Jump straight to a category", html)
                manifest = json.loads((output.parent / "index.json").read_text(encoding="utf-8"))
                self.assertEqual(len(manifest["groups"]), 8)
                self.assertEqual(len(manifest["categories"]), len(categories.NICHES))
            finally:
                categories.KEYWORDS_CSV, categories.STATE_PATH = old_csv, old_state


if __name__ == "__main__":
    unittest.main(verbosity=2)
