# Honest Trove Authority Rebuild — 18 December 2026

## Purpose

This document turns the December 18 site review into an evidence-led remediation standard. The objective is not to make pages longer or to hide the use of AI. It is to make every page materially more useful, accurate, transparent, and commercially functional.

**Status:** repository and queue audit completed; live Blogger inventory and article changes are not yet executed. The 98 records below are the current `content/queue/index.json` inventory, not a verified count of all LIVE Blogger posts.

## 1. Findings verified in the repository

The latest committed `reports/content-quality-audit.json` was generated at `2026-12-18T08:33:44Z` and checked 98 queue-index records:

- 98/98 were marked `REVIEW_REQUIRED`; 0 were marked ready.
- 98/98 lacked a decision summary, buyer checklist, visible specification table, research transparency statement, illustrative-image label, two inline citations, a visible source list, and an independent technical/government reference.
- 97/98 had fewer than two distinct trusted research domains; 95/98 lacked a matching manufacturer/government source.
- 63/98 were below the current 800-word gate.
- 20/98 had `product_links_verified` unset or false; 17/98 contained a pending/non-clickable Amazon purchase placeholder; 3/98 contained prohibited Amazon search-result links; 3/98 had no exact product ASIN.
- All 98 records retained an editorial-review hold.

The 98 queue records span 27 niche labels. The largest groups are Beauty & Skincare (26), Hair Styling (11), Coffee & Espresso (9), and Beauty Devices (6). That is 43/98 records in closely related beauty/personal-care areas, while most other labels have between one and four records. The queue currently contains 92 single-product reviews, 3 editorial guides, 2 comparisons, and 1 roundup.

These are queue/report figures only. The public LIVE Blogger inventory still needs to be exported through the account-authorized Apps Script path before anyone can say how many published pages need repair.

## 2. Specific defects confirmed in sample queue content

These examples show why simply appending generic paragraphs is not an acceptable repair:

### Plant Cages — `review-plant-cages-1d5ea3b57ef8`

The verified listing title in queue metadata includes `45\"x22\"x16`; the article nevertheless says the exact dimensions are not listed. The article also makes claims about fast setup, lightweight construction, cleaning, and durability without citing product-specific evidence. Its hero is a generic urban-garden photograph rather than the exact product.

**Required repair:** reconcile all measurements against the exact product listing and manufacturer evidence; replace unsupported setup/material/durability claims with explicit unknowns or buyer checks; use an exact product visual only when permitted, otherwise a clearly labelled non-product illustration.

### Soldering Iron — `review-soldering-iron-49b3ed38b38f`

Metadata identifies a 60 W, 110 V soldering-iron kit with five interchangeable tips and adjustable temperature. The article's keyword is “soldering iron for t shirt makers,” and the copy extrapolates fabric/seam use, claims suitability for craft tasks, and describes temperature control as preventing fabric damage. Those use cases and outcomes are not established by the supplied product evidence.

**Required repair:** remove the unsupported T-shirt/fabric use case. Explain electronics soldering only to the extent supported by reliable product/manufacturer material; state the 60 W, 110 V, and five-tip details as listing/manufacturer specifications only when matched to the exact model. Add an explicit regional-voltage and plug check without implying a converter makes an incompatible product safe.

### Slow Feeder Bowl — `review-slow-feeder-bowl-87dbdc1c3f34`

The verified ASIN/title identifies an Outward Hound Fun Feeder Slo Bowl, Drop, 8.8-inch, 2-cup product. The article instead describes an elevated 6.1-inch bowl-and-stand set and asserts noise reduction, fixed-frame stability, and anti-sliding performance. This is a product-identity mismatch, not a wording problem. A generic image of a couple and a dog does not establish the reviewed item.

**Required repair:** rebuild around the exact Outward Hound bowl, remove all stand/elevation/noise claims unless a matching source proves them, and source the dimensions/capacity/material/care details for the correct variant. Do not add unsupported behavioral or veterinary benefit claims.

### Dr. Dennis Gross Advanced Retinol + Ferulic — `review-dr-dennis-gross-advanced-retinol-ferulic-2aeabda56fbf`

The product metadata marks the availability state as `AVAILABLE_DATE`, not explicit `IN_STOCK`; the CTA is rendered as “Amazon availability check pending.” The copy is thin and generic, and the image depicts a laser procedure rather than the named serum.

