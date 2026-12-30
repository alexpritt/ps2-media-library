# Collection experience follow-up

This follow-up is implemented locally. Do not deploy or modify the live
collection without approval.

## Pricing, descriptions and limited-edition vinyl artwork

- [x] Add throttled, cached public PriceCharting product-page pricing and exact URL selection.
- [x] Correct HTML content negotiation, cents parsing, provider errors and pricing labels.
- [x] Add explicit MusicBrainz/Cover Art Archive and optional Discogs pressing selection.
- [x] Preserve physical-copy titles and personal notes; label digital track listings honestly.
- [ ] Verify a real MusicBrainz/Cover Art Archive release with artwork after provider availability recovers (a read-only MusicBrainz search returned no matches, then 503 on December 29; the tested Cover Art Archive release returned 404 on December 28).
- [ ] Verify real pressing artwork and asking prices through the Fly.io backend using the configured `DISCOGS_USER_TOKEN`; no paid subscription is required by this adapter. The Fly.io health endpoint returned `ok` on December 29, but the collection overview returned HTTP 503 and the release API requires an admin session; this session did not access the credential or have an accessible authenticated browser session.
- [x] Broaden fixture-backed PriceCharting title/platform/edition coverage across PS2 and PS3; mismatched platform and edition cases are rejected.
- [ ] Verify additional real public PriceCharting product pages after provider refusals clear; a read-only God of War II product-page check returned HTTP 403 again on December 29, so no further requests were attempted.
- [x] Add owned-edition selection and hand-entered prices to owned and wish-list editing; show the owned copy's value and use it in totals.
- [x] Add official eBay API pricing, Discogs suggestions, and per-source price history with a filterable chart.
- [x] Add barcode matching, out-of-date refresh, provider status, listing exclusions, wish-list targets, collection value chart, CSV export, pasted sold prices and one-year price cleanup.
- [x] Back up the database and deploy the pricing change (December 30): backend on Fly.io, then frontend. Migrations 16–18 are applied, so rolling back to an older backend also requires restoring the pre-deploy backup.
- [ ] Remove `/data/backup-pre-deploy.db` from the Fly.io volume once the release has proven itself.
- [ ] The Availability workflow's frontend check gets HTTP 403 from Cloudflare on GitHub runners (the site returns 200 elsewhere); allow the check or change it.
- [ ] Create eBay production keys once the developer account is approved and set `EBAY_CLIENT_ID` / `EBAY_CLIENT_SECRET` on Fly.io; request Marketplace Insights access for sold prices. Verify live results, which are so far tested only against mocked responses.
- [ ] After deploying, verify Discogs edition estimates and price suggestions against a few known pressings.
- [x] Make album Fetch Tools use a selected pressing for owned and wish-list items, guard unselected edition artwork/dates, and surface successful partial-provider status notes.
- [x] Preserve selected-release details and report unavailable artwork when Cover Art Archive times out or refuses requests.
- [x] Include factual Discogs release notes when supplied by the selected-release API, with explicit source attribution and no generated prose.

## Animations and pagination

- [x] Add guarded horizontal pointer drag/swipe pagination, arrow compatibility and history preservation.
- [x] Preserve library and music wish-list pages during browser history navigation without reloading the same grid; animate in the correct direction and reset direction for new searches or filters.
- [x] Refine shared card entry timing and horizontal vinyl pop-out, including keyboard focus.
- [x] Respect reduced motion and provide usable boot fallback/explicit skip. The procedural backdrop was removed; fallback uses a dark background.
- [x] Add coordinated screen-entry fades across boot, console and library states, respecting reduced-motion preferences.
- [ ] Finish visual polish on physical desktop/mobile screens; browser viewport checks do not replace device validation. Read-only review on December 29 found no document overflow at 1440x900 or 390x844 on the entry/menu screens, or at 1440x900 on the console selector; the live collection overview returned HTTP 503, so the populated library could not be reviewed.
- [x] Exercise native touch-protocol cancellation, vertical gestures, and first/last-page boundaries in Chromium mobile emulation.
- [ ] Validate native touch swipes on the user's iPhone 18 Pro; browser emulation is not a substitute.
- [ ] Verify/upload supported boot MP4 assets with approval; documented hosted MP4 examples currently return 404. The configured 54 MB MOV played in headless Chromium and Firefox on December 28; real-device performance remains unverified.

## Firefox

- [x] Add a Firefox Playwright project and pass targeted form, release-picker, drag and boot regressions.
- [x] Complete a clean full Chromium/Firefox regression suite with browser-isolated transfer IDs.
- [x] Validate actual boot video decoding in Chromium and Firefox.
- [ ] Validate layout and boot performance on the user's iPhone 18 Pro.

## Add/Edit UX

- [x] Improve title search loading/errors, stale-query invalidation, keyboard selection and touch activation.
- [x] Share a pressing picker across owned and wish-list album forms, with explicit apply-to-draft before save.
- [x] Share title-search markup between owned and wish-list editors, and prevent conflicting release links while preserving personal notes.
- [x] Share loaded-art controls across owned and wish-list editors, with artwork source selected from the current form category.
- [x] Add direct context-aware create actions for media and console wish-list views.
- [x] Focus the first entry field on new media, console wish-list, and system forms; refocus system entry after a successful add.
- [x] Support Save & Add Another for owned/wish-list games and albums, plus wish-list consoles.
- [x] Reduce navigation and repeat-entry steps across library, wish-list, and system creation flows without changing stored data semantics.
- [x] Consolidate the remaining duplicated game/music metadata markup across owned and wish-list editors as a behavior-preserving maintenance refactor.
- [x] Cover platform changes during suggestion/detail lookups and release-art provider outages.
- [x] Expand provider-outage coverage for MusicBrainz release search and metadata; timeout and provider-refusal errors remain explicit rather than becoming empty/partial success.

## Checkpoint validation

- Backend: 118 tests passed, plus 15 subtests.
- Frontend: type check and production build passed.
- Latest form-workflow checks: Svelte/type check and production build passed; 14 targeted Chromium/Firefox tests passed for rapid entry, direct console wish-list add, and system creation.
- Additional PriceCharting fixture and MusicBrainz outage regressions passed in the full backend suite.
- Chromium editor and navigation regressions: 35 passed, including mobile touch-protocol cancellation and boundary gestures; owned/wish-list album-art picker regressions passed in Chromium and Firefox (one Firefox context-close error passed on isolated rerun).
- Full Chromium/Firefox browser suite before the latest screen-entry fades: 257 passed, one Chromium-only native-touch test skipped in Firefox (19.3 minutes). The focused navigation suite passed after the fades were added.
- Owned and wish-list album-art picker focus regressions passed in Chromium and Firefox; a transient Firefox context-close error passed on isolated rerun.
- Latest responsive navigation regressions: 23 passed, one native-touch test skipped in Firefox.
- Configured boot MOV: played at 1920x1080 in headless Chromium and Firefox.
- Targeted interaction regressions: 15 passed and one Chromium-only touch test skipped across Chromium and Firefox.
- Transfer isolation regressions: 12 passed across Chromium and Firefox after correcting test IDs.
- Corrected console-overview regression: 2 passed across Chromium and Firefox.
- Final full Chromium/Firefox E2E: 267 passed, one expected Firefox skip for Chromium-only native-touch input (15.4 minutes; one retry allowed, none needed).
- Public PriceCharting HTML lookup returned a real guide value without storing collection changes.
- No production deployment, collection import or credential changes were performed.
