# PS2 Media Library

Small freeware-style app for managing a physical game and music collection.

## What It Does

- PS2-inspired UI with boot intro, console select, library, and details screens
- Organizes both Games and Music in one catalog
- Search and player-count filtering in the game library
- Per-console visual case/disc styles for a media-shelf look
- Admin mode for add/edit/delete, bulk upload, and console management
- Editing collection entries preserves unedited metadata, and artwork can be removed from the editor.
- Completed bulk wish-list transfers remove only entries that were successfully added, even when titles match.
- Transfers retain entries changed during the request when the change is detected; review the library before retrying them.
- Unconfirmed bulk transfers and wish-list storage failures are reported so the library can be checked before retrying.
- Metadata + artwork helpers (games: LaunchBox -> IGDB -> Libretro, music: MusicBrainz/Cover Art Archive, optional Discogs, and Deezer)

## Recent Updates

Unfinished follow-up work is tracked in [TODO.md](TODO.md).

- Screen changes, filters, and management dialogs share a softer PS2-inspired motion treatment. Reduced-motion preferences suppress decorative motion, and browser navigation cancels an in-flight screen change.
- Console and media titles stay visible without hover, and library searches offer a clear-filters action when nothing matches. Empty music and console views now explain their state.
- On compact screens, toolbar actions and collection values stay labeled, while search and the scrollable library reserve their own space.
- Game and album title suggestions support keyboard and touch selection, report provider failures, and discard results from outdated queries. Bracketed game-copy labels and manually entered album editions are preserved.
- Game and album editors follow identify, review details, and artwork/save steps; manual entry remains available. Albums support multiple genres, including custom genres. Existing genres and tags are retained when unedited.
- Both owned and wish-list album editors include **Find your vinyl pressing**. Discogs is the default (it requires `DISCOGS_USER_TOKEN` on the backend); MusicBrainz remains an alternative. Search releases and load additional results, compare edition, date, country, label and catalog number when available, then verify and apply the matching release to the draft. Select any suggested edition tags before applying; they are not added automatically. Suggestions from formats and release notes need review against your copy. Discogs styles and genres are added to the draft's genres, and release notes remain labeled with their source. Existing personal notes are retained; the release URL is recorded in Overview. Before applying a different pressing, remove the old Release link and review its accompanying details and pricing. Missing pressing artwork never silently falls back to another edition; if Cover Art Archive is unavailable, the release details remain available with a warning. MusicBrainz searches include 7-inch, 10-inch and 12-inch vinyl formats, but provider outages or missing release data can still prevent a match.
- Album Fetch Tools use the selected pressing's release link from Overview for both owned items and local wish lists. If multiple links exist, review them first. An edition-labeled title without a selected pressing does not receive digital artwork or release dates. For a MusicBrainz-selected pressing, choose the corresponding Discogs release explicitly before fetching a price.
- PriceCharting supplies game guide values from public product pages. It often blocks automated requests (both search and product pages), so hand-entered prices are the dependable path. Requests are serialized, spaced at least three seconds apart by default and cached for an hour (32 responses, 2 MiB each). A refusal pauses that PriceCharting page type for an hour. No subscription, challenge bypass or automatic retry is used. A **Game Price** fetch run covers at most 15 entries and stops at the first refusal.
- **Edition and price editing:** under **Edit** on an owned or wish-list game or album, choose the edition you own (Loose / CIB / Sealed, or Standard / Limited / Repress) or leave it on Automatic. Prices typed there override fetched values and survive later fetches; clear a box to return to the fetched value. The edition drives the highlighted **Your copy** price and, for owned items, the collection totals.
- **Price sources and history:** the expanded price card has **eBay**, **Discogs** (music) and, when you have logged any, **Other** tabs, with filters for edition, price type and date range over a price-over-time chart. Each fetch records at most one point per source, type, edition and day; nothing is backfilled and there is no extra polling for history. You can log a sale you saw yourself or delete a point. History is visible only to signed-in admins unless `PRICE_HISTORY_PUBLIC=true`, and is removed with its item.
- A listing chosen under **Show Alternatives** is remembered for that item; use **Forget the listing I chose** under Edit to undo it.
- **Paste sold results:** on the eBay tab, open the sold listings in your own browser, copy the page and paste it. The app reads prices, dates and likely editions for you to review before saving. It sends nothing to eBay.
- **Matching:** save a barcode under Edit to search by it first. With eBay keys set, **Which listings counted?** lets you exclude bad matches; exclusions are remembered.
- **Keeping prices current:** eBay and Discogs figures show when they were fetched and are flagged after six hours. **Fetch Out of Date** (Game Price and Album Price) refreshes only entries older than the number of days you choose, oldest first.
- **Targets and collection value:** give a wish-list entry a target price to highlight it when the price drops to it. Fetch Tools also charts the collection value (one point per day) and exports price history as CSV.
- Fetch Tools retain the latest provider error and report HTTP status codes when a gateway returns a non-JSON error. Game lookups also report the LaunchBox failure when no fallback matches; the backend logs provider status codes and network error types without game titles.
- Game lookups without an owned item ID do not save changes to a matching collection entry.
- Discogs music pricing requires a backend `DISCOGS_USER_TOKEN` and uses **asking prices**, not sold prices. Without a chosen pressing, it estimates each edition (standard, limited, repress) from the most-collected exact-title vinyl pressing of that edition, using a barcode from a MusicBrainz selection when available. Choose a pressing for an exact figure. **Condition Premium** compares current editions only.
- Libraries support horizontal drag/swipe pagination alongside arrow buttons, retaining page bounds, normal item clicks, vertical scrolling and browser history. Quicker staggered entries and horizontally centered vinyl pop-outs support keyboard focus as well as hover.
- Reduced-motion preferences disable decorative animation and skip video playback. If the boot video is unavailable, the library choices remain usable against a dark background; an explicit Skip intro button remains available.
- First visits play the boot intro from the beginning. Returning visitors and navigation back to the menu resume the video at six seconds, unless reduced motion is enabled.
- Browser regression tests now run in both Chromium and Firefox.
- Owned-item details offer **Copy link**. Links are public, remain stable for the item's lifetime, and stop working when it is deleted; wish-list entries do not have share links. Creating a link writes one small record on first use. If clipboard access is blocked, copy the address from the browser instead.