**Required repair:** do not present a purchase CTA until the exact ASIN is explicitly confirmed as in stock by an approved, fresh source. Replace the unrelated image. Source the exact ingredient list, formulation, size, official use instructions, and relevant cautions from the manufacturer and appropriate authoritative references; do not make treatment/clinical claims that the sources do not support.

## 3. Editorial promise and scope

### Recommended public-facing promise

**Honest Trove helps readers make better everyday product decisions through careful product-identity checks, source-backed specifications, practical compatibility guidance, and clearly stated trade-offs.**

Use “research-based buying guide” or “product research” when no physical testing was performed. Do not call an article a hands-on review, lab test, or personal experience report unless the team actually performed and documented that work.

### Preliminary pillar structure

The exact primary niche must ultimately be selected using current Search Console queries/pages and current Associates ordered/shipped data. Based on the existing content footprint, a practical initial architecture is:

1. **Home & Household:** air quality, cleaning, storage, home maintenance, and everyday household equipment.
2. **Kitchen & Coffee:** appliances, cookware, grinders, coffee equipment, and food-preparation tools.
3. **Connected Home & Practical Technology:** smart-home equipment, monitors, power, and accessories where exact compatibility and technical specifications can be researched reliably.
4. **Pets & Garden:** supporting clusters only where there is enough specific, useful, well-sourced coverage.

Beauty/skincare, hair styling, fashion, travel, general gaming, and unrelated craft topics should not receive new routine content during the initial rebuild. Keep existing URLs live while performance, backlinks, and Search Console data are assessed. Do not mass-delete, noindex, redirect, or rename URLs just to make the category menu look smaller.

The public navigation can expose a small number of primary pillars; legacy Blogger labels can remain intact behind the scenes until the URL and ranking impact of any consolidation is understood.

## 4. Required article structure

Every commercial product page must use a page format appropriate to its actual purpose:

1. **Direct answer / decision summary:** identify the exact product and the kind of buyer decision the page helps with.
2. **Product identity:** exact brand, model, variant, size/capacity, included accessories, and ASIN identity where relevant.
3. **Verified specification table:** show only fields supported by the cited source. Use “Not stated in the source checked” or omit a field where evidence is absent; never fill cells by guessing.
4. **What the specifications mean:** explain practical consequences without turning a feature into an unproven performance result.
5. **Compatibility and setup:** fit, dimensions, voltage/plug, ports, operating system, consumables, filters, mounting interface, or other checks relevant to that exact category.
6. **Strengths and limitations:** evidence-backed, scenario-specific, and explicit about what has not been independently tested.
7. **Alternatives/comparison:** include only genuinely comparable products and use the same criteria for each.
8. **Before-you-buy checklist:** actionable verification steps, not generic filler.
9. **Useful FAQs:** answer distinct unresolved questions.
10. **Sources and methodology:** visible, relevant citations plus a plain explanation of whether the page is a research-based guide or a documented hands-on test.
11. **Affiliate disclosure and working product CTA:** clearly separated from editorial conclusions.

Length is not a quality target by itself. Do not pad articles to reach 800, 1,000, or any other word count when the decision can be answered accurately in fewer words.

## 5. Evidence and specification policy

For every product-specific statement:

- Match the exact product title, model, size, generation, and variant to the ASIN used in the CTA.
- Prefer the manufacturer's product page, manual, support document, or technical sheet for specifications and official instructions.
- Add at least one relevant independent technical/consumer source when the article makes comparative or performance claims. A source is not “independent” merely because it is a different URL on the same seller site.
- Record source title, publisher/domain, URL, access date, and the facts actually supported.
- Cite a claim near the paragraph or table cell it supports.
- Do not infer a product feature from a search keyword, an audience phrase, a category, or an unrelated variant.
- Distinguish manufacturer-stated specifications from independent measurements. Never present manufacturer marketing language as an independently verified test result.
- If no credible source establishes a number, material, warranty, compatibility, certification, performance result, or included accessory, do not state it as fact.
- Never invent hands-on testing, reviewer credentials, customer sentiment, test measurements, or a named author profile.

A source list alone is not enough: the cited source must support the exact sentence or specification it is attached to.

## 6. Images and visual proof

- Never use a generic stock photo as though it depicts the exact reviewed product.
- Exact product imagery may be used only through an authorized, policy-compliant source and in accordance with its current license/usage conditions.
- If exact product imagery is unavailable, use an original or AI-generated category illustration that is clearly captioned as illustrative and not a product photograph. Do not add fake brand marks or a fabricated product design.
- Do not use an illustration as evidence that a device was tested.
- Write alt text that describes the actual visible image, not an imagined product or a copied marketing paragraph.
- Keep image source/licence data in the content manifest, even where no visible attribution is required.

