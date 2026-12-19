# Honest Trove — Editorial Repair & Topic Cluster Plan
**Prepared:** 2026-12-19  
**Evidence base:** LIVE Blogger export `ht-live-export-20261218-091019-6eb89133` (104 posts, exported 2026-12-18).  
**Scope:** Planning artifact only. It does not change published Blogger posts.

## 1. What the baseline says

| Signal | Finding | Action |
|---|---:|---|
| Live posts | 104 | Review existing inventory before new publishing |
| Posts with a recognized direct Amazon ASIN link | 58 | Check identity and availability before retaining or restoring links |
| Posts without a recognized direct ASIN link in the export | 46 | Audit; do not assume an eligible link exists |
| Posts without an external editorial source URL in HTML | 102 | Add primary-source references where factual claims need support |
| Posts below 650 extracted words | 28 | Review user value and intent; never expand to meet a word count |
| Sampled editorial hero images with obvious topic mismatch | Multiple confirmed examples | Replace with relevant contextual art or verified/licensed product imagery |

Counts are from a static export, not live stock validation, crawl/indexing checks, or Search Console performance. Word count is descriptive, not a target.

## 2. Priority workstreams

### P0 — Repair trust defects
1. Complete editorial image audit across all 104 posts. Record relevance, alt text, rights evidence, and whether the image could be mistaken for the actual product.
2. Audit affiliate links for exact Amazon product identity, direct product detail destination, current eligibility/availability and tag `hotr0e-20`. Do not create replacement ASINs.
3. Correct non-Amazon/non-standard purchase destinations. The VEVOR shoe-dryer article export contains a non-standard `link.amazon` destination and no recognized direct ASIN; hold that CTA until it is reconciled to a known product page.
4. Add primary sources for specifications, safety, compatibility and manufacturer claims. Keep author statements distinct from manufacturer claims and independent guidance.

### P1 — Consolidate topics without sacrificing useful URLs

These are candidate clusters for analysis, **not approved merges**. Preserve each existing URL until Search Console, backlinks, query intent and page content are compared.

| Candidate cluster | Existing pages / overlap | Decision rule |
|---|---|---|
| Home office ergonomics | Monitor riser; Monitor arm setup; Dual monitor arm; Home office gear; Home office essentials | Build a hub around workspace setup. Keep product-specific or task-specific pages distinct when their search intent differs. Merge only pages that answer substantially the same query. |
| Resistance training accessories | Resistance Bands Explained; Choosing Resistance Bands; Lifting Straps vs Weight Lifting Gloves; Home Fitness Gear; Jump Rope | The two resistance-band pages are the strongest overlap candidate. Compare query data first; retain the URL with stronger history and incorporate unique material from the other. |
| Foldable daypacks / travel | Foldable Daypack for Wedding Trips; Choosing a Foldable Daypack; Hydration Bladder; Money Belt | The two daypack pages are an overlap candidate. Wedding-trip modifier may or may not represent a genuinely different need; validate against queries. |
| ALASTIN HA IMMERSE | Two posts use the same product name and ASIN `B0G4Q5285V` | Strong duplicate/near-duplicate review candidate. Compare publication/update dates, content, URL signals and internal links before retaining one canonical page. |
| Electronics roundups | Everyday Electronics; 3 Everyday Electronics Options; 4 Everyday Electronics Picks; 6 Everyday Electronics for Home Offices; USB-C hub vs charger; Portable Monitor | Broad roundups may compete. Build around distinct buyer tasks, not one generic electronics category. The USB-C hub-vs-charger guide has a clearly distinct comparison intent. |
| Coffee and kitchen | Baratza Encore ESP; Moka Pot; Coffee Canister; Coffee Gear roundup; Air Fryer; Instant Pot; Stand Mixer; Blender vs Personal Blender | Treat as separate subclusters. Coffee grinder and brewing topics can share a coffee hub; kitchen appliances should have their own hub. |
| Garden | Drip Irrigation; Raised Garden Bed; Plant Cages; Seed Starting Tray; Plant Pots; Garden Tools | Create a garden-planning hub with distinct setup, protection, propagation and tool guides. |
| Beauty and skincare | Dr. Dennis Gross devices and skincare; ALASTIN; Murad; ELEMIS; Sunday Riley; DERMAFLASH; BaBylissPRO | Keep model/product-intent pages distinct where claims and use cases differ. Consolidate duplicate brand/product coverage only after query and content comparison. Health-related and cosmetic claims require stronger sourcing and safety review. |
| Crafts and hobbies | Crafts & Hobbies: 3 Candidates; Crafts & Hobbies for Electronics Hobbies; separate Soldering Iron and Paint Brush guides | The two broad multi-product pages may overlap, but the specific tool guides answer narrower intents. Clarify categories and avoid mixing unrelated products in one roundup. |
| Home / cleaning | Lint remover vs pet hair remover; Electrostatic duster comparison; Clothes brush vs clothes line; Paper shredder; Spice rack; Key holder | Separate by actual task and product category. Some current hero images are unrelated and should be replaced. |
| Pet care | Slow feeder bowl; Litter scoop | Retain as separate problems; link through a useful pet-feeding/cleanup hub only if enough useful material exists. |
| Automotive / safety | Car accessories for long drives; Dashboard cover; Car seat; Deadbolt lockout device; Burn gel | Split automotive from child safety and first aid. Review safety-sensitive wording and authoritative sources carefully. |