- Fetch lookups use LaunchBox's current path-based search, require the requested console and sequel number, and retry physical-copy labels against the base title. Album lookups omit physical edition labels without renaming stored copies.
- Deezer can return multiple releases of the same album. For a multiple-match error, open the album editor and select a release from the album search suggestions; the app does not guess a release.
- Anonymous startup loads a lightweight game-count and CIB-total overview rather than the full collection. An owned library loads a search/filter index and then full metadata only for the visible page; embedded artwork loads separately. Admin sessions still load all metadata for management. Superseded requests are cancelled, and the title sort is reused across search and filter changes.
- LaunchBox metadata downloads and XML expansion are limited to 64 MiB and parsed incrementally to protect the small backend instance from memory exhaustion.

- 💰 **Pricing system** — per-item price data from PriceCharting (games: Loose / CIB / Sealed), Discogs (music: Standard / Limited / Repress) or hand entry, stored in `price_data_json` with a `price_last_fetched_at` timestamp. Background auto-refresh runs every 6 hours (configurable) and skips games unless opted in.
- 🛠️ **Fetch Tools** — Admin Hub fetch tools cover Game Art, Game Details, Game Price, Album Art, Album Details, and Album Price. Each tool supports "Fetch Empty Only" or "Re-fetch All"; game tools can target all libraries + wish list or a single console library; live progress, status, and error display are included.
- 💲 **Collection cost icons** — dollar icon in console-select toolbar shows the estimated value of all owned games (all platforms, no wish lists); library toolbar icon shows the estimate for the current view, using each copy's owned edition. Hover or focus to reveal the label on desktop; it remains visible on compact screens.
- 📋 **Details popup overhaul** — compact, readable tags; larger scrollable description section; price container pushed to the bottom with balanced spacing; expanded pricing shows your copy's value, guide/asking values per edition and condition premiums.
- ⭐ Simplified game ratings into a single star value, improved fallback behavior, and made the selected rating always visible in detail popups.
- 🌙 Added dark mode toggle polish with smooth background/fog transitions and fixed persistence in popup/detail views.
- 🧰 Expanded admin game workflow with manual LaunchBox URL fetch support and clearer fetch labeling.
- 📱 Improved mobile ergonomics across admin/detail screens (larger close targets, better header/footer spacing, cleaner action placement).
- 🖼️ Refined library visuals: better console logo readability/placement, wishlist logo accuracy by selected console, and subtle header-logo hover fade behavior.