## 7. Amazon monetization rules

- Only direct, exact product-detail URLs for a known ASIN are permitted. Never use `amazon.com/s?k=` or another search-result destination as a purchase link.
- The destination ASIN must match the exact product discussed and any stated variant. Do not recycle a link or pick an unrelated product just to satisfy a minimum-link count.
- A purchase CTA is allowed only after explicit, recent availability evidence from an approved source; use the existing freshness rule (24 hours) as the maximum age unless Amazon's current program requirements demand a shorter window.
- Unknown, unavailable, mismatched, or stale products must not show a clickable purchase button. Do not replace the button with a misleading “availability pending” purchase-looking control.
- Preserve the current Associates tracking tag `hotr0e-20` and the required `rel=\"nofollow sponsored noopener\"` behavior.
- Keep the affiliate disclosure clear and conspicuous near the recommendation/CTA and retain the site-wide disclosure page.
- Do not publish prices, stock text, star ratings, or review counts unless they are supplied and used in compliance with the current Amazon Associates/Creators API license terms.

## 8. Existing technical workflow: what it does and does not do

The repository contains:

- `scripts/quality_audit.py`: a fail-closed audit of queue metadata and queue HTML. It does not update live Blogger pages.
- `scripts/enhance_published_articles.py` and `startPublishedArticleEnhancement()` / `applyPublishedArticleEnhancement()`: an additive workflow that appends AI-written copy to LIVE posts, while preserving existing Amazon links. It does **not** retrieve fresh product evidence, correct mismatched product identity, rebuild inaccurate specifications, or replace unrelated imagery. It must not be treated as the authority-rebuild workflow.
- `appsscript/Code.gs`: the Blogger-authorized execution layer. It can enumerate LIVE Blogger posts and apply changes with the user's Google authorization.

The next implementation step is a separate **evidence-first full rebuild workflow**. It must export each LIVE post with its Blogger post ID, canonical URL, title, labels, original HTML hash, extracted ASINs, and matched product metadata. It must create an immutable backup before any write. It must generate a replacement proposal only after the ASIN/product identity and source evidence are matched. It must preserve the existing URL, title unless an explicit Search Console decision approves a change, publication status, disclosure, and all valid existing affiliate destinations. The apply step must refuse any post whose source hash changed since export.

No bulk update should be applied merely because an AI provider returned JSON. A page should remain held when source evidence is insufficient or product identity is ambiguous.

## 9. SEO, categories, and trust

- Build a hub-and-spoke structure around the selected pillars: one genuinely useful hub/guide and supporting pages that answer distinct intents.
- Add internal links only where the relationship is meaningful; use descriptive anchors and avoid reciprocal link blocks that exist only to create a graph.
- Merge overlapping pages only after evaluating clicks, impressions, links, and query intent. Preserve the strongest existing URL and add a relevant redirect only when the replacement is genuinely equivalent.
- Refresh titles and meta descriptions from observed query intent, not formulaic keyword variants.
- Inspect canonical tags, indexability, sitemap, mobile layout, structured data validity, page speed, and Blogger theme navigation.
- Show real authorship and editorial responsibility. Do not invent staff names, qualifications, expert reviewers, lab facilities, or author photos.
- Publish a transparent “How we research” page that distinguishes listing research, manufacturer documentation, independent source review, and actual hands-on testing.
- Keep sensitive/health-adjacent product pages especially conservative: no unsupported diagnostic, treatment, safety, or efficacy claims.

## 10. Execution sequence

### Phase A — inventory before edits
1. Export every LIVE Blogger post through the account-authorized Apps Script path.
2. Match each live post to its queue metadata by stable post ID/slug/ASIN; do not rely on title similarity alone.
3. Produce a per-URL report covering product identity, ASIN, CTA state, image relevance/licence, unsupported specs, source coverage, duplicate passages, labels, and indexing/performance data where available.
4. Back up the complete original Blogger post HTML and metadata.

### Phase B — stop the known failure modes
1. Block new content that does not pass product-identity, research, specification, image-rights, and affiliate checks.
2. Hold articles with a mismatch, no credible product identity, or unverified product availability.
3. Turn off new routine coverage of unrelated niches during the authority rebuild.
4. Do not use additive AI enhancement as a substitute for correction.

