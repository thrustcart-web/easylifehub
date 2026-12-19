# Honest Trove — Active Remediation Status
**Updated:** 2026-12-19  
**Repository:** `thrustcart-web/easylifehub`  
**Live site:** https://www.honesttrove.com  
**Mode:** Repair-first. Blogger publishing and bulk content writes remain paused.

## Executive status

The first autonomous remediation batch is prepared and committed to the repository. These are **repository artifacts and editorial drafts only**; the live Blogger posts have not yet been rewritten or republished. This distinction is intentional: the live export is a dated backup, and product identities, source claims, image permissions, current links and current organic performance must be checked before production edits.

The Amazon-marked image cleanup is confirmed complete by the Apps Script execution log supplied by the site owner: 58/58 posts processed; 78 marked Amazon images removed; Amazon image content paused; publishing disabled; content writes paused.

## Completed this batch

| Work item | Status | Artifact |
|---|---|---|
| Authority baseline and Amazon image cleanup record | Complete in repository | [Authority baseline](authority-baseline-2026-12-19.md) |
| Topic cluster, internal-link and editorial repair plan | Complete in repository | [Editorial repair and cluster plan](editorial-repair-and-topic-cluster-plan-2026-12-19.md) |
| Ethical backlink and linkable asset strategy | Complete in repository | [Backlink program](ethical-backlink-and-linkable-assets-plan-2026-12-19.md) |
| Confirmed mismatched editorial hero-image examples | Complete as a first defect register; full inventory still pending | [Hero image defect register](editorial-hero-image-defect-register-2026-12-19.md) |
| LEVOIT Core 300-P article refresh | Draft prepared; ASIN/affiliate CTA held pending verification | [LEVOIT refresh draft](../content/authority-rebuild/drafts/levoit-core-300p-room-fit-filter-care-2026-12-19.md) |
| Air-purifier room-size/CADR explainer and worksheet | Draft prepared; independent linkable asset | [Air-purifier worksheet](../content/authority-rebuild/drafts/air-purifier-room-size-cadr-ach-worksheet-2026-12-19.md) |
| VEVOR PSD-011AC exact-model article correction | Draft prepared; abnormal Amazon destination held pending exact ASIN verification | [VEVOR refresh draft](../content/authority-rebuild/drafts/vevor-psd-011ac-specs-voltage-safe-use-2026-12-19.md) |
| Monitor-arm compatibility/desk-fit worksheet | Draft prepared as a second independent linkable asset | [Monitor-arm worksheet](../content/authority-rebuild/drafts/monitor-arm-compatibility-vesa-desk-fit-worksheet-2026-12-19.md) |

## Evidence and confirmed issues

1. The 2026-12-18 Blogger LIVE export contains 104 posts.
2. Static extraction found 58 posts with a recognized direct Amazon ASIN URL and 46 without one. The latter is an audit queue, not proof that no valid destination exists.
3. The HTML export contains no external editorial source URL in 102 posts.
4. 28 posts had fewer than 650 extracted words. Length is a diagnostic only, not a target.
5. Multiple hero images are clearly unrelated to their article subjects. Examples include the Sistine Chapel on the LEVOIT air purifier page, a car blueprint on the VEVOR shoe-dryer page, a traffic light on a SpectraLite device page and an ear illustration on the DERMAPORE+ review.
6. The VEVOR PSD-011AC live export contains a non-standard `link.amazon` destination rather than a recognized direct Amazon product-detail URL. Do not restore it until the exact Amazon US product page/ASIN is verified.
7. Two ALASTIN HA IMMERSE pages share the same product/ASIN signal. Treat them as a near-duplicate candidate; do not redirect either until content, date, Search Console history and backlinks are compared.
8. Windsor.ai Search Console remains connected to the old property `sc-domain:easylifehub.top`. The Free plan previously blocked reads because both Search Console and GA4 were connected. The correct `sc-domain:honesttrove.com` property has not been verified in this connector.

## Active guardrails

- Keep `AUTOMATION_ENABLED=false`, `CONTENT_WRITES_PAUSED=true` and publishing triggers paused.
- Keep Amazon Product Advertising Content images paused pending written approval or a verified applicable exception to the mobile-site restriction in Amazon Associates policy §2(d).
- Do not upload Amazon image files to Blogger/CDN or resume Creators API image insertion/refresh.
- No new or substituted ASINs without exact product identity and current availability validation.
- No Amazon search URLs.
- No invented specs, medical claims, performance claims, ratings, prices, stock state or first-hand test experience.
- Do not merge, delete or redirect a live URL from title similarity or word count alone.
- Before any live Blogger edit, preserve the existing HTML and URL, document the reason, apply a bounded change, and verify the live result.

## Next execution sequence

### P0 — Analytics and inventory
1. Confirm/connect the exact `sc-domain:honesttrove.com` property in Windsor.ai or use Search Console exports.
2. Obtain 90-day page/query data and backlinks for all candidate overlapping pages.
3. Produce a complete 104-post ledger with: URL, target intent, product/ASIN, affiliate-link state, product identity/availability status, primary evidence, editorial image rights/relevance, word count, overlapping URLs, internal links, and repair decision.