## Agent Reference Docs

- Game fetch behavior contract and known edge cases for future agents: `docs/game-fetch-logic-reference.md`
- Fetch Tools, pricing endpoints, state variables, env vars, and schema changes: `/memories/repo/fetch-tools-reference.md`

## Stack

- Frontend: Svelte + TypeScript + Vite
- Backend: FastAPI + SQLModel (Python 3.11+)
- Database: SQLite
- Hosting model: Cloudflare Pages (frontend) + Fly.io (backend)

Collection models and read queries live in `backend/collection.py`; `backend/main.py` owns the API routes and passes the active database engine to them.

`GET /api/collection/index?category=Games` (optionally with `platform`) returns search/filter fields and per-item CIB or Standard value without artwork or full pricing JSON. `GET /api/collection/page?ids=1&ids=2` returns full metadata for 1–100 distinct IDs in requested order, with embedded artwork represented by separate URLs; it returns 404 rather than a partial page if an item is missing. Both responses are `no-store`. The frontend checks indexed fields and prices against each page and offers a retry if they differ or an item disappears. These requests are not an atomic snapshot: concurrent changes to fields not present in the index, identical ID reuse, or changes after a page loads may not be detected until the library is reloaded.

## Quick Start

### 1) Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install --require-hashes -r requirements.txt
$env:ADMIN_PASSWORD = "choose-a-strong-password"
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### 2) Frontend

```bash
cd frontend
npm install
npm run dev
```

The Vite dev server now proxies `/api/*` to `http://127.0.0.1:8000` by default, so running the backend on port `8000` is enough for local end-to-end testing.

Startup no longer creates sample games. Previously generated "Case Fit Test" entries remain in the database until removed in the app.
Existing system appearance and display-order customizations are preserved across restarts.
Built-in systems deleted through the app stay deleted on restart; they can be added again manually. Deletions made before this update may need to be repeated once.
Removing a system does not delete its games or wish-list entries. Re-add a system with the same name to see them in the console view again.
Renaming a system updates its owned games and synced game wish-list entries. Browser-only or pending wish-list edits may need manual review.
New systems, including console wish-list transfers, must have unique names ignoring case because games reference systems by name. Existing duplicate names are left untouched; resolve ambiguity before renaming.
If a library cannot be loaded, the app shows an error and a Retry button rather than treating it as empty.
The console overview also marks collection totals unavailable and offers Retry if its overview request fails. Admin management reports collection-data failures and offers a retry before opening management tools.
If the system list cannot be loaded, the app warns that the displayed list may be outdated, retains the last verified list when available, and blocks system-manager changes until Retry succeeds.
System Manager lists loaded games whose platform does not exactly match an owned system name, including case or whitespace differences. Edit those platforms or re-add a matching system; the app does not automatically rewrite them.