### Phase C — rebuild content
1. Re-research the exact product and variant.
2. Rewrite the page from a clean evidence brief, not from the old prose.
3. Add an evidence-backed spec table and buyer checks.
4. Replace irrelevant images.
5. Restore valid Amazon buttons only after product and availability validation.
6. Add distinct comparisons and internal links only where justified.

### Phase D — staged publishing and measurement
1. Apply to a small pilot batch first.
2. Re-fetch each updated Blogger post and verify content, URL, labels, disclosure, CTA destinations, and backup hash.
3. Run the queue/live audits again; no article is “fixed” merely because an update returned HTTP success.
4. Monitor Search Console coverage and query/page changes, plus Amazon ordered/shipped items rather than clicks alone.
5. Expand only after the pilot passes the same audit.

## 11. Access and deployment boundary

The GitHub repository is accessible for code review and proposed commits. Blogger write access is held by the Google Apps Script project and its Script Properties; no Blogger/Apps Script connector is available in this session, and the public domain/feed could not be read through the current browsing connection.

Consequently, this repository review did not change any LIVE Blogger post or public site page. The live export/apply step must run inside the user's authorized Apps Script environment. The existing enhancement functions should not be run as the final repair because they are additive rather than evidence-first rewrites.

## 12. Acceptance criteria

A repaired page is considered complete only when all applicable checks pass:

- Correct product/variant and ASIN identity.
- Every numeric/product specification has traceable evidence.
- No unsupported performance, safety, medical, compatibility, or experience claim.
- Relevant image with known rights and honest caption/alt text.
- Useful decision summary, table/checks where appropriate, trade-offs, and distinct FAQs.
- Visible citations to real sources that support the specific claims.
- Valid direct Amazon product destination with the correct tag and fresh availability evidence, or no clickable purchase CTA.
- Correct affiliate disclosure.
- No broken internal links, duplicate competing pages, or unintended URL/title/status changes.
- Original Blogger HTML backup and a post-update verification record.

Passing a word-count check, adding an FAQ, or adding schema markup alone does not make a page authoritative.


## 13. Search Console data-access check

The connected Windsor.ai Search Console account currently exposes the property `sc-domain:easylifehub.top`, which is the former domain. A 90-day page/query performance pull could not be completed because the Windsor.ai Free plan is configured for one connected account while both Google Analytics 4 and Search Console accounts are connected.

Before making final category, URL, or article-priority decisions:
1. Make the current `honesttrove.com` Search Console property available (domain property or the exact verified URL-prefix property used by the site).
2. Resolve the Windsor.ai account quota by disconnecting one unneeded source account or using a plan that supports both.
3. Re-run Search Console page/query exports for the last 90 days, using the newest complete date available, and join those URLs to the LIVE Blogger inventory.

Do not use old-domain Search Console metrics as if they were confirmed current-domain performance.


## 14. Immediate publishing pause and LIVE export

A hard-pause implementation has been added to the proposed Apps Script source:

- `pauseAllContentAutomation()` sets `AUTOMATION_ENABLED=false` and `CONTENT_WRITES_PAUSED=true`.
- It removes the timed triggers for `publishScheduled`, `refillQueueIfLow`, `auditAmazonProducts`, `syncPublishedProductLinks`, `applyPublishedArticleEnhancement`, and `applyPublishedArticleImageUpdate`.
- `publishNext_()` checks the automation flag, so the manual `publishNow()` path is blocked as well.
- The automated edits to existing posts also check `CONTENT_WRITES_PAUSED`.
- The editorial-drafts workflow no longer starts on a daily schedule or on content-file pushes; manual dispatch is retained for a future approved run.

The export-only function `exportLivePostsForAuthorityRebuild()` first applies the hard pause, then reads every Blogger LIVE post and backs up its ID, title, canonical URL, dates, labels, complete HTML, original SHA-256, and detected Amazon product links into small JSON backup parts on GitHub. It does not edit Blogger. The export manifest lists every part and post hash.

**Activation boundary:** the GitHub change does not automatically update or execute the user's Apps Script project. The updated `appsscript/Code.gs` must be copied/synced into the authorized Apps Script project, then run `pauseAllContentAutomation()` once. After the pause is confirmed, run `exportLivePostsForAuthorityRebuild()` once. The two execution logs and returned export batch ID are the only user-supplied outputs needed to start the live-page repair.

Do not run `startPublishedArticleEnhancement()`; it is not the new export workflow and dispatches the additive enhancer.
