# Game Fetch Logic Reference (Agent Context)

Last updated: 2026-12-28

This document stores the canonical context provided by the user for game fetch behavior so future agents can quickly align with intended logic.

## Core Priority Rules

1. Both single upload and bulk upload should fetch game info and box art from LaunchBox first.
2. Disc/cart art should be treated as art from the physical disc/cartridge and fetched only from LaunchBox unless a new source is proven reliably equivalent.
3. Spine art should be LaunchBox-first. TheCoverProject may have candidate images, but those include baked full-cover layouts and would require robust cropping to isolate spine-only content.

## Known LaunchBox Partial-Data Cases

Some titles have LaunchBox records but may not include all art categories (disc/cart or spine). These should not fail single or bulk upload.

Examples called out by user:

- Ratchet & Clank: Into The Nexus | PS3
- Uncharted 2: Among Thieves | PS3
- Red Faction: Armageddon | PS3
- Resistance 2 | PS3
- Resistance 3 | PS3
- Borderlands 3 | PS4
- Dark Souls III | PS4
- Red Dead Redemption | PS4

Required behavior:

- If a resource is unavailable, keep the upload/fetch successful.
- Do not fail the whole operation due to missing optional art.
- Surface a status message in existing error/status UI areas indicating which resource was unavailable.

## Popup Art Selection Requirements

Apply the same non-fatal unavailable-resource logic to the art picker popups for:

- Box art
- Disc/cart art
- Spine art

Also include scraped image options for the selected category from fallback resources alongside LaunchBox options.

## Candidate-Selection Contract (Phase 3)

LaunchBox search uses `/games/results/{encoded-title}`; the obsolete `?search=` parameter returns an unrelated browse page. Candidates must match the requested platform and any supplied sequel number (Arabic and Roman numerals are equivalent). Physical-copy labels are retried against the base title, and numeric titles are retried with Roman numerals when needed. Ambiguous web matches remain HTTP 409 rather than being replaced by an unrelated metadata fallback.

The optional metadata ZIP fallback uses the same platform/sequel checks. Downloads and total uncompressed XML are capped at 64 MiB, with incremental XML parsing and serialized cache refreshes. Oversized metadata is reported in backend logs and does not replace the previous cache.

Deezer album search omits physical-copy labels such as bracketed editions and anniversary box sets. Multiple releases still require explicit selection through the album editor's search suggestions; provider errors are not reported as empty searches.

When a fetch source finds multiple plausible matches, the backend raises `HTTPException(409)` instead of guessing, so the caller can disambiguate. This mirrors the existing LaunchBox `choose_launchbox_candidate` contract for two additional sources:

- **Deezer (music):** `choose_deezer_candidate(candidates, artist, album)` — 404 if the best score is < 40 (no meaningful match); 409 if a second candidate scores >= 40 and the gap to the best is < 30, unless the best candidate is an exact artist+album match and the second is not.
- **LaunchBox (games):** existing `choose_launchbox_candidate` contract unchanged (404 if `best_score < 55`; 409 if `second_score >= 55` and gap < 30, unless best is an exact title+platform match).

### Picker endpoints (return ranked candidate lists, do not persist)

- `POST /api/launchbox/search` — existing, now backed by reusable `rank_launchbox_search_results()`.
- `POST /api/deezer/search` — new; body `{title, artist}` (title = album), returns `{results: [{title, artist, album_id, cover}]}`.
- `POST /api/pricing/game-candidates` — new; body `{title, platform}`, returns ranked PriceCharting listings `{title, platform, product_url, average}`.
- `POST /api/pricing/music-candidates` — new; body `{title, artist}`, returns ranked Discogs releases `{release_id, title, year, is_limited, thumb, url, lowest_price}`.

### Explicit-selection endpoints (apply one specific candidate)

- `POST /api/launchbox/game-data` with `launchbox_url` set — existing, unchanged; persists directly when `item_id` is also provided.
- `POST /api/deezer/music-data` with `album_id` set — bypasses search/scoring and fetches that exact Deezer album.
- `POST /api/pricing/game-data` with `product_url` set — reads the selected HTTPS PriceCharting public game page directly, with strict host/path, platform, sequel and edition checks; does not rerun search.
- `POST /api/pricing/music-data` with `release_id` set — applies that specific Discogs release's lowest asking price in USD.
- `POST /api/pricing/fetch/{item_id}` and `POST /api/pricing/fetch-wishlist` also accept optional `product_url`/`release_id` to persist an explicitly-chosen pricing candidate directly to an item.
- `POST /api/fetch-tools/music/{item_id}` accepts an optional `album_id` to resolve a specific Deezer album for an existing item (used by the bulk-review "resolve" flow).

### Bulk upload needs_review flow

`POST /api/bulk/games` and `POST /api/bulk/music` no longer treat an ambiguous (409) match as a hard failure. Instead they create a minimal item (title/platform or title/artist only, no metadata/art) and return `{status: "needs_review", id, title, error, candidates}` for that line, where `candidates` is a short ranked list (limit 5) from `rank_launchbox_search_results` / `rank_deezer_search_results`. The admin UI displays these with a "resolve" action per candidate that applies the chosen match to the already-created item without needing to re-run the upload.

`fetch_discogs_price_data` no longer averages unrelated pressings: multiple plausible matches return HTTP 409 and require release selection. Discogs needs a backend token. No provider guide/asking value is reported as a verified sold range or historical percentage change.

### Vinyl pressing workflow

- `POST /api/music/releases/search` accepts `{title, artist, source}`; source is `musicbrainz` (default) or `discogs`. Results include release ID, date, country and pressing disambiguation.
- `POST /api/music/releases/data` accepts `{release_id, source}` and returns release metadata, labeled track listing, source URL and front-cover candidates without persisting anything.
- MusicBrainz artwork comes only from the selected Cover Art Archive release ID and must be an approved front image. HTTP 404 means explicitly missing artwork, not permission to substitute another pressing. If the archive is unavailable, the selected release details remain usable and a status message reports the artwork outage.
- Both album editors require an explicit **Apply release to draft**, retain the physical-copy title and personal notes, and persist the release link in Overview when saved. Applying a different pressing is blocked until the existing release link is removed and its details reviewed.
- Album Fetch Tools use a single recorded `Release:` link to fetch that exact pressing for owned and local wish-list items; multiple distinct release links return 409 for review. A recognized edition-labeled title with no selected release does not receive digital artwork or release dates. A MusicBrainz-selected release requires explicit Discogs matching for prices; Discogs-selected releases use their exact ID.
- `POST /api/fetch-tools/music-preview` applies the same fetch rules to a transient wish-list copy and returns updated fields and status without saving. The browser's existing coordinated write/conflict handling saves any result.
- Provider requests share bounded caching and throttling. Refusals/rate limits are surfaced and trigger a cooldown; Discogs challenge-scraping fallback is removed.

## TheCoverProject Spine-Cropping Feasibility (Analysis Only)

User requested analysis only (no implementation yet):

- Feasible in principle, but likely high-complexity and fragile because source images vary by perspective, framing, and layout.
- Would require reliable detection/cropping to isolate spine segments per title.
- Should be approached as an experimental, gated fallback with measured quality before production use.

## Why This File Exists

This file is intended as a stable handoff artifact so other coding agents can reference the expected game-fetch contract quickly without reconstructing requirements from prior chat history.