Game wish-list edits sync individually while logged in. Edits to different games merge; conflicting edits to the same game are kept locally for review in Admin. Unsynced changes remain in the browser and retry after login or reload. Previously saved browser-only entries remain local until edited and synced, which may require conflict review.
Console and music wish lists sync per entry across devices when logged in; public visitors can read the synced entries. Existing browser lists migrate without replacing the server list. Edits to different entries merge; concurrent changes to the same entry, including deletions, are retained for review in Admin. Unsynced edits and conflicts remain in browser storage and retry after login, reconnection, or reload. Server deletion records prevent an old browser list from silently restoring deleted entries. The browser must support Web Locks in a secure context (HTTPS or localhost); if locking or storage is unavailable, local writes and transfers are blocked rather than performed without coordination.
Back up browser wish-list data and reload all old app tabs before enabling sync. The coordinated document upgrades in place and older coordinated clients cannot edit the upgraded list. Detectable deletions from the old coordinated document are retained for review; a deletion that left no trace in browser storage cannot be reconstructed. Much older tabs that write the original keys do not use the lock; simultaneous old-client writes cannot be protected. Clearing site data or changing browsers can lose entries and changes that have not yet synced.
If stored wish-list data is malformed, has missing names or titles, or has missing or duplicate IDs, the app leaves it untouched and blocks writes and transfers for that list in the current tab. Back up the browser site data, restore a valid list, and reload; copy any unsaved edits first. For a temporary console or music storage-write failure, keep the tab open, free space and retry storage, then save the retained draft again.

Editing a game or music wish-list entry preserves its pricing and other metadata not exposed by the editor.
Moving an entry into the collection retains its existing metadata and saved pricing. New items without pricing are saved immediately and receive a durable background price lookup; Admin Hub shows pending or failed jobs and allows retry. A result is not applied if the item or its price changed while the lookup was running. Jobs resume after a restart. The worker runs only when `ENABLE_PRICE_AUTO_REFRESH` is enabled and requires a single backend process.
The Admin Hub checks price-job status when opened and warns about failed or superseded jobs and a disabled or stopped worker. Use **Refresh job status** for a fresh snapshot and retry individual jobs after reviewing them. A running thread does not prove that a provider or job is making progress. This in-app warning is not an external notification; configure independent uptime and log monitoring for operational alerts.
The backend emits warning-level JSON log messages for `price_job.failed`, `price_job.superseded`, and `price_jobs.recovered`, and an exception log with the `price_job.worker_error` event if the worker loop fails. These events contain item IDs, failure categories, or recovery counts, not item titles or notes. Other diagnostic logs, including exception tracebacks, may contain provider details. Configure a log collector and alerts for these events separately; log messages do not detect a hung worker or guarantee notification delivery.
Transfers prevent concurrent submissions in the same tab and skip entries already confirmed as added in that tab. For transfers using the updated app, the server also records the wish-list ID in the same transaction as the owned item. A retry of that ID is rejected even after a reload or deletion of the owned item; check the library before removing the wish-list entry. To deliberately add it again after review, create a new wish-list entry. The subsequent wish-list removal syncs separately; if the entry changed on another device, review the conflict.
This durable protection does not cover transfers sent by older tabs or transfers completed before this update. Always check the library after an unconfirmed result. Console and music transfers retain an entry if it changed before the coordinated removal.
Bulk uploads are not protected against duplicate submissions. If a response is lost, the server errors, or a successful response is invalid, the result is unconfirmed: check the library before retrying that line. The app does not automatically retry another upload endpoint.
Game wish-list format and region fields now sync and participate in conflict detection. Values lost before this update cannot be recovered from the server.
Fetch Tools checks for wish-list changes before applying fetched data; conflicting music results are saved for review. Cancelling or closing the tools does not undo completed updates, and an already-sent owned-item request may still finish on the server.
LaunchBox metadata ZIP parsing preserves available month and day information in supported release-date formats.

Deploy the backend before the frontend. After the backend deploy, run the **Availability** workflow manually and wait for its API contract check to pass before deploying the frontend. This verifies the collection overview, game and music indexes, and (when collection items exist) requested pages. Then reload all open app tabs before editing or transferring items. An older backend cannot process transfers or console/music sync from the updated frontend; older tabs use the previous unprotected transfer endpoints. Older tabs will no longer sync their game wish-list edits after the backend upgrade; retain or back up any browser-only changes before reloading. The old whole-list sync endpoint now requires the `X-Confirm-Wishlist-Replacement: true` header because it deletes omitted entries. The optional `backend/seed_game_library.py` script explicitly opts into that destructive replacement.

