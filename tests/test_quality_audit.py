#!/usr/bin/env python3
"""Offline tests for Honest Trove's fail-closed content and affiliate audit."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from quality_audit import audit_post  # noqa: E402


class TestQualityAudit(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.asin = "B012345678"
        self.product_url = f"https://www.amazon.com/dp/{self.asin}?tag=hotr0e-20"
        self.official_url = "https://levoit.com/products/core300-p-air-purifier"
        self.independent_url = "https://www.techgearlab.com/reviews/health-fitness/air-purifier/levoit-core-300-p"
        self.meta = {
            "slug": "quality-test",
            "layout_version": 4,
            "draft": False,
            "review_required": False,
            "product_links_verified": True,
            "items": [{
                "name": "LEVOIT Core 300-P",
                "verified_product_title": "LEVOIT Core 300-P Air Purifier",
                "asin": self.asin,
                "asin_verified": True,
                "availability_type": "IN_STOCK",
                "stock_source": "creators_api",
                "stock_checked_at": self.now - 300,
                "url": self.product_url,
            }],
            "research_sources": [
                {
                    "source_title": "LEVOIT Core 300-P specifications",
                    "source_domain": "levoit.com",
                    "source_url": self.official_url,
                    "source_type": "official-manufacturer",
                },
                {
                    "source_title": "Levoit Core 300-P Review",
                    "source_domain": "www.techgearlab.com",
                    "source_url": self.independent_url,
                    "source_type": "independent-reference",
                },
            ],
        }
        self.html = (
            '<section class="decision-summary"><p>Answer [1]</p></section>'
            '<figure class="hero hero-stockcake" data-image-rights="StockCake CC0" data-image-license="CC0-1.0">'
            '<img src="https://images.stockcake.com/public/test.jpg" alt="Illustrative image"/>'
            '<figcaption>Illustrative image; this is not a photograph of the reviewed product.</figcaption></figure>'
            '<table class="spec-table"><tbody><tr><th>CADR</th><td>143 CFM</td></tr></tbody></table>'
            '<section class="buyer-checklist"><ul><li>Measure the room</li><li>Check voltage</li><li>Confirm filter fit</li></ul></section>'
            '<p>Research statement [1] and independent check [2].</p>'
            '<section class="research-sources"><h2>Sources and Further Reading</h2><ol>'
            f'<li><a data-ht-source="1" href="{self.official_url}">Official</a></li>'
            f'<li><a data-ht-source="1" href="{self.independent_url}">Independent</a></li>'
            '</ol><p>This is a research-based guide, not a hands-on product test.</p></section>'
            + ("Useful buyer context " * 300)
            + '<a class="amazon-cta" data-owner="renderer" href="' + self.product_url + '">View on Amazon</a>'
            + '<a class="amazon-cta" data-owner="renderer" href="' + self.product_url + '">View on Amazon</a>'
        )

    def test_complete_evidence_led_post_passes(self):
        self.assertEqual(audit_post(self.meta, self.html, self.now), [])

    def test_missing_second_cta_fails(self):
        html = self.html.replace(
            '<a class="amazon-cta" data-owner="renderer" href="' + self.product_url + '">View on Amazon</a>',
            '',
            1,
        )
        flags = audit_post(self.meta, html, self.now)
        self.assertTrue(any("expected exactly two clickable CTA buttons" in flag for flag in flags))

    def test_stale_stock_and_non_direct_link_fail(self):
        meta = dict(self.meta)
        meta["items"] = [dict(self.meta["items"][0])]
        meta["items"][0]["stock_checked_at"] = self.now - 25 * 60 * 60
        meta["items"][0]["url"] = "https://www.amazon.com/s?k=air+purifier&tag=hotr0e-20"
        flags = audit_post(meta, self.html, self.now)
        self.assertTrue(any("exact direct tagged product page" in flag for flag in flags))
        self.assertTrue(any("older than 24 hours" in flag for flag in flags))


if __name__ == "__main__":
    unittest.main(verbosity=2)
