# Honest Trove — Complete Live Content Ledger Index
**Prepared:** 2026-12-19  
**Source snapshot:** Blogger LIVE export `ht-live-export-20261218-091019-6eb89133`, exported 2026-12-18.  
**Scope:** Static structured extraction; this is not a live stock check, copyright review, crawl/index audit, or Search Console report.

## Ledger files

| Part | Export parts | Articles |
|---|---|---:|
| 1 | 001–007 | 35 |
| 2 | 008–014 | 35 |
| 3 | 015–021 | 34 |
| **Total** | **001–021** | **104** |

- [Ledger part 1 — 35 articles](honest-trove-live-content-ledger-part-1-2026-12-19.json)
- [Ledger part 2 — 35 articles](honest-trove-live-content-ledger-part-2-2026-12-19.json)
- [Ledger part 3 — 34 articles](honest-trove-live-content-ledger-part-3-2026-12-19.json)

Each record contains Blogger post ID, status, title, URL, timestamps, labels, approximate extracted word count, image count and image source/alt/rights metadata, recognized Amazon ASINs, number of Amazon links, external editorial URLs and heading text. Image-rights metadata is read from the enclosing figure element (not the nested img tag).

## Recomputed inventory signals

| Check | Result |
|---|---:|
| Live posts in ledger | 104 |
| Posts with one or more recognized direct Amazon ASINs | 58 |
| Posts without a recognized direct Amazon ASIN in exported HTML | 46 |
| Posts with no external non-Amazon/Honest Trove editorial URL in HTML | 102 |
| Posts below 650 extracted words in this ledger's tokenizer | 24 |
| Posts with no extracted image element | 0 |
| Posts with at least one image missing alt text | 0 |
| Editorial images with recorded license metadata in ledger | 105 / 105 |

**Word-count note:** the original authority baseline reported 28 posts below 650 using its earlier extraction/counting method. This ledger applies a simpler plain-text tokenization after stripping HTML and reports 24. Word count is inherently extraction-method dependent and is not a quality target; the correct editorial action depends on usefulness and search intent, not a threshold.

**External-URL note:** URL extraction excludes Amazon and Honest Trove domains. A URL is not automatically a useful source simply because it is external. Each source needs quality/relevance review; redirects, affiliate redirect domains and unusual URLs must be identified separately.

## Duplicate product signal

Only one ASIN is shared by more than one article in the ledger's current recognized-link extraction:

- `B0G4Q5285V` appears in both ALASTIN HA IMMERSE pages:
  - https://www.honesttrove.com/2026/12/alastin-skincare-ha-immerse-hyaluronic_0867081910.html
  - https://www.honesttrove.com/2026/12/alastin-skincare-ha-immerse-hyaluronic.html

This is a strong manual comparison candidate, not an automatic instruction to merge. Check full content similarity, queries, backlinks, internal links, dates and product relevance before deciding which URL to retain.

## Known limits

- Recognized ASIN parsing uses the exported `amazon_links` array, not a live crawl of every page or redirect.
- The ledger does not validate current product inventory, offer availability, seller, tag correctness or whether a product page still resolves.
- The ledger does not classify image semantic relevance automatically beyond preserving source/alt text. Use the separate [hero-image defect register](../editorial-hero-image-defect-register-2026-12-19.md).
- Do not use this static export to justify deletion, redirect, merging or product-link substitution without performance and link-history evidence.


## Editorial image license metadata

The corrected extraction found 105 editorial images across 104 posts:
- 104 StockCake images have figure metadata marked `StockCake CC0` / `CC0-1.0`.
- One additional VEVOR shoe-dryer illustration uses a Pexels photo. Its image description explicitly says it is contextual footwear imagery, not a photograph of the VEVOR dryer. The specific photo page identifies it as free; Pexels' current license permits free commercial website/blog use without required attribution. Source record: https://www.pexels.com/photo/shoes-on-windowsill-17867600/ and https://www.pexels.com/license/.

This is a record of the license metadata and the platform's published license terms, not a blanket guarantee against third-party rights in every depicted object, brand or person. The 104 StockCake items have a rights marker recorded in the export, but should still retain the source IDs and a copy of the license terms in the asset register where possible.