Optional frontend type and production build checks:

```bash
npm run check
npm run build
```

For browser tests, run `npm run test:e2e` from `frontend`. Install missing browser binaries with `npx playwright install chromium firefox`. Use `-- --project=firefox` or `-- --project=chromium` for a single browser. Tests use a temporary database and dedicated ports 14765 and 18765; the run stops if either port is already in use. Test results are kept in unique `frontend/test-results` subdirectories. The repository-level `.venv` must have the backend dependencies installed.

Backend direct dependencies are maintained in `backend/requirements.in` and `backend/requirements-dev.in`. Their generated `.txt` files pin transitive versions and distribution hashes; CI and the container require matching hashes and prebuilt wheels. To update them, use Python 3.11 and `uv==0.9.9`, then run from `backend`:

```bash
uv pip compile --universal --python-version 3.11 --generate-hashes --no-header --output-file requirements.txt requirements.in
uv pip compile --universal --python-version 3.11 --generate-hashes --no-header --output-file requirements-dev.txt requirements-dev.in
```

Add `--upgrade` when deliberately updating all resolved versions. Review and test both lock files together. Python 3.12 on Windows may need a compiler to build dependencies without a matching wheel; CI and the deployed container use Python 3.11 and reject source builds. The lock files do not pin the Python image or package installer itself.

## Environment Notes

