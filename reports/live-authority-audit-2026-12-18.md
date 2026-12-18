# Honest Trove — Live Article Authority Audit
**Date:** 2026-12-18  
**Export batch:** `ht-live-export-20261218-091019-6eb89133`  
**Scope:** 104 Blogger LIVE posts exported read-only into 21 JSON parts. This audit did not modify Blogger posts.

## Executive findings

| Check | Result |
|---|---:|
| LIVE posts in export | 104 |
| Posts with a direct Amazon.com `/dp/ASIN` link | 58 |
| Posts without a direct Amazon.com `/dp/ASIN` link | 46 |
| Posts with a pending/unavailable Amazon CTA block | 52 |
| Posts with no ASIN anywhere in their article HTML | 21 |
| Amazon search-result links found | 0 |
| Posts containing at least one external editorial/research link | 1 |
| Posts with a technical/specification table | 0 |
| Posts mentioning a research-method/evaluation approach | 1 |
| Posts with a buyer-checklist section | 4 |
| Posts with a StockCake-hosted image | 104 |
| Posts under 800 words | 77 |
| Approximate mean article length | 782 words |

The Amazon-link and pending-CTA counts overlap: some articles have one direct product link plus a separate pending CTA. A pending marker is not proof that the associated ASIN is in stock. No availability conclusion is made in this audit.

## Main editorial problems

1. **Purchase-path completeness:** 46 articles have no direct Amazon product-detail URL. Twenty-one of those have no ASIN in their HTML at all. The VEVOR shoe-dryer article contains a `link.amazon` host link but no extractable ten-character ASIN or direct `/dp/` product path; it needs exact destination resolution before being treated as compliant.
2. **Evidence and citations:** only one of 104 articles contains external editorial/research links. Manufacturer documentation and independent technical sources are generally absent from the body. The content needs product-specific sourcing before unsupported specifications or safety claims are retained. The only post with external reference links is the TV Input Lag article (RTINGS, Sony and LG support); the other 103 had no external editorial/research links.
3. **Images:** every exported article uses at least one StockCake-hosted image. These are generic/licensed illustrative assets, not proof that the pictured item is the reviewed product. Retain only when clearly labelled as illustrative; otherwise replace with a product-specific image that is permitted for the intended use.
4. **Missing comparison structure:** no exported article has a technical/specification table. Research-method language and buyer checklists are rare. Add useful tables only when the product has verified specifications; do not pad articles to hit a word target.
5. **Template-driven language:** several articles repeatedly tell readers to verify details that the article should establish from authoritative sources. Replace generic "check/verify" filler with sourced facts, clearly stated unknowns, and buyer-relevant consequences.
6. **No Amazon search links:** none were detected in the 104 exported LIVE articles. Preserve this safeguard during every repair.

## Articles with no ASIN in article HTML

These 21 posts need product identity and purchase-destination review before any CTA can be published:

| Blogger post ID | Article |
|---|---|
| 2984516703115195472 | VEVOR Shoe Dryer Guide: PSD-011AC Specs, 4-Tube Variants & Safe Use |
| 332691212175180151 | Dr. Dennis Gross DermInfusions Fill + Repair Serum (1 fl oz) Review |
| 1388927657276571879 | Spice Rack Review: What I Would Check Before Buying |
| 5735241110908403782 | TV Input Lag for Gaming: What It Is and How to Reduce Delay |
| 3018824932024834989 | Legal Pad for Bullet Journalers: Five Things Listings Skip |
| 5606265510622853360 | Video Doorbell Buying Guide: The Details Listings Leave Out |
| 2643222779843067022 | Stud Finder for DIY Beginners: Which Specs Actually Change Anything |
| 1684342633630838005 | Resistance Bands Explained: What You Are Really Paying For |
| 7524631152376872240 | Choosing Resistance Bands: Six Things That Actually Matter |
| 3511007817926309799 | Foldable Daypack for Wedding Trips: Five Things Listings Skip |
| 1625455471863300389 | Decorative Bowl for Dried Flowers: Five Things Listings Skip |
| 964651576644352429 | Raised Garden Bed Explained: What You Are Really Paying For |
| 6558071430249902780 | Is A Portable Monitor Worth It? A Buyer's Assessment |
| 5783613076998451175 | Plant Pots Review: What I Would Check Before Buying |
| 810637715535150925 | Choosing Ninja Creami NC301: Six Things That Actually Matter |
| 968716519763565758 | Mortar and Pestle for Spice Grinding: An Honest Buying Guide |
| 3538788443843955165 | Choosing A Mattress Protector for Back Sleepers: Trade-Offs Included |
| 7315515447724458112 | Litter Scoop: Judging Sifting Ease Against Real Use |
| 7378862549176108476 | LEVOIT Core 300-P Air Purifier: Room Fit, Filtration, and Filter Care |
| 4353871614604682975 | Choosing A Foldable Daypack: Six Things That Actually Matter |
| 7567519321853660840 | Before You Buy Anker 737 Power Bank 24K: The Honest Version |

## Previously supplied manual ASINs to reconcile

The following known user-supplied product identifiers are absent from the relevant exported article HTML and must be reconciled with the exact product variant and current Amazon availability before reinsertion:

- Video doorbell / Ring: `B0GT5WZ7HN`
- Ninja Creami NC301: `B08QXB9BH5`
- Foldable daypacks: `B0GKMLNP3L`, `B0GKLHR7XR`
- Resistance bands and comparison: `B07V7B2VJB`, `B07DWSPQQY`

Do not insert these identifiers solely because they were previously supplied. Confirm that each ASIN still resolves to the precise product/variant described and passes a fresh availability check.

## Known high-priority content defects to resolve

- **Plant Cages** — post ID `6523526296835249385`: unsupported installation, material, cleaning and durability claims; generic gardening image; pending CTA.
- **Soldering Iron** — post ID `6410013470489610152`: unsupported T-shirt/fabric-use positioning and safety claims; pending CTA.
- **Slow Feeder Bowl** — post ID `1031460333761474722`: product identity/format mismatch against the identified Outward Hound Fun Feeder Slo Bowl, Drop, 8.8-inch, 2-cup product; pending CTA.
- **Dr. Dennis Gross Advanced Retinol + Ferulic** — post ID `5783439241591036712`: product specifications and safety details require primary-source verification; CTA pending.

## Rebuild rules

- Preserve every existing Blogger post ID and canonical URL unless a separate Search Console/redirect decision is documented.
- Never invent ASINs, stock state, specifications, test results, expert quotes, or hands-on experience.
- Amazon purchase links must lead to the exact product-detail page with tag `hotr0e-20`; never use Amazon search-result URLs.
- Keep a CTA non-clickable when product identity or current availability is unknown.
- Use manufacturer documentation for model-specific facts and independent technical/government sources where relevant.
- Label generated or generic imagery as illustrative; never present it as a photograph of the actual product.
- Preserve disclosures, existing post backup hashes and a per-post before/after audit trail.
- Make Blogger changes only after the full rewrite for that post passes link, source, identity, image and URL checks.

## Safety state at export

- `AUTOMATION_ENABLED=false`
- `CONTENT_WRITES_PAUSED=true`
- Managed content triggers remaining: none
- Blogger posts modified by the pause/export run: 0
