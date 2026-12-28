#!/usr/bin/env python3
"""Seed the PS2 Media Library database with the owner's game collection.

Usage (against the live Fly.io deployment):
    python seed_game_library.py --password <ADMIN_PASSWORD>

Usage (against a local dev server):
    python seed_game_library.py --base-url http://127.0.0.1:8000 --password <ADMIN_PASSWORD>

The script:
1. Authenticates with the admin API to obtain a token.
2. Fetches the current library and wishlist state so it can skip items that
   already exist (idempotent re-runs are safe).
3. For each platform's **owned** games, calls ``POST /api/media`` (single-item
   add with LaunchBox/IGDB fetch) for every title not already in the library.
4. For each platform's **wishlist** games, calls ``PUT /api/wishlist/games/sync``
   to replace the server-side wish list with the canonical list below.

The per-item ``POST /api/media`` call intentionally goes through the normal
single-item creation endpoint so that the backend fetches cover art, disc
art, spine art, game details, and an initial price quote from PriceCharting
exactly as it would when the admin adds a title via the UI.

Duplicate detection is title-normalised (lower-case, collapsed whitespace,
stripped brackets for edition markers), so re-running after a partial seeding
session will not create duplicate entries.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from typing import Optional

import requests

DEFAULT_BASE_URL = "https://ps2-media-library-api.fly.dev"
REQUEST_DELAY = 2.0  # seconds between individual game adds to respect rate limits

# ---------------------------------------------------------------------------
# Canonical game library data
# ---------------------------------------------------------------------------

OWNED_GAMES: dict[str, list[str]] = {
    "PlayStation 2": [
        "Armored Core 3",
        "ATV Offroad Fury",
        "Baldur's Gate: Dark Alliance",
        "Baldur's Gate: Dark Alliance II",
        "Black",
        "Bully",
        "Burnout 3: Takedown",
        "Burnout Revenge",
        "Champions of Norrath",
        "Champions of Norrath: Return to Arms",
        "Eternal Ring",
        "Flatout",
        "Flatout 2",
        "God of War",
        "God of War II",
        "Grand Theft Auto: San Andreas",
        "Half-Life",
        "Hitman: Blood Money",
        "Hitman: Contracts",
        "Hitman 2: Silent Assassin",
        "Hot Wheels: Velocity X Maximum Justice",
        "ICO",
        "Jak and Daxter: The Precursor Legacy",
        "Jak II",
        "Jak III",
        "Peter Jackson's King Kong: The Official Game of the Movie",
        "Marvel: Ultimate Alliance",
        "Metal Arms: Glitch In The System",
        "Metal Gear Solid 2: Sons of Liberty",
        "Metal Gear Solid 3: Subsistence",
        "Midnight Club: Street Racing",
        "Midnight Club 2",
        "Midnight Club 3: DUB Edition Remix",
        "Need For Speed: Hot Pursuit 2",
        "Need For Speed: Underground 2",
        "Okami",
        "Persona 4",
        "Ratchet & Clank",
        "Ratchet & Clank: Going Commando",
        "Ratchet & Clank: Up Your Arsenal",
        "Ratchet: Deadlocked",
        "Red Faction",
        "Red Faction II",
        "Resident Evil 4",
        "Shadow of the Colossus",
        "Sonic Heroes",
        "The Legend of Spyro: A New Beginning",
        "The Legend of Spyro: The Eternal Night",
        "Star Wars Battlefront II",
        "Star Wars: The Force Unleashed",
        "Stuntman: Ignition",
        "The Suffering",
        "The Suffering: Ties That Bind",
        "Tom Clancy's Ghost Recon: Jungle Storm",
        "Tom Clancy's Splinter Cell",
        "Tom Clancy's Splinter Cell: Chaos Theory",
        "Tom Clancy's Splinter Cell: Pandora Tomorrow",
        "Tenchu: Wrath of Heaven",
        "Tony Hawk's Pro Skater 3",
        "Tony Hawk's Underground",
        "Transformers: The Game",
        "Unreal Tournament",
    ],
    "PlayStation 3": [
        "Aliens vs. Predator",
        "Batman: Arkham City",
        "Call of Duty: Black Ops II",
        "Demon's Souls",
        "God of War III",
        "Hitman: Absolution",
        "Infamous",
        "Journey",
        "Metal Gear Solid HD Collection",
        "Metal Gear Solid 4: Guns of the Patriots",
        "Metal Gear Solid V: The Phantom Pain",
        "Prototype",
        "Prototype 2",
        "Ratchet & Clank Future: A Crack in Time",
        "Ratchet & Clank Future: Tools of Destruction",
        "Ratchet & Clank: Into the Nexus",
        "Red Faction: Armageddon",
        "Resistance: Fall of Man",
        "Resistance 2",
        "Resistance 3",
        "Tom Clancy's Splinter Cell: Blacklist",
        "Uncharted: Drake's Fortune",
        "Uncharted 2: Among Thieves",
        "Uncharted 3: Drake's Deception",
        "WWE 2K15",
    ],
    "PlayStation 4": [
        "Assassin's Creed III Remastered",
        "Assassin's Creed IV: Black Flag",
        "Assassin's Creed: The Ezio Collection",
        "Assassin's Creed Origins",
        "Assassin's Creed Odyssey",
        "Assassin's Creed Syndicate",
        "Assassin's Creed Valhalla",
        "Battlefield 4",
        "Bloodborne",
        "Borderlands 3",
        "Dark Souls Remastered",
        "Dark Souls II: Scholar of the First Sin",
        "Dark Souls III",
        "Death Stranding",
        "Detroit: Become Human",
        "Dishonored: Definitive Edition",
        "Dishonored 2",
        "Destiny",
        "The Evil Within",
        "The Evil Within 2",
        "Fallout 4",
        "Heavy Rain & Beyond: Two Souls Collection",
        "Hitman Definitive Edition",
        "Hitman 2",
        "Horizon Zero Dawn Complete Edition",
        "Horizon Forbidden West",
        "The Last Guardian",
        "Metal Gear Solid V: Ground Zeroes",
        "Metal Gear Solid V: The Phantom Pain",
        "Red Dead Redemption",
        "Red Dead Redemption 2",
        "Sekiro: Shadows Die Twice",
        "Star Wars: Republic Commando",
        "Titanfall 2",
        "Uncharted 4: A Thief's End",
        "Watch_Dogs",
    ],
    "Xbox 360": [
        "BioShock",
        "BioShock 2",
        "Call of Duty: Black Ops [Steelcase]",
        "Call of Duty: Black Ops",
        "Call of Duty: Modern Warfare 2",
        "Dishonored",
        "Gears of War",
        "Gears of War 2",
        "Gears of War 3",
        "Grand Theft Auto IV",
        "Halo: Combat Evolved Anniversary",
        "Halo 3 [Collector's Edition]",
        "Halo 3",
        "Halo 3: ODST",
        "Halo 4",
        "Halo: Reach",
        "Mass Effect 3",
    ],
}

# Titles with edition notes (not stripped for PriceCharting matching).
# These are stored in the DB with the edition label so PriceCharting can find
# the correct CE/GOTY/Steelbook listing.
OWNED_EDITIONS: dict[str, list[tuple[str, str]]] = {
    "PlayStation 2": [
        ("Persona 4", "Disc Only"),
    ],
    "PlayStation 3": [
        ("Batman: Arkham City", "GOTY Edition"),
        ("Call of Duty: Black Ops II", "Disc Only"),
    ],
    "PlayStation 4": [
        ("Battlefield 4", "Steelcase"),
        ("Bloodborne", "GOTY Edition"),
        ("Death Stranding", "Steelcase"),
        ("Detroit: Become Human", "Quantic Dream Collection"),
        ("Heavy Rain & Beyond: Two Souls Collection", "Quantic Dream Collection"),
        ("Red Dead Redemption 2", "Steelcase"),
        ("Star Wars: Republic Commando", "Collector's Edition"),
    ],
    "Xbox 360": [],
}

# Wishlist: (title, platform, price_usd_float_or_None)
WISHLIST_GAMES: list[tuple[str, str, Optional[float]]] = [
    # PS2
    ("Alone in the Dark: The New Nightmare", "PlayStation 2", 13.55),
    ("Area 51", "PlayStation 2", 30.96),
    ("Armored Core 2", "PlayStation 2", 26.17),
    ("Armored Core: Nexus", "PlayStation 2", 101.00),
    ("Auto Modellista", "PlayStation 2", 38.61),
    ("The Bard's Tale", "PlayStation 2", 10.88),
    ("Cold Fear", "PlayStation 2", 91.00),
    ("Driv3r", "PlayStation 2", 12.00),
    ("Gauntlet: Seven Sorrows", "PlayStation 2", 14.43),
    ("King's Field: The Ancient City", "PlayStation 2", 116.99),
    ("The Punisher", "PlayStation 2", 111.53),
    ("Predator: Concrete Jungle", "PlayStation 2", 136.31),
    ("Manhunt", "PlayStation 2", 65.00),
    ("Manhunt 2", "PlayStation 2", 114.98),
    ("Silent Hill 2", "PlayStation 2", 173.50),
    ("Silent Hill 3", "PlayStation 2", 299.99),
    ("Star Wars Battlefront", "PlayStation 2", 12.99),
    ("The Thing", "PlayStation 2", 27.97),
    ("X-Men Legends", "PlayStation 2", 13.29),
    ("X-Men Legends II: Rise of Apocalypse", "PlayStation 2", 19.95),
    # PS3
    ("Infamous 2", "PlayStation 3", 10.30),
    ("Killzone Trilogy", "PlayStation 3", 39.77),
    ("Lord of the Rings: War in the North", "PlayStation 3", 15.99),
    ("The Legend of Spyro: Dawn of the Dragon", "PlayStation 3", 57.64),
    # PS4
    ("Alien: Isolation", "PlayStation 4", 20.31),
    ("Cyberpunk 2077", "PlayStation 4", 197.50),  # Collector's Edition
    ("Dark Souls III: The Fire Fades Edition", "PlayStation 4", 15.93),
    ("Devil May Cry HD Collection", "PlayStation 4", 15.62),
    ("Ghost of Tsushima: Director's Cut", "PlayStation 4", 22.50),
    ("The Last of Us Remastered", "PlayStation 4", 10.99),
    ("The Last of Us Part II", "PlayStation 4", 37.09),  # Special Edition
    ("Lies of P", "PlayStation 4", 31.42),
    ("Nier: Automata", "PlayStation 4", 16.00),
    ("Shadow of the Colossus", "PlayStation 4", 124.98),  # Special Edition
    ("Star Wars Jedi: Fallen Order", "PlayStation 4", 9.99),
    ("The Witcher 3: Wild Hunt", "PlayStation 4", 297.20),  # Collector's Edition
    ("Yakuza 0", "PlayStation 4", 17.99),
    ("Yakuza Kiwami", "PlayStation 4", 16.00),
    ("Yakuza Kiwami 2", "PlayStation 4", 22.48),
    # Xbox 360
    ("Halo: Reach", "Xbox 360", None),  # Collector's Edition
]

# Wishlist items with special edition notes
WISHLIST_EDITIONS: dict[str, str] = {
    "Cyberpunk 2077": "Collector's Edition",
    "The Last of Us Part II": "Special Edition",
    "Shadow of the Colossus": "Special Edition",
    "The Witcher 3: Wild Hunt": "Collector's Edition",
    "Halo: Reach": "Collector's Edition",
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_BRACKET_RE = re.compile(r"\s*\[.*?\]\s*")
_EDITION_STRIP_RE = re.compile(
    r"\s*(:\s*)?("
    r"goty|game of the year|definitive|complete|enhanced|remastered|hd|"
    r"collector's?|special|limited|steelcase|steelbook|disc only|"
    r"quantic dream collection|the fire fades|director's cut|scholar of the first sin"
    r")(\s+edition)?\s*$",
    re.IGNORECASE,
)


def _normalize_title(title: str) -> str:
    """Lower-case, strip bracketed notes and trailing edition words.

    Used for slug generation only.  For duplicate detection see _dedup_key.
    """
    title = _BRACKET_RE.sub(" ", title)
    title = _EDITION_STRIP_RE.sub("", title)
    return re.sub(r"\s+", " ", title).strip().lower()


def _dedup_key(title: str) -> str:
    """Stable key for duplicate detection in the owned library.

    Preserves bracketed edition markers so that "Halo 3" and
    "Halo 3 [Collector's Edition]" are treated as distinct entries.
    Strips only punctuation noise and normalises case/whitespace.
    """
    key = title.lower()
    key = re.sub(r"[''`]", "", key)          # smart/regular apostrophes
    key = re.sub(r"[:,.!?]", " ", key)        # punctuation → spaces
    return re.sub(r"\s+", " ", key).strip()


def _make_wishlist_id(title: str, platform: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _normalize_title(title)).strip("-")
    plat_slug = re.sub(r"[^a-z0-9]+", "-", platform.lower()).strip("-")
    return f"seed-{plat_slug}-{slug}"


def _make_price_data_json(price_usd: float) -> str:
    """Build a minimal price_data_json blob matching the PriceCharting schema."""
    return json.dumps(
        {
            "source": "pricecharting",
            "loose": price_usd,
            "cib": None,
            "new": None,
            "url": None,
            "matched_title": None,
        },
        separators=(",", ":"),
    )


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------

def login(session: requests.Session, base_url: str, password: str) -> str:
    resp = session.post(f"{base_url}/api/admin/login", json={"password": password}, timeout=30)
    resp.raise_for_status()
    token = (resp.json() or {}).get("token")
    if not token:
        raise RuntimeError("Login succeeded but no token returned")
    return token


def get_existing_library(session: requests.Session, base_url: str, platform: str) -> set[str]:
    """Return dedup keys for titles already in the owned library for this platform."""
    resp = session.get(
        f"{base_url}/api/media",
        params={"category": "Games", "platform": platform},
        timeout=30,
    )
    resp.raise_for_status()
    items: list[dict] = resp.json()
    return {_dedup_key(item["title"]) for item in items}


def add_library_game(
    session: requests.Session,
    base_url: str,
    token: str,
    title: str,
    platform: str,
    notes: Optional[str] = None,
) -> dict:
    """Add a single game to the owned library via POST /api/media.

    The backend will fetch game details, cover art, disc art, spine art, and
    an initial price quote from PriceCharting automatically.
    """
    payload: dict = {
        "title": title,
        "category": "Games",
        "platform": platform,
        "genre": "Action",  # placeholder; overwritten by backend fetch
        "notes": notes,
    }
    resp = session.post(
        f"{base_url}/api/media",
        json=payload,
        headers={"Authorization": "Bearer " + token},
        timeout=120,  # LaunchBox + IGDB + PriceCharting fetches can be slow
    )
    resp.raise_for_status()
    return resp.json()


def sync_wishlist(
    session: requests.Session,
    base_url: str,
    token: str,
    wishlist_items: list[dict],
) -> dict:
    resp = session.put(
        f"{base_url}/api/wishlist/games/sync",
        json=wishlist_items,
        headers={"Authorization": "Bearer " + token, "X-Confirm-Wishlist-Replacement": "true"},
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()


# ---------------------------------------------------------------------------
# Main seed logic
# ---------------------------------------------------------------------------

def seed_library(session: requests.Session, base_url: str, token: str, dry_run: bool) -> None:
    print("\n=== Seeding owned game library ===")
    for platform, titles in OWNED_GAMES.items():
        print(f"\n--- {platform} ---")
        existing: set[str] = set()
        if not dry_run:
            existing = get_existing_library(session, base_url, platform)

        # Build editions map for this platform: base_title -> note
        edition_map: dict[str, str] = {
            base: note
            for base, note in OWNED_EDITIONS.get(platform, [])
        }

        for raw_title in titles:
            key = _dedup_key(raw_title)
            if key in existing:
                print(f"  SKIP (exists)  {raw_title}")
                continue

            # Build the DB title (keep edition notes where present)
            edition_note = edition_map.get(raw_title)
            db_title = f"{raw_title} [{edition_note}]" if edition_note else raw_title
            notes_text = f"[{edition_note}]" if edition_note else None

            if dry_run:
                print(f"  DRY RUN  {db_title} ({platform})")
                continue

            try:
                result = add_library_game(session, base_url, token, db_title, platform, notes=notes_text)
                saved_title = result.get("title", db_title)
                print(f"  ADDED  {saved_title} (id={result.get('id')})")
            except requests.HTTPError as exc:
                print(f"  ERROR  {db_title}: {exc} — {exc.response.text if exc.response else ''}")
            except Exception as exc:  # noqa: BLE001
                print(f"  ERROR  {db_title}: {exc}")

            time.sleep(REQUEST_DELAY)


def build_wishlist_payload() -> list[dict]:
    """Build the full wishlist payload to sync to the server."""
    payload: list[dict] = []
    for idx, (title, platform, price_usd) in enumerate(WISHLIST_GAMES):
        wishlist_id = _make_wishlist_id(title, platform)
        edition_note = WISHLIST_EDITIONS.get(title)

        price_data_json = _make_price_data_json(price_usd) if price_usd is not None else None
        price_last_fetched_at = "2026-07-14T00:00:00Z" if price_usd is not None else None

        payload.append(
            {
                "wishlistId": wishlist_id,
                "wishlistKind": "games",
                "title": title,
                "category": "Games",
                "platform": platform,
                "genre": "",
                "genres": None,
                "year_released": None,
                "release_date": None,
                "rating": None,
                "players": None,
                "cooperative": None,
                "artist": None,
                "publisher": None,
                "cover_image": None,
                "spine_image": None,
                "disc_image": None,
                "tags": edition_note,
                "notes": f"[{edition_note}]" if edition_note else None,
                "star_rating": None,
                "price_data_json": price_data_json,
                "price_last_fetched_at": price_last_fetched_at,
                "sortOrder": idx,
            }
        )
    return payload


def seed_wishlist(session: requests.Session, base_url: str, token: str, dry_run: bool) -> None:
    print("\n=== Seeding game wish list ===")
    payload = build_wishlist_payload()

    if dry_run:
        for item in payload:
            print(f"  DRY RUN  [{item['platform']}] {item['title']}")
        return

    result = sync_wishlist(session, base_url, token, payload)
    print(f"  Synced {result.get('synced', '?')} items to server wish list")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Seed the PS2 Media Library game collection.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="API base URL")
    parser.add_argument("--password", required=True, help="Admin password")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be added without making any API calls",
    )
    parser.add_argument(
        "--library-only",
        action="store_true",
        help="Only seed the owned game library (skip wishlist)",
    )
    parser.add_argument(
        "--wishlist-only",
        action="store_true",
        help="Only seed the wish list (skip owned games)",
    )
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")

    with requests.Session() as session:
        if args.dry_run:
            token = "dry-run-token"
        else:
            print(f"Logging in to {base_url} …")
            try:
                token = login(session, base_url, args.password)
                print("  Login OK")
            except Exception as exc:  # noqa: BLE001
                print(f"Login failed: {exc}", file=sys.stderr)
                return 1

        if not args.wishlist_only:
            seed_library(session, base_url, token, dry_run=args.dry_run)

        if not args.library_only:
            seed_wishlist(session, base_url, token, dry_run=args.dry_run)

    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