- Local dev uses the Vite proxy automatically. To point the dev server at a different backend, set `VITE_API_PROXY_TARGET`.
- Set a strong `ADMIN_PASSWORD` as a backend-only secret; the API refuses to start without it. Admin sessions expire after 12 hours or on restart, and failed login attempts are temporarily limited per client address. Configure trusted proxy addressing and an edge rate limit when deploying behind a proxy; the in-process limit is not shared across instances.
- Optional boot intro sources: `VITE_BOOT_INTRO_SRC` (full intro) and `VITE_BOOT_MOBILE_SRC` (lighter mobile fallback)
- Optional `DISCOGS_USER_TOKEN`: a personal Discogs API token, configured on the backend only. It is sent only to `api.discogs.com`, never to PriceCharting, MusicBrainz or artwork hosts. Do not commit tokens or enter them into item forms.
- To create a token, sign in to Discogs and open [Developer Settings](https://www.discogs.com/settings/developers), then generate a personal access token. Set it as the backend-only `DISCOGS_USER_TOKEN` secret (for Fly.io, use the app's Secrets settings; for local development, provide it only to the backend process). Do not use a `VITE_` variable, paste it into chat, or commit it.
- Optional **eBay** pricing uses the official APIs only. Create free production keys at [developer.ebay.com](https://developer.ebay.com/my/keys) and set them as backend-only secrets `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET`. Current fixed-price listings come from the Browse API. Sold prices come from the Marketplace Insights API, which eBay grants only on approval; set `EBAY_INSIGHTS_ENABLED=true` after that. Without it, use the **Sold eBay listings** link and log prices by hand. `EBAY_DAILY_CALL_LIMIT` (default 1000, per process, resets on restart) bounds usage. Review eBay's API License Agreement and Discogs' API Terms of Use before enabling: both restrict how long price data may be kept, which price history does.
- When eBay is configured, game fetches use eBay and contact PriceCharting only for a listing you chose yourself. Discogs sales-based suggestions additionally require the seller settings on your Discogs account to be filled out.
- Price records older than one year are deleted at startup and daily, including prices you logged by hand and stored eBay/Discogs figures. An item's hand-entered price and headline guide value are kept. Set `PRICE_HISTORY_RECORD_API=false` to stop adding eBay and Discogs figures to the history (logged and pasted prices still work).
- This application uses Discogs' API but is not affiliated with, sponsored or endorsed by Discogs. "Discogs" is a trademark of Zink Media, LLC.
- MusicBrainz and Cover Art Archive require no token, but remain subject to provider availability and rate limits. They describe a specific release, not guaranteed coverage of every limited pressing. Deezer supplies digital-release metadata and track listings, not physical-edition descriptions or verified limited-vinyl covers.
- `PRICE_MIN_REQUEST_INTERVAL` controls provider spacing (default 3 seconds; never below 1 second). Cache/throttle state is per backend process; keep one worker or coordinate externally before scaling workers.
- Automatic price refreshes attempt at most `PRICE_REFRESH_BATCH_SIZE` eligible items per cycle (default 5), rotating through the collection across cycles. Games are skipped unless `PRICE_AUTO_REFRESH_GAMES=true`, to avoid routine requests to PriceCharting. A refusal pauses that provider (one hour for a PriceCharting block, otherwise five minutes) without blocking the other; queued enrichment jobs blocked by a PriceCharting challenge are marked failed, others retry after the cooldown. The rotation and cooldown are in memory and reset on process restart.

If `VITE_BOOT_INTRO_SRC` is not set, the frontend falls back to the hosted R2 intro at `https://media.theavenoircollection.com/ps2-intro.mov`.

Set `VITE_BOOT_MOBILE_SRC` to an existing, verified H.264/AAC MP4 so mobile and Firefox clients can avoid unsupported MOV codecs. The previously documented hosted 720p/1080p MP4 examples currently return 404; do not use them until uploaded and verified. No video assets are generated or uploaded by this change.

## Deploy

- Frontend: deploy `frontend/` to Cloudflare Pages
- Backend: deploy `backend/` to Fly.io with `backend/fly.toml`
- Deploy the backend with the collection index/page endpoints before deploying the frontend that uses them.
- Persistent DB on Fly: mount volume and set `DATABASE_PATH=/data/media.db`
- Keep local databases and environment files out of the backend Docker build context; the backend `.dockerignore` excludes them.
- Startup applies recorded, resumable SQLite schema migrations. Back up the database before deploying; an older application refuses to open a database with newer recorded migrations. Run one backend process against the volume.

## Availability monitoring

After the Availability workflow is added to the default branch and Actions are enabled, it checks the public API health endpoint and frontend HTML at 03:07 UTC on the first of each month. The workflow can also be started manually in the Actions tab. It makes read-only requests, retries each check three times, and fails the affected job if none succeeds. These requests consume provider resources and may incur costs even at this frequency; disable the schedule to avoid automated probe usage. Monthly checks can leave outages undetected for weeks. To prevent forks from monitoring the original site, it runs only in `alexpritt/ps2-media-library`; update the repository guard and URLs in `.github/workflows/availability.yml` if ownership or deployed hosts change.

Enable GitHub Actions failure notifications for the scheduled-workflow actor and verify delivery after activation. GitHub sends scheduled-workflow notifications to the workflow creator or the user who last changed the schedule or re-enabled it; see [GitHub's notification guidance](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs). The schedule runs only from the default branch, can be delayed or dropped, and is automatically disabled in a public repository after 60 days without repository activity. Check the Actions tab periodically and use a separate monitoring service if dependable alert delivery is required.

The API check verifies its public health response; the frontend check verifies that an HTML app shell and module-script reference are present. They do not execute the app, check individual assets, verify background-job progress or backup freshness, or guarantee that notifications were delivered. Scheduling requires Actions to be enabled on the default branch.

## Backups

Back up the SQLite database separately from unsynced browser wish-list data. Run `python backend/backup_database.py <database-path> <new-backup-path>` to create an online snapshot and check its integrity. The destination must not already exist. Test a restore by using the same command to copy a backup to a new database path. Stop all writers and preserve the current database before replacing it with a verified restore. Do not copy only a live database file while writes are occurring.

The opt-in **Weekly collection backup** workflow snapshots the Fly database and copies it through a GitHub-hosted runner to a private Cloudflare R2 bucket at 03:17 UTC each Sunday. It verifies SQLite integrity and required tables before upload, then downloads and compares the uploaded object. It does not publish an Actions artifact. The runner temporarily receives the entire database; Fly transfer, R2 operations and storage may incur charges.

To configure it:

1. Deploy a backend image containing `stream_backup.py` before enabling the workflow. The configured database path is `/data/media.db`; adjust the workflow if your deployed path differs.
2. Create a dedicated, private R2 bucket. Add one enabled expiration rule with prefix `collection/` and expiration after 30 days; the default incomplete-multipart-upload cleanup rule may remain enabled. The job checks the lifecycle configuration before every backup. R2 deletion can occur after the expiration time; do not use this bucket for unrelated objects.
3. Create an R2 S3 API token with **Object Read & Write** scoped to the backup bucket; add its keys as GitHub Actions secrets `R2_BACKUP_ACCESS_KEY_ID` and `R2_BACKUP_SECRET_ACCESS_KEY`. Separately, create an **Admin Read only** R2 token for checking lifecycle configuration and add its keys as `R2_LIFECYCLE_ACCESS_KEY_ID` and `R2_LIFECYCLE_SECRET_ACCESS_KEY`. The latter can read bucket configuration and objects across the account; restrict repository administration and secret access. R2 requires activation and may incur charges.
4. Create a short-lived app-scoped Fly SSH token for `ps2-media-library-api` and add it as `BACKUP_FLY_API_TOKEN`; rotate it before expiration. SSH access permits commands on the app. Set repository variables `R2_BACKUP_ENDPOINT` to `https://<account-id>.r2.cloudflarestorage.com` (or its documented jurisdiction-specific endpoint) and `R2_BACKUP_BUCKET` to the bucket name. Set `R2_BACKUPS_ENABLED` to `true` only after the backend, bucket, lifecycle rule and secrets are ready. The job otherwise skips, including manual runs.
5. Enable GitHub Actions failure notifications for the scheduled-workflow actor, trigger the workflow manually and restore an R2 object into an isolated database. Use the manual run's **test_alert** input to deliberately fail without accessing the database or R2 and check the triggering user's notification delivery; scheduled notifications may go to a different actor. A failed upload or verification may leave an unverified R2 object: do not rely on it. GitHub schedules can be delayed, skipped or disabled after inactivity; failure notifications do not detect a missed or skipped run. Monitor backup age independently and periodically rehearse restores.

On the machine or storage mount holding a completed, standalone backup, run `python backend/check_backup.py <backup-path> --max-age-hours 192` with an age appropriate to your schedule. Publish a snapshot to its monitored path only after it has finished copying. The check exits nonzero if the file is missing, too old, more than one minute in the future, has a SQLite WAL or rollback journal, fails SQLite's quick check, or lacks tables required by the current application. It reads the backup without changing it. Schedule this independent check and configure an alert for a nonzero exit. Modification time can change when files are copied or touched, and this check does not prove that the contents are complete or recent, that an off-site copy exists, or that a restore will work. Older schema backups may lack required tables and need separate migration during a restore rehearsal.

Synced console and music wish lists are included in database backups, but browser-only game entries, unsynced edits, and unresolved browser conflicts are not. Before clearing site data, changing browsers, or deploying the sync update, use the browser's developer tools to save the values of `ps2-console-wishlist`, `ps2-console-wishlist-coordinated-v1`, `ps2-music-wishlist`, `ps2-music-wishlist-coordinated-v1`, `ps2-game-wishlist`, and each `ps2-game-wishlist-change-*` key for the app's origin. The coordinated documents contain current entries, pending deletions, sync baselines, and unresolved conflicts; the older keys are retained for migration and reconciliation. Do not include the admin token. Close app tabs and compare with current data before restoring saved values so newer edits are not overwritten. If a previously observed server record is missing, older, or differs at the same revision, sync stops instead of silently accepting it; preserve both copies for manual recovery.

## Intended Direction

Keep the focus on organizing and exploring a physical game and music collection.