### P2 — Internal linking architecture

Use contextual links in the body, not sitewide keyword-heavy footers. Proposed hubs:
- Home & workspace: monitor ergonomics, office layout, air quality, storage and cleaning.
- Garden: watering, seed starting, raised beds, plant protection and tools.
- Coffee: grinders, brewing devices, storage and cleaning.
- Kitchen: air fryers, multicookers, stand mixers and blenders.
- Beauty devices and skincare: separate device guides from topical cosmetic product guides.
- Electronics: clear sub-hubs for TV gaming performance, USB-C connectivity, portable displays and home-office electronics.
- Fitness: resistance bands, lifting straps/gloves, jump ropes and home equipment.

Every internal link must be relevant to the paragraph and help the reader take a logical next step. Avoid repeated exact-match anchors.

## 3. First editorial repair queue

1. **LEVOIT Core 300-P air purifier** — strong Home-category commercial priority from historical Associates click data; current page has useful factual material but its hero is the Sistine Chapel, its source links are missing, and the export shows no recognized direct ASIN. A source-grounded draft is being prepared separately. Keep the affiliate CTA on hold until the exact Amazon ASIN/Special Link is verified.
2. **VEVOR shoe dryer** — substantial 2,530-word article with a car-blueprint hero and a non-standard purchase URL. Preserve its useful research, verify the exact PSD-011AC version/manual, correct the image and purchase destination.
3. **Home-office pages** — assess overlap between monitor riser/arm/dual-arm/setup/gear. Use search-query data to distinguish query intent before merging.
4. **Resistance-band pair** — compare the two pages and their query impressions before consolidation.
5. **ALASTIN duplicate pair** — same product/ASIN signal; compare page-level history before selecting the primary URL.
6. **Beauty-device hero corrections** — SpectraLite traffic-light/pixel art, DERMAPORE ear illustration, and other unrelated visuals. Add careful evidence and non-medical claims.

## 4. Redirect and merge rules

- Never delete or redirect a URL solely because it is short or shares a category.
- Select a survivor using Search Console clicks/impressions/queries, backlink references, internal links, age, and content completeness.
- Merge only when the intent substantially overlaps; migrate unique facts and sources, then implement one permanent redirect from the redundant URL.
- Update internal links and sitemap references after a merge.
- Check redirect target relevance and avoid chains or redirecting unrelated content to the homepage.
- Keep a pre-change HTML backup and record old/new URL mapping before making live changes.

Google treats redirects as a strong canonicalization signal and recommends clear URL mapping when consolidating pages. See:
- https://developers.google.com/search/docs/crawling-indexing/301-redirects
- https://developers.google.com/search/docs/crawling-indexing/consolidate-duplicate-urls

## 5. Measurement gate

Before making merge decisions, obtain current Search Console data for `sc-domain:honesttrove.com` (not the old `easylifehub.top` property). Collect at least 90 days of:
- page + query clicks, impressions, CTR and position;
- device type and country;
- links report / external linking pages where available;
- index coverage and canonical selection for candidate URLs.

Use actual query intent rather than title similarity alone. Revisit cluster choices once the correct property is reporting.

## 6. Publishing gate

Keep `AUTOMATION_ENABLED=false`, `CONTENT_WRITES_PAUSED=true` and publishing triggers paused during the repair phase. No new production schedule until:
- live URL inventory has a backup and review ledger;
- affiliate identity and availability checks pass;
- source and image rights are recorded;
- redirects are tested;
- quality review is complete;
- an explicit release decision is made.

---
**Important:** This is a prioritized repair plan, not a claim that the live site has been edited. Blogger live changes require execution in the connected Apps Script/Blogger environment and post-change verification.