### P1 — First repair group
1. LEVOIT Core 300-P: complete exact product/ASIN verification and publish source-grounded refresh while preserving URL.
2. VEVOR PSD-011AC: reconcile the non-standard CTA and exact-model evidence before live edit.
3. Fix the worst unrelated hero images using contextual editorial assets with recorded source/license; don't imply generated art is an authentic product photo.
4. Audit ALASTIN duplicate pair, resistance-band pair and foldable-daypack pair using search intent/history before merge.

### P2 — Internal linking and linkable assets
1. Draft and publish the air-purifier room-fit worksheet and monitor-arm fit worksheet after editorial and mobile QA.
2. Link the relevant existing pages to these assets contextually.
3. Build distinct hubs for Home Office, Garden, Coffee, Kitchen, Beauty/Skincare, Electronics and Fitness as supported by the inventory.
4. Start outreach only after useful assets are live. No paid ranking links, PBNs, automated comments, mass guest posts or excessive reciprocal exchanges.

### P3 — Technical and sale-readiness
1. Inspect robots.txt, sitemap, canonicals, indexability, redirect chains, structured data, mobile rendering and Core Web Vitals.
2. Confirm outbound Amazon click measurement, GA4 stream and current domain ownership details.
3. Maintain an asset register for article sources, image permissions, affiliate checks, domains, workflows, analytics and owner-controlled credentials.
4. Prepare buyer-facing operating documentation only after the live repair set is verified.

## External execution blockers

- No Blogger write/inspection connector is currently available to the assistant in this workspace. Repository preparation can proceed, but live Blogger changes must not be claimed until executed through the connected Apps Script/Blogger environment.
- Windsor.ai connector currently points to the old Search Console property and the free-plan account limit blocked data reads. The available Search Console actions are read-only URL inspection and sitemap listing; they do not expose a property-change/remove-account action here.
- Amazon's response to the mobile Product Advertising Content question has not yet been received. Keep the conservative image pause in place.

## What success looks like

- A smaller, coherent set of genuinely useful content clusters with clear search intent.
- Exact product links only where product identity and availability are verified.
- Primary sources for factual/specification claims.
- Relevant, licensed editorial assets with accurate alt text.
- Contextual internal links and genuinely earned external mentions.
- Correct Search Console and Analytics property coverage.
- Reversible URL consolidation supported by query and backlink evidence.
- An understandable automation and asset-transfer register for a future buyer.


## Complete structured inventory ledger (added 2026-12-19)

The 104-post LIVE export has now been parsed into three searchable JSON ledger parts (35 + 35 + 34 records), plus an index:
- `reports/audits/honest-trove-live-content-ledger-index-2026-12-19.md`
- `reports/audits/honest-trove-live-content-ledger-part-1-2026-12-19.json`
- `reports/audits/honest-trove-live-content-ledger-part-2-2026-12-19.json`
- `reports/audits/honest-trove-live-content-ledger-part-3-2026-12-19.json`

Recomputed from this ledger: 58/104 posts carry recognized direct ASINs; 46 do not; 102 lack external editorial URLs; 24 fall below 650 extracted words under this ledger's tokenizer; all 104 have an extracted image element and alt text. The earlier baseline's 28 under-650 figure used a different extraction method; the index records this discrepancy transparently. Word count is not a quality target.

The ledger confirms one repeated ASIN across multiple posts: `B0G4Q5285V` appears on both ALASTIN HA IMMERSE URLs. This is a review candidate, not an automatic merge decision.


## Complete 104-post ledger and image licensing review — corrected

All 104 LIVE posts are now indexed into a structured ledger (35 + 35 + 34 records). The extraction was corrected to read rights/license attributes from the enclosing `figure` element rather than the nested `img`.

- Ledger index: `reports/audits/honest-trove-live-content-ledger-index-2026-12-19.md`
- 3 JSON parts are in the same `reports/audits/` directory.
- Total extracted images: 105.
- 104 StockCake hero images carry `StockCake CC0` / `CC0-1.0` markers in the exported figure markup.
- One VEVOR contextual footwear image is hosted on Pexels; its exact photo page and the current Pexels commercial-use/no-attribution license are recorded in ledger part 1.
- This records source/license statements; it does not resolve editorial relevance. Several CC0 images remain clearly mismatched and still need replacement.

Current public license statements reviewed:
- StockCake license: https://stockcake.com/info/license
- Pexels license: https://www.pexels.com/license/
- Exact Pexels photo: https://www.pexels.com/photo/shoes-on-windowsill-17867600/

The only repeated direct ASIN across different articles in the structured ledger is `B0G4Q5285V`, used by both ALASTIN HA IMMERSE pages. This remains a candidate for a content/query/backlink comparison, not an automatic merge.
