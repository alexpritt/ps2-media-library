# Collection experience follow-up

This checkpoint is implemented locally and committed for resuming later. Do not
deploy or modify the live collection without approval.

## Pricing, descriptions and limited-edition vinyl artwork

- [x] Add throttled, cached public PriceCharting product-page pricing and exact URL selection.
- [x] Correct HTML content negotiation, cents parsing, provider errors and pricing labels.
- [x] Add explicit MusicBrainz/Cover Art Archive and optional Discogs pressing selection.
- [x] Preserve physical-copy titles and personal notes; label digital track listings honestly.
- [ ] Verify real MusicBrainz/Cover Art Archive lookups after current provider HTTP 503 refusals clear.
- [ ] Configure a personal Discogs token only with approval, then verify real pressing artwork and asking prices. No paid subscription is required by this adapter.
- [ ] Broaden tested title/platform/edition coverage for public PriceCharting pages; search may remain blocked.
- [ ] Finish release-aware bulk Fetch Tools and surface successful partial-provider status notes.
- [ ] Further improve description sources without inventing descriptions or sold-price history.

## Animations and pagination

- [x] Add guarded horizontal pointer drag/swipe pagination, arrow compatibility and history preservation.
- [x] Refine shared card entry timing and horizontal vinyl pop-out, including keyboard focus.
- [x] Respect reduced motion and provide usable procedural boot fallback/explicit skip.
- [ ] Finish site-wide transition choreography and desktop/mobile visual polish.
- [ ] Validate native touch swipes on real mobile devices, cancellation and edge-boundary gestures.
- [ ] Verify/upload supported boot MP4 assets with approval; documented hosted MP4 examples currently return 404.

## Firefox

- [x] Add a Firefox Playwright project and pass targeted form, release-picker, drag and boot regressions.
- [ ] Complete the full Chromium/Firefox regression suite. The long run was stopped for this checkpoint; its idle-console pointer assumption was corrected and the focused rerun passed in both browsers.
- [ ] Validate actual boot video decoding and real-device layout/performance.

## Add/Edit UX

- [x] Improve title search loading/errors, stale-query invalidation, keyboard selection and touch activation.
- [x] Share a pressing picker across owned and wish-list album forms, with explicit apply-to-draft before save.
- [ ] Finish the broader form/process overhaul and reduce duplicated owned/wish-list form markup.
- [ ] Expand coverage for artist/platform changes during lookup, missing images and provider outages.

## Checkpoint validation

- Backend: 105 tests passed, plus 7 subtests.
- Frontend: type check and production build passed.
- Targeted interaction regressions: 14 passed across Chromium and Firefox.
- Corrected console-overview regression: 2 passed across Chromium and Firefox.
- Public PriceCharting HTML lookup returned a real guide value without storing collection changes.
- No production deployment, collection import or credential changes were performed.
