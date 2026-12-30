from pathlib import Path
from typing import Dict, Iterator, List, Literal, Optional, Tuple, Union
from difflib import SequenceMatcher
import base64
import csv
import io
import json
import logging
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict
from defusedxml import ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse
from uuid import uuid4
from xml.etree.ElementTree import Element

import requests
from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from bs4 import BeautifulSoup
from sqlalchemy import text
from sqlmodel import Field, Session, SQLModel, create_engine, select
import admin_auth
import collection
import ebay_market
from collection import MediaItem, MediaPage
from price_editions import EDITIONS, collection_value, excluded_listings, item_barcode, parse_price_data
from price_history import (
    CollectionValueSnapshot, PriceHistory, delete_price_history, log_price_points, move_price_history,
    purge_old_price_data, record_fetched_prices, retention_cutoff, snapshot_collection_value,
)
from music_releases import fetch_release, search_releases

DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(Path(__file__).parent / "media.db")))
FRONTEND_BUILD_DIR = Path(__file__).parent.parent / "frontend" / "build"

app = FastAPI(title="PS2 Media Library API")

allowed_origins = [
    "http://127.0.0.1:4173",
    "http://localhost:4173",
    "https://theavenoircollection.com",
    "https://www.theavenoircollection.com",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
admin_tokens = admin_auth.tokens


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


ENABLE_KEYLESS_METADATA_FALLBACK = env_flag("ENABLE_KEYLESS_METADATA_FALLBACK", default=True)
ENABLE_SCREENSCRAPER_FALLBACK = env_flag("ENABLE_SCREENSCRAPER_FALLBACK", default=False)
ENABLE_MOBYGAMES_SCRAPE_FALLBACK = env_flag("ENABLE_MOBYGAMES_SCRAPE_FALLBACK", default=False)
ENABLE_IGDB_FALLBACK = env_flag("ENABLE_IGDB_FALLBACK", default=True)
ENABLE_LIBRETRO_BOXART = env_flag("ENABLE_LIBRETRO_BOXART", default=True)
ENABLE_PRICE_AUTO_REFRESH = env_flag("ENABLE_PRICE_AUTO_REFRESH", default=True)
MOBYGAMES_MIN_REQUEST_INTERVAL = env_float("MOBYGAMES_MIN_REQUEST_INTERVAL", default=1.5)
LAUNCHBOX_METADATA_REFRESH_SECONDS = max(300.0, env_float("LAUNCHBOX_METADATA_REFRESH_SECONDS", default=86400.0))
LAUNCHBOX_METADATA_ZIP_URL = (os.getenv("LAUNCHBOX_METADATA_ZIP_URL") or "").strip()
PRICE_MIN_REQUEST_INTERVAL = max(1.0, env_float("PRICE_MIN_REQUEST_INTERVAL", default=3.0))
PRICE_REFRESH_INTERVAL_SECONDS = max(3600.0, env_float("PRICE_REFRESH_INTERVAL_SECONDS", default=21600.0))
PRICE_REFRESH_BATCH_SIZE = max(1, int(env_float("PRICE_REFRESH_BATCH_SIZE", default=5.0)))
PRICE_REFRESH_DUE_DAYS = max(28, int(env_float("PRICE_REFRESH_DUE_DAYS", default=30.0)))
# PriceCharting challenges automated clients, so unattended game lookups are opt-in.
PRICE_AUTO_REFRESH_GAMES = env_flag("PRICE_AUTO_REFRESH_GAMES", default=False)
PRICECHARTING_PLATFORM_ALIASES = {
    "ps1": "playstation",
    "ps2": "playstation-2",
    "ps3": "playstation-3",
    "ps4": "playstation-4",
    "ps5": "playstation-5",
}
DISCOGS_USER_TOKEN = (os.getenv("DISCOGS_USER_TOKEN") or "").strip()
EBAY_CLIENT_ID = (os.getenv("EBAY_CLIENT_ID") or "").strip()
EBAY_CLIENT_SECRET = (os.getenv("EBAY_CLIENT_SECRET") or "").strip()
# Sold prices need eBay's separate approval for the Marketplace Insights API.
EBAY_INSIGHTS_ENABLED = env_flag("EBAY_INSIGHTS_ENABLED", default=False)
EBAY_DAILY_CALL_LIMIT = max(1, int(env_float("EBAY_DAILY_CALL_LIMIT", default=1000.0)))
PRICE_HISTORY_PUBLIC = env_flag("PRICE_HISTORY_PUBLIC", default=False)
# Off: the chart keeps only prices you log yourself, nothing returned by eBay or Discogs.
PRICE_HISTORY_RECORD_API = env_flag("PRICE_HISTORY_RECORD_API", default=True)

IGDB_CLIENT_ID = (os.getenv("IGDB_CLIENT_ID") or "").strip()
IGDB_CLIENT_SECRET = (os.getenv("IGDB_CLIENT_SECRET") or "").strip()
IGDB_OAUTH_URL = "https://id.twitch.tv/oauth2/token"
IGDB_API_BASE_URL = "https://api.igdb.com/v4"

DEFAULT_HTTP_HEADERS = {"User-Agent": "Mozilla/5.0"}
MOBYGAMES_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}
MOBYGAMES_BASE_URL = "https://www.mobygames.com"
_mobygames_html_cache: Dict[str, str] = {}
_mobygames_last_request_at = 0.0
_igdb_access_token: Optional[str] = None
_igdb_access_token_expiry = 0.0
_launchbox_metadata_cache: List[dict] = []
_launchbox_metadata_last_refresh_at = 0.0
_launchbox_metadata_source_url: Optional[str] = None
_launchbox_metadata_last_error: Optional[str] = None
_launchbox_metadata_refresh_lock = threading.Lock()
LAUNCHBOX_METADATA_MAX_BYTES = 64 * 1024 * 1024
_pricing_last_request_at = 0.0
_pricing_request_lock = threading.Lock()
_pricing_get_lock = threading.Lock()
_pricing_response_cache: OrderedDict = OrderedDict()
_pricing_blocked_until: Dict[str, float] = {}
_pricing_blocked_lock = threading.Lock()
_ebay_tokens: Dict[str, Tuple[str, float]] = {}
_ebay_calls: Dict[str, int] = {}
_discogs_suggestions_off_until = 0.0
_pricing_refresh_lock = threading.Lock()
_pricing_refresh_cursor: Optional[int] = None
_pricing_scheduler_started = False
logger = logging.getLogger("ps2-media-library")

PRICE_USER_AGENT = "PS2MediaLibrary/1.0 (+https://theavenoircollection.com)"

LIBRETRO_PLATFORM_REPO_ALIASES: Dict[str, List[str]] = {
    "playstation 2": ["Sony - PlayStation 2"],
    "playstation 3": ["Sony - PlayStation 3"],
    "playstation 4": ["Sony - PlayStation 4"],
    "playstation": ["Sony - PlayStation"],
    "playstation portable": ["Sony - PlayStation Portable"],
    "playstation vita": ["Sony - PlayStation Vita"],
    "nintendo ds": ["Nintendo - Nintendo DS"],
    "nintendo 3ds": ["Nintendo - Nintendo 3DS"],
    "game boy": ["Nintendo - Game Boy"],
    "game boy color": ["Nintendo - Game Boy Color"],
    "game boy advance": ["Nintendo - Game Boy Advance"],
    "gamecube": ["Nintendo - GameCube"],
    "wii": ["Nintendo - Wii"],
    "xbox": ["Microsoft - Xbox"],
    "xbox 360": ["Microsoft - Xbox 360"],
}

IGDB_PLATFORM_IDS: Dict[str, List[int]] = {
    "playstation": [7],
    "playstation 2": [8],
    "playstation 3": [9],
    "playstation 4": [48],
    "playstation 5": [167],
    "playstation portable": [38],
    "playstation vita": [46],
    "xbox": [11],
    "xbox 360": [12],
    "xbox one": [49],
    "xbox series": [169],
    "nintendo ds": [20],
    "nintendo 3ds": [37],
    "wii": [5],
    "wii u": [41],
    "gamecube": [21],
    "game boy": [33],
    "game boy advance": [24],
    "nintendo switch": [130],
}


def safe_fetch_image_data_uri(image_url: Optional[str]) -> Optional[str]:
    if not image_url:
        return None
    try:
        return fetch_image_data_uri(image_url)
    except Exception:
        return None


def ensure_igdb_access_token(force_refresh: bool = False) -> Optional[str]:
    global _igdb_access_token, _igdb_access_token_expiry

    if not ENABLE_IGDB_FALLBACK:
        return None
    if not IGDB_CLIENT_ID or not IGDB_CLIENT_SECRET:
        return None

    now = time.monotonic()
    if not force_refresh and _igdb_access_token and now < (_igdb_access_token_expiry - 60.0):
        return _igdb_access_token

    token_response = requests.post(
        IGDB_OAUTH_URL,
        params={
            "client_id": IGDB_CLIENT_ID,
            "client_secret": IGDB_CLIENT_SECRET,
            "grant_type": "client_credentials",
        },
        timeout=20,
        headers=DEFAULT_HTTP_HEADERS,
    )
    token_response.raise_for_status()
    payload = token_response.json() or {}

    token = payload.get("access_token")
    expires_in = payload.get("expires_in") or 3600
    if not token:
        return None

    _igdb_access_token = str(token)
    _igdb_access_token_expiry = now + float(expires_in)
    return _igdb_access_token


def igdb_post(endpoint: str, apicalypse_query: str) -> list:
    token = ensure_igdb_access_token()
    if not token:
        return []

    url = f"{IGDB_API_BASE_URL}/{endpoint.lstrip('/')}"
    headers = {
        "Client-ID": IGDB_CLIENT_ID,
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }

    response = requests.post(url, data=apicalypse_query, headers=headers, timeout=25)
    if response.status_code == 401:
        token = ensure_igdb_access_token(force_refresh=True)
        if not token:
            return []
        headers["Authorization"] = f"Bearer {token}"
        response = requests.post(url, data=apicalypse_query, headers=headers, timeout=25)

    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, list) else []


def igdb_cover_url(raw_url: Optional[str]) -> Optional[str]:
    if not raw_url:
        return None
    url = raw_url.strip()
    if url.startswith("//"):
        url = f"https:{url}"
    return re.sub(r"/t_[^/]+/", "/t_1080p/", url)


def igdb_platform_ids_for(platform: str) -> List[int]:
    normalized = normalize_title_for_match(platform)
    if normalized in IGDB_PLATFORM_IDS:
        return IGDB_PLATFORM_IDS[normalized]
    for key, ids in IGDB_PLATFORM_IDS.items():
        if key in normalized or normalized in key:
            return ids
    return []


def score_igdb_candidate(name: str, title: str, platform_name: str, platform: str) -> int:
    score = 0
    target_key = normalize_launchbox_key(title)
    candidate_key = normalize_launchbox_key(name)
    target_loose = normalize_title_for_match(title)
    candidate_loose = normalize_title_for_match(name)
    target_tokens = set(title_tokens(title))
    candidate_tokens = set(title_tokens(name))

    if candidate_key == target_key:
        score += 140
    elif target_key and (target_key in candidate_key or candidate_key in target_key):
        score += 90

    if target_tokens and candidate_tokens:
        overlap = len(target_tokens.intersection(candidate_tokens))
        union = len(target_tokens.union(candidate_tokens))
        if union:
            score += int((overlap / union) * 80)

    if target_loose and candidate_loose:
        similarity = SequenceMatcher(None, target_loose, candidate_loose).ratio()
        score += int(similarity * 50)

    platform_haystack = normalize_title_for_match(platform_name)
    target_platform = normalize_title_for_match(platform)
    if target_platform and (target_platform in platform_haystack or platform_haystack in target_platform):
        score += 35

    return score


def map_igdb_esrb_rating(age_ratings: list) -> Optional[str]:
    if not isinstance(age_ratings, list):
        return None
    # IGDB category=1 is ESRB. Common rating enum values map to RP/E/E10/T/M/AO.
    esrb_map = {
        6: "RP",
        7: "EC",
        8: "E",
        9: "E10+",
        10: "T",
        11: "M",
        12: "AO",
    }
    for entry in age_ratings:
        if not isinstance(entry, dict):
            continue
        if entry.get("category") != 1:
            continue
        mapped = esrb_map.get(entry.get("rating"))
        if mapped:
            return mapped
    return None


def launchbox_metadata_candidate_urls() -> List[str]:
    urls: List[str] = []
    if LAUNCHBOX_METADATA_ZIP_URL:
        urls.append(LAUNCHBOX_METADATA_ZIP_URL)

    urls.extend(
        [
            "https://gamesdb.launchbox-app.com/metadata.zip",
            "https://gamesdb.launchbox-app.com/Metadata.zip",
            "https://gamesdb.launchbox-app.com/downloads/metadata.zip",
            "https://gamesdb.launchbox-app.com/downloads/Metadata.zip",
            "https://gamesdb.launchbox-app.com",
            "https://gamesdb.launchbox-app.com/downloads",
        ]
    )

    deduped: List[str] = []
    for url in urls:
        if url and url not in deduped:
            deduped.append(url)
    return deduped


def try_download_launchbox_metadata_zip() -> Tuple[Optional[bytes], Optional[str]]:
    for candidate_url in launchbox_metadata_candidate_urls():
        try:
            content, content_type = download_launchbox_metadata_url(candidate_url, 30)
        except requests.RequestException:
            continue

        if candidate_url.lower().endswith(".zip") or "application/zip" in content_type or content[:2] == b"PK":
            return content, candidate_url

        if "html" not in content_type:
            continue

        soup = BeautifulSoup(content, "html.parser")

        for anchor in soup.find_all("a", href=True):
            href = anchor.get("href", "")
            label = (anchor.get_text(" ", strip=True) or "").lower()
            href_lower = href.lower()
            if ".zip" not in href_lower:
                continue
            if "metadata" not in href_lower and "metadata" not in label and "games" not in label:
                continue
            resolved = urljoin(candidate_url, href)
            try:
                zip_content, _ = download_launchbox_metadata_url(resolved, 45)
            except requests.RequestException:
                continue
            if zip_content[:2] == b"PK":
                return zip_content, resolved

    return None, None


def download_launchbox_metadata_url(url: str, timeout: int) -> Tuple[bytes, str]:
    with requests.get(url, timeout=timeout, headers=DEFAULT_HTTP_HEADERS, stream=True) as response:
        response.raise_for_status()
        content = io.BytesIO()
        for chunk in response.iter_content(chunk_size=65536):
            if content.tell() + len(chunk) > LAUNCHBOX_METADATA_MAX_BYTES:
                raise ValueError("LaunchBox metadata download exceeds the 64 MiB limit")
            content.write(chunk)
        return content.getvalue(), (response.headers.get("content-type") or "").lower()


def parse_launchbox_metadata_zip_entries(zip_content: bytes) -> List[dict]:
    entries: List[dict] = []

    with zipfile.ZipFile(io.BytesIO(zip_content)) as archive:
        xml_size = sum(info.file_size for info in archive.infolist() if info.filename.lower().endswith(".xml"))
        if xml_size > LAUNCHBOX_METADATA_MAX_BYTES:
            raise ValueError("LaunchBox metadata XML exceeds the 64 MiB limit")
        for name in archive.namelist():
            if not name.lower().endswith(".xml"):
                continue
            try:
                with archive.open(name) as source:
                    events = ET.iterparse(source, events=("start", "end"))
                    stack: List[Element] = []
                    for event, node in events:
                        if event == "start":
                            stack.append(node)
                            continue
                        if node.tag.lower() == "game":
                            entries.append(parse_launchbox_metadata_game(node))
                        stack.pop()
                        if not stack or (len(stack) == 1 and stack[0].tag.lower() != "game") or node.tag.lower() == "game":
                            node.clear()
                            if stack:
                                stack[-1].remove(node)
            except ET.ParseError as exc:
                logger.warning("Could not parse LaunchBox metadata XML %s: %s", name, exc)

    return [entry for entry in entries if entry["title"]]


def parse_launchbox_metadata_game(game_node: Element) -> dict:
    def first_text(tags: List[str]) -> Optional[str]:
        for tag in tags:
            match = game_node.find(f".//{tag}")
            if match is not None and match.text and match.text.strip():
                return match.text.strip()
        return None

    def split_multi(value: Optional[str]) -> List[str]:
        return [part.strip() for part in re.split(r"[;,|]", value or "") if part.strip()]

    title = first_text(["Title", "Name", "GameTitle"])
    platform = first_text(["Platform", "PlatformName", "Console"])
    release_date = normalize_release_date(first_text(["ReleaseDate", "ReleaseDateUtc", "ReleaseDateUTC", "Release", "Year"]))
    year_released = parse_optional_int(first_text(["ReleaseYear", "Year"]))
    if year_released is None and release_date:
        year_released = parse_optional_int(release_date[:4])
    return {
        "title": title,
        "platform": platform,
        "release_date": release_date,
        "year_released": year_released,
        "rating": first_text(["ESRB", "Rating"]),
        "players": first_text(["MaxPlayers", "Players"]),
        "cooperative": first_text(["Cooperative", "Co-op", "CoOp"]),
        "publishers": split_multi(first_text(["Publishers", "Publisher"])),
        "gameGenres": split_multi(first_text(["Genres", "Genre"])),
        "notes": first_text(["Overview", "Description", "Summary"]),
        "coverImage": None,
        "spineImage": None,
        "discImage": None,
        "metadata_source": "launchbox-metadata-zip",
    }


def refresh_launchbox_metadata_cache(force_refresh: bool = False) -> None:
    with _launchbox_metadata_refresh_lock:
        _refresh_launchbox_metadata_cache(force_refresh)


def _refresh_launchbox_metadata_cache(force_refresh: bool = False) -> None:
    global _launchbox_metadata_cache
    global _launchbox_metadata_last_refresh_at
    global _launchbox_metadata_source_url
    global _launchbox_metadata_last_error

    now = time.monotonic()
    if not force_refresh and (now - _launchbox_metadata_last_refresh_at) < LAUNCHBOX_METADATA_REFRESH_SECONDS:
        return

    _launchbox_metadata_last_refresh_at = now
    _launchbox_metadata_last_error = None
    _launchbox_metadata_source_url = None

    try:
        zip_content, source_url = try_download_launchbox_metadata_zip()
        if not zip_content:
            _launchbox_metadata_last_error = "metadata zip not discoverable"
            return
        parsed_entries = parse_launchbox_metadata_zip_entries(zip_content)
        if not parsed_entries:
            _launchbox_metadata_last_error = "metadata zip parsed but no game entries found"
            return
        _launchbox_metadata_cache = parsed_entries
        _launchbox_metadata_source_url = source_url
    except Exception as exc:
        _launchbox_metadata_last_error = str(exc)
        logger.warning("LaunchBox metadata cache refresh failed: %s", exc)


def find_launchbox_metadata_match(title: str, platform: str) -> Optional[dict]:
    refresh_launchbox_metadata_cache()
    if not _launchbox_metadata_cache:
        return None
    try:
        best_entry = choose_launchbox_candidate(_launchbox_metadata_cache, title, platform)
    except HTTPException as exc:
        if exc.status_code == 404:
            return None
        raise
    if score_launchbox_candidate(best_entry, title, platform) < 70:
        return None
    return dict(best_entry)


def libretro_repo_candidates(platform: str) -> List[str]:
    normalized = normalize_title_for_match(platform)
    if normalized in LIBRETRO_PLATFORM_REPO_ALIASES:
        return LIBRETRO_PLATFORM_REPO_ALIASES[normalized]
    for key, repos in LIBRETRO_PLATFORM_REPO_ALIASES.items():
        if key in normalized or normalized in key:
            return repos
    return []


def libretro_title_candidates(title: str) -> List[str]:
    base = (title or "").strip()
    if not base:
        return []

    candidates = [
        base,
        re.sub(r"\s+", " ", base),
        base.replace(":", " -"),
        re.sub(r"\s*\([^)]*\)", "", base).strip(),
        re.sub(r"\s*\[[^\]]*\]", "", base).strip(),
    ]

    deduped: List[str] = []
    for candidate in candidates:
        c = candidate.strip()
        if c and c not in deduped:
            deduped.append(c)
    return deduped


def response_to_data_uri(response: requests.Response) -> Optional[str]:
    if not response.ok:
        return None
    content_type = response.headers.get("content-type", "image/jpeg").split(";", 1)[0].strip() or "image/jpeg"
    if not content_type.startswith("image/"):
        return None
    encoded = base64.b64encode(response.content).decode("utf-8")
    return f"data:{content_type};base64,{encoded}"


def fetch_libretro_cover_image(title: str, platform: str) -> Optional[str]:
    if not ENABLE_LIBRETRO_BOXART:
        return None

    repos = libretro_repo_candidates(platform)
    if not repos:
        return None

    for repo in repos:
        repo_path = quote(repo, safe="")
        for candidate_title in libretro_title_candidates(title):
            encoded_title = quote(candidate_title, safe="")
            for ext in ["png", "jpg", "jpeg"]:
                image_url = (
                    f"https://raw.githubusercontent.com/libretro-thumbnails/{repo_path}/master/"
                    f"Named_Boxarts/{encoded_title}.{ext}"
                )
                try:
                    response = requests.get(image_url, timeout=15, headers=DEFAULT_HTTP_HEADERS)
                except requests.RequestException:
                    continue
                image_data_uri = response_to_data_uri(response)
                if image_data_uri:
                    return image_data_uri
    return None


def fetch_igdb_cover_options(title: str, platform: str, limit: int = 8) -> List[str]:
    if not ENABLE_IGDB_FALLBACK:
        return []

    platform_ids = igdb_platform_ids_for(platform)
    where_clause = "where version_parent = null"
    if platform_ids:
        where_clause += f" & platforms = ({','.join(str(platform_id) for platform_id in platform_ids)})"
    sanitized_title = title.replace("\\", " ").replace('"', "")
    query = (
        "fields name,platforms.name,cover.url; "
        f"search \"{sanitized_title}\"; "
        f"{where_clause}; limit 15;"
    )

    try:
        candidates = igdb_post("games", query)
    except Exception:
        return []

    if not candidates:
        return []

    ranked = sorted(
        candidates,
        key=lambda entry: score_igdb_candidate(
            str(entry.get("name") or ""),
            title,
            ", ".join(str(platform_entry.get("name") or "") for platform_entry in (entry.get("platforms") or []) if isinstance(platform_entry, dict)),
            platform,
        ),
        reverse=True,
    )

    options: List[str] = []
    for candidate in ranked[:10]:
        cover = candidate.get("cover")
        if not isinstance(cover, dict):
            continue
        cover_url = igdb_cover_url(str(cover.get("url") or ""))
        image_data = safe_fetch_image_data_uri(cover_url)
        if image_data and image_data not in options:
            options.append(image_data)
            if len(options) >= limit:
                break
    return options


def resolve_cover_image_with_priority(title: str, platform: str, launchbox_cover_image: Optional[str]) -> Tuple[Optional[str], str]:
    if launchbox_cover_image:
        return launchbox_cover_image, "launchbox"

    igdb_cover_options = fetch_igdb_cover_options(title, platform, limit=1)
    if igdb_cover_options:
        return igdb_cover_options[0], "igdb"

    libretro_cover = fetch_libretro_cover_image(title, platform)
    if libretro_cover:
        return libretro_cover, "libretro"

    return None, "none"


def fetch_igdb_game_data(title: str, platform: str) -> Optional[dict]:
    if not ENABLE_IGDB_FALLBACK:
        return None

    platform_ids = igdb_platform_ids_for(platform)
    where_clause = "where version_parent = null"
    if platform_ids:
        where_clause += f" & platforms = ({','.join(str(platform_id) for platform_id in platform_ids)})"
    sanitized_title = title.replace("\\", " ").replace('"', "")
    query = (
        "fields name,summary,first_release_date,genres.name,involved_companies.publisher,involved_companies.company.name,"
        "cover.url,age_ratings.category,age_ratings.rating,multiplayer_modes.onlinemax,multiplayer_modes.offlinemax,multiplayer_modes.campaigncoop,multiplayer_modes.onlinecoop,multiplayer_modes.offlinecoop,platforms.name; "
        f"search \"{sanitized_title}\"; "
        f"{where_clause}; limit 12;"
    )

    try:
        results = igdb_post("games", query)
    except Exception:
        return None

    if not results:
        return None

    ranked = sorted(
        results,
        key=lambda entry: score_igdb_candidate(
            str(entry.get("name") or ""),
            title,
            ", ".join(str(platform_entry.get("name") or "") for platform_entry in (entry.get("platforms") or []) if isinstance(platform_entry, dict)),
            platform,
        ),
        reverse=True,
    )
    best = ranked[0]

    best_score = score_igdb_candidate(
        str(best.get("name") or ""),
        title,
        ", ".join(str(platform_entry.get("name") or "") for platform_entry in (best.get("platforms") or []) if isinstance(platform_entry, dict)),
        platform,
    )
    if best_score < 70:
        return None

    release_date = None
    year_released = None
    first_release_date = best.get("first_release_date")
    if isinstance(first_release_date, (int, float)):
        try:
            release_ts = int(first_release_date)
            release_struct = time.gmtime(release_ts)
            release_date = time.strftime("%Y-%m-%d", release_struct)
            year_released = release_struct.tm_year
        except Exception:
            release_date = None
            year_released = None

    publishers: List[str] = []
    involved_companies = best.get("involved_companies") or []
    if isinstance(involved_companies, list):
        for entry in involved_companies:
            if not isinstance(entry, dict):
                continue
            company = entry.get("company")
            if not isinstance(company, dict):
                continue
            company_name = str(company.get("name") or "").strip()
            if not company_name:
                continue
            if entry.get("publisher"):
                publishers.append(company_name)
        if not publishers:
            for entry in involved_companies:
                if not isinstance(entry, dict):
                    continue
                company = entry.get("company")
                if not isinstance(company, dict):
                    continue
                company_name = str(company.get("name") or "").strip()
                if company_name and company_name not in publishers:
                    publishers.append(company_name)

    game_genres = [
        str(genre_entry.get("name") or "").strip()
        for genre_entry in (best.get("genres") or [])
        if isinstance(genre_entry, dict) and str(genre_entry.get("name") or "").strip()
    ]

    players = None
    cooperative = None
    multiplayer_modes = best.get("multiplayer_modes") or []
    if isinstance(multiplayer_modes, list):
        max_players = 0
        has_coop = False
        for mode_entry in multiplayer_modes:
            if not isinstance(mode_entry, dict):
                continue
            for key in ["onlinemax", "offlinemax"]:
                candidate_players = mode_entry.get(key)
                if isinstance(candidate_players, int):
                    max_players = max(max_players, candidate_players)
            if bool(mode_entry.get("campaigncoop")) or bool(mode_entry.get("onlinecoop")) or bool(mode_entry.get("offlinecoop")):
                has_coop = True
        if max_players > 0:
            players = max_players
        cooperative = "Yes" if has_coop else "No"

    cover_url = None
    cover_entry = best.get("cover")
    if isinstance(cover_entry, dict):
        cover_url = igdb_cover_url(str(cover_entry.get("url") or ""))

    cover_image = safe_fetch_image_data_uri(cover_url)

    return {
        "title": str(best.get("name") or title),
        "platform": platform,
        "release_date": release_date,
        "year_released": year_released,
        "rating": map_igdb_esrb_rating(best.get("age_ratings") or []),
        "players": players,
        "cooperative": cooperative,
        "publishers": publishers,
        "gameGenres": game_genres,
        "notes": str(best.get("summary") or "").strip() or None,
        "coverImage": cover_image,
        "spineImage": None,
        "discImage": None,
        "data_source": "igdb",
        "is_partial_fallback": True,
        "completeness": {
            "metadata": True,
            "cover": bool(cover_image),
            "disc": False,
            "spine": False,
            "cart": False,
        },
    }


def iter_file_range(file_path: Path, start: int, end: int, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    with file_path.open("rb") as file_obj:
        file_obj.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            read_size = min(chunk_size, remaining)
            data = file_obj.read(read_size)
            if not data:
                break
            remaining -= len(data)
            yield data

class WishlistPriceFetchRequest(SQLModel):
    title: str
    category: str
    platform: Optional[str] = None
    artist: Optional[str] = None
    notes: Optional[str] = None
    product_url: Optional[str] = None
    release_id: Optional[int] = None
    owned_edition: Optional[str] = None
    price_data_json: Optional[str] = None
    wishlist_id: Optional[str] = None


class PriceHistoryEntry(SQLModel):
    subject: str
    source: Literal["ebay", "discogs", "other"]
    kind: Literal["sold", "asking"]
    edition: str
    value: float
    recorded_on: str
    note: Optional[str] = None


class LoggedPrice(SQLModel):
    value: float
    recorded_on: str


class PriceHistoryBatch(SQLModel):
    subject: str
    source: Literal["ebay", "discogs", "other"]
    kind: Literal["sold", "asking"]
    edition: str
    points: List[LoggedPrice]
    note: Optional[str] = None


class EbayListingsRequest(SQLModel):
    title: str
    category: str
    platform: Optional[str] = None
    artist: Optional[str] = None
    price_data_json: Optional[str] = None


class GameSystem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    system_id: str = Field(unique=True)
    name: str
    short_name: str
    logo: str
    logo_image: Optional[str] = None  # Base64 encoded image data
    case_type: str = "disc"
    appearance_preset: Optional[str] = None
    is_cartridge_inferred: bool = False
    display_order: int = Field(default=0)


class RemovedDefaultSystem(SQLModel, table=True):
    system_id: str = Field(primary_key=True)


class WishlistGame(SQLModel, table=True):
    """Server-side storage for game/music wish list items.

    Each row mirrors the shape of a ``WishlistMediaItem`` stored in the
    browser's localStorage, allowing the wish list to be seeded, synced,
    and shared across sessions without depending on a single client.
    ``wishlist_id`` is the stable client-generated string key used as the
    de-duplication identifier across sync operations.
    """

    id: Optional[int] = Field(default=None, primary_key=True)
    wishlist_id: str = Field(unique=True, index=True)
    title: str
    category: str = "Games"
    platform: Optional[str] = None
    genre: Optional[str] = None
    genres: Optional[str] = None
    year_released: Optional[int] = None
    release_date: Optional[str] = None
    rating: Optional[str] = None
    players: Optional[int] = None
    cooperative: Optional[str] = None
    artist: Optional[str] = None
    publisher: Optional[str] = None
    format: Optional[str] = None
    region: Optional[str] = None
    cover_image: Optional[str] = None
    spine_image: Optional[str] = None
    disc_image: Optional[str] = None
    tags: Optional[str] = None
    notes: Optional[str] = None
    star_rating: Optional[int] = None
    price_data_json: Optional[str] = None
    price_last_fetched_at: Optional[str] = None
    owned_edition: Optional[str] = None
    sort_order: int = Field(default=0)


class WishlistGameChange(SQLModel):
    wishlistId: str
    base: Optional[dict] = Field(...)
    item: Optional[dict] = Field(...)


class SyncedWishlistEntry(SQLModel, table=True):
    kind: str = Field(primary_key=True)
    wishlist_id: str = Field(primary_key=True)
    revision: int
    item_json: Optional[str] = None


class SyncedWishlistChange(SQLModel):
    wishlistId: str
    baseRevision: int = Field(ge=0)
    item: Optional[dict] = Field(...)


class WishlistTransferRecord(SQLModel, table=True):
    wishlist_kind: str = Field(primary_key=True)
    wishlist_id: str = Field(primary_key=True)


class MediaShareLink(SQLModel, table=True):
    token: str = Field(primary_key=True)
    item_id: int = Field(unique=True, index=True)


class PriceJob(SQLModel, table=True):
    item_id: int = Field(primary_key=True)
    status: str = "queued"
    message: Optional[str] = None


class WishlistMediaTransfer(SQLModel):
    wishlistId: str = Field(min_length=1)
    wishlistKind: Literal["games", "music"]
    item: MediaItem


class WishlistConsoleTransfer(SQLModel):
    wishlistId: str = Field(min_length=1)
    item: dict


class AdminLoginRequest(SQLModel):
    password: str


class LaunchboxGameDataRequest(SQLModel):
    title: str
    platform: str
    item_id: Optional[int] = None
    launchbox_url: Optional[str] = None


class LaunchboxGameArtOptionsRequest(SQLModel):
    title: str
    platform: str
    art_type: str


class LaunchboxSearchRequest(SQLModel):
    title: str
    platform: Optional[str] = None


class DeezerMusicDataRequest(SQLModel):
    title: str
    artist: str
    album_id: Optional[int] = None
    notes: Optional[str] = None


class DeezerSearchRequest(SQLModel):
    title: str
    artist: Optional[str] = None


class MusicReleaseSearchRequest(SQLModel):
    title: str = Field(min_length=1)
    artist: str = Field(min_length=1)
    source: Literal["musicbrainz", "discogs"] = "musicbrainz"
    page: int = Field(default=1, ge=1, le=100)


class MusicReleaseRequest(SQLModel):
    release_id: str = Field(min_length=1)
    source: Literal["musicbrainz", "discogs"] = "musicbrainz"


class PriceChartingPriceDataRequest(SQLModel):
    title: str
    platform: str
    product_url: Optional[str] = None


class DiscogsPriceDataRequest(SQLModel):
    title: str
    artist: str
    notes: Optional[str] = None
    release_id: Optional[int] = None


class DiscogsMusicArtOptionsRequest(SQLModel):
    title: str
    artist: str


class FetchToolItemRequest(SQLModel):
    mode: str = "all"  # art | details | all
    force: bool = False
    album_id: Optional[int] = None  # explicit Deezer album selection for music fetch-tool resolution


class MusicFetchPreviewRequest(FetchToolItemRequest):
    title: str
    artist: str
    notes: Optional[str] = None
    genre: Optional[str] = None
    cover_image: Optional[str] = None
    release_date: Optional[str] = None
    year_released: Optional[int] = None


class BulkGamesRequest(SQLModel):
    items: List[str]
    platform: Optional[str] = None


class BulkMusicRequest(SQLModel):
    items: List[str]


class SystemLogoDataRequest(SQLModel):
    name: str

engine = create_engine(f"sqlite:///{DATABASE_PATH}", echo=False, connect_args={"check_same_thread": False})

def create_db_and_tables() -> None:
    SQLModel.metadata.create_all(engine)


def ensure_release_date_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        has_release_date = any(column[1] == "release_date" for column in columns)
        if not has_release_date:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN release_date VARCHAR"))


def ensure_rating_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        has_rating = any(column[1] == "rating" for column in columns)
        if not has_rating:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN rating VARCHAR"))
            connection.execute(text("UPDATE mediaitem SET rating = 'RP' WHERE category = 'Games' AND (rating IS NULL OR rating = '')"))


def ensure_genres_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        has_genres = any(column[1] == "genres" for column in columns)
        if not has_genres:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN genres VARCHAR"))
        connection.execute(
            text(
                "UPDATE mediaitem SET genres = genre WHERE (genres IS NULL OR genres = '') AND genre IS NOT NULL AND genre != ''"
            )
        )


def ensure_cooperative_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        has_cooperative = any(column[1] == "cooperative" for column in columns)
        if not has_cooperative:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN cooperative VARCHAR"))


def ensure_disc_image_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        has_disc_image = any(column[1] == "disc_image" for column in columns)
        if not has_disc_image:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN disc_image VARCHAR"))


def ensure_spine_image_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        has_spine_image = any(column[1] == "spine_image" for column in columns)
        if not has_spine_image:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN spine_image VARCHAR"))


def ensure_star_rating_columns() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        column_names = {column[1] for column in columns}
        if "star_rating" not in column_names:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN star_rating INTEGER"))
        if "gameplay_rating" not in column_names:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN gameplay_rating INTEGER"))
        if "plot_rating" not in column_names:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN plot_rating INTEGER"))


def ensure_price_columns() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        column_names = {column[1] for column in columns}
        if "price_data_json" not in column_names:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN price_data_json VARCHAR"))
        if "price_last_fetched_at" not in column_names:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN price_last_fetched_at VARCHAR"))


def ensure_wishlist_game_metadata_columns() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(wishlistgame)")).fetchall()
        column_names = {column[1] for column in columns}
        if "format" not in column_names:
            connection.execute(text("ALTER TABLE wishlistgame ADD COLUMN format VARCHAR"))
        if "region" not in column_names:
            connection.execute(text("ALTER TABLE wishlistgame ADD COLUMN region VARCHAR"))


def ensure_system_case_type_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(gamesystem)")).fetchall()
        has_case_type = any(column[1] == "case_type" for column in columns)
        if not has_case_type:
            connection.execute(text("ALTER TABLE gamesystem ADD COLUMN case_type VARCHAR DEFAULT 'disc'"))
            connection.execute(text("UPDATE gamesystem SET case_type = 'cartridge' WHERE system_id IN ('3ds', 'nds')"))


def ensure_system_appearance_preset_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(gamesystem)")).fetchall()
        has_appearance_preset = any(column[1] == "appearance_preset" for column in columns)
        if not has_appearance_preset:
            connection.execute(text("ALTER TABLE gamesystem ADD COLUMN appearance_preset VARCHAR"))
            connection.execute(text(
                "UPDATE gamesystem SET appearance_preset = system_id "
                "WHERE system_id IN ('3ds', 'nds', 'ps2', 'ps3', 'ps4', 'wii', 'xbox', 'xbox360')"
            ))


def ensure_system_is_cartridge_inferred_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(gamesystem)")).fetchall()
        has_is_cartridge_inferred = any(column[1] == "is_cartridge_inferred" for column in columns)
        if not has_is_cartridge_inferred:
            connection.execute(text("ALTER TABLE gamesystem ADD COLUMN is_cartridge_inferred BOOLEAN DEFAULT 0"))
            connection.execute(text("UPDATE gamesystem SET is_cartridge_inferred = 0 WHERE is_cartridge_inferred IS NULL"))


def ensure_system_display_order_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(gamesystem)")).fetchall()
        has_display_order = any(column[1] == "display_order" for column in columns)
        if not has_display_order:
            connection.execute(text("ALTER TABLE gamesystem ADD COLUMN display_order INTEGER DEFAULT 0"))
            # Set display_order alphabetically by name for existing systems
            systems = connection.execute(text("SELECT id, name FROM gamesystem ORDER BY name ASC")).fetchall()
            for order, (system_id, _) in enumerate(systems):
                connection.execute(text("UPDATE gamesystem SET display_order = :order WHERE id = :id"), {"order": order, "id": system_id})


def ensure_synced_wishlist_table() -> None:
    with engine.begin() as connection:
        SyncedWishlistEntry.__table__.create(connection, checkfirst=True)


def ensure_media_share_link_table() -> None:
    with engine.begin() as connection:
        MediaShareLink.__table__.create(connection, checkfirst=True)


def ensure_owned_edition_column() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(mediaitem)")).fetchall()
        if "owned_edition" not in {column[1] for column in columns}:
            connection.execute(text("ALTER TABLE mediaitem ADD COLUMN owned_edition VARCHAR"))


def ensure_price_history_schema() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        columns = connection.execute(text("PRAGMA table_info(wishlistgame)")).fetchall()
        if "owned_edition" not in {column[1] for column in columns}:
            connection.execute(text("ALTER TABLE wishlistgame ADD COLUMN owned_edition VARCHAR"))
        PriceHistory.__table__.create(connection, checkfirst=True)


def ensure_value_snapshot_schema() -> None:
    with engine.begin() as connection:
        connection.execute(text("BEGIN IMMEDIATE"))
        CollectionValueSnapshot.__table__.create(connection, checkfirst=True)


_migration_lock = threading.Lock()


def schema_migrations() -> tuple:
    return (
        (1, ensure_release_date_column),
        (2, ensure_rating_column),
        (3, ensure_genres_column),
        (4, ensure_cooperative_column),
        (5, ensure_disc_image_column),
        (6, ensure_spine_image_column),
        (7, ensure_star_rating_columns),
        (8, ensure_price_columns),
        (9, ensure_wishlist_game_metadata_columns),
        (10, ensure_system_case_type_column),
        (11, ensure_system_appearance_preset_column),
        (12, ensure_system_is_cartridge_inferred_column),
        (13, ensure_system_display_order_column),
        (14, ensure_synced_wishlist_table),
        (15, ensure_media_share_link_table),
        (16, ensure_owned_edition_column),
        (17, ensure_price_history_schema),
        (18, ensure_value_snapshot_schema),
    )


def check_schema_compatibility() -> None:
    with engine.connect() as connection:
        exists = connection.execute(text(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migration'"
        )).first()
        if exists:
            applied = {row[0] for row in connection.execute(text("SELECT version FROM schema_migration"))}
            if applied - {version for version, _ in schema_migrations()}:
                raise RuntimeError("The database was migrated by a newer application version.")


def run_schema_migrations() -> None:
    migrations = schema_migrations()
    with _migration_lock:
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE TABLE IF NOT EXISTS schema_migration (version INTEGER PRIMARY KEY)"
            ))
            applied = {row[0] for row in connection.execute(text("SELECT version FROM schema_migration"))}
        if applied - {version for version, _ in migrations}:
            raise RuntimeError("The database was migrated by a newer application version.")
        for version, migrate in migrations:
            if version in applied:
                continue
            migrate()
            with engine.begin() as connection:
                connection.execute(
                    text("INSERT INTO schema_migration (version) VALUES (:version)"), {"version": version}
                )


def normalize_game_title(title: str) -> str:
    normalized = re.sub(r"\s+", " ", title.strip())
    if not normalized:
        return normalized

    def capitalize_token(token: str) -> str:
        segments = re.split(r"([:-])", token)
        normalized_segments = []
        for segment in segments:
            if segment in {":", "-"}:
                normalized_segments.append(segment)
                continue
            if not segment:
                continue
            normalized_segments.append(segment[:1].upper() + segment[1:].lower())
        return "".join(normalized_segments)

    normalized = " ".join(capitalize_token(token) for token in normalized.split(" "))
    roman_numerals = {
        "Ii": "II",
        "Iii": "III",
        "Iv": "IV",
        "Vi": "VI",
        "Vii": "VII",
        "Viii": "VIII",
        "Ix": "IX",
        "Xi": "XI",
        "Xii": "XII",
        "Xiii": "XIII",
        "Xiv": "XIV",
        "Xv": "XV",
    }
    for source, target in roman_numerals.items():
        normalized = re.sub(rf"\b{source}\b", target, normalized)
    return normalized


def normalize_launchbox_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


CARTRIDGE_PRESET_ALIASES: Dict[str, str] = {
    # Nintendo handhelds
    "nds": "nds",
    "nintendods": "nds",
    "ds": "nds",
    "3ds": "3ds",
    "nintendo3ds": "3ds",
    "newnintendo3ds": "3ds",
    "gb": "gb",
    "gameboy": "gb",
    "gameboycolor": "gb",
    "gbc": "gb",
    "gameboyadvance": "gba",
    "gameboyadvancesp": "gba",
    "gba": "gba",
    "gbasp": "gba",
    "nintendoswitch": "switch",
    "switch": "switch",
    "nintendoswitchlite": "switch",
    "switchlite": "switch",
    "nintendoswitcholed": "switch",
    "switcholed": "switch",
    "nintendo64": "n64",
    "n64": "n64",
    "nes": "nes",
    "nintendoentertainmentsystem": "nes",
    "snes": "snes",
    "supernintendo": "snes",
    "supernintendoentertainmentsystem": "snes",
    "virtualboy": "virtualboy",
    # Sega cartridge systems
    "genesis": "genesis",
    "segagenesis": "genesis",
    "megadrive": "genesis",
    "segamegadrive": "genesis",
    "segamastersystem": "mastersystem",
    "mastersystem": "mastersystem",
    "sg1000": "sg1000",
    "gamegear": "gamegear",
    "segagamegear": "gamegear",
    # Atari cartridge systems
    "atari2600": "atari2600",
    "atari5200": "atari5200",
    "atari7800": "atari7800",
    "atarilynx": "atarilynx",
    "lynx": "atarilynx",
    "jaguar": "jaguar",
    "atarijaguar": "jaguar",
    # Other common cartridge systems
    "intellivision": "intellivision",
    "colecovision": "colecovision",
    "neogeo": "neogeo",
    "neogeoaes": "neogeo",
    "neogeopocket": "neogeopocket",
    "neogeopocketcolor": "neogeopocket",
    "turbografx16": "turbografx16",
    "pcengine": "turbografx16",
    "wonderswan": "wonderswan",
    "wonderswancolor": "wonderswan",
    "vectrex": "vectrex",
    "psvita": "psvita",
    "playstationvita": "psvita",
}


DISC_PRESET_ALIASES: Dict[str, str] = {
    # Sony
    "ps1": "ps1",
    "playstation": "ps1",
    "playstation1": "ps1",
    "psx": "ps1",
    "ps2": "ps2",
    "playstation2": "ps2",
    "ps3": "ps3",
    "playstation3": "ps3",
    "ps4": "ps4",
    "playstation4": "ps4",
    "ps5": "ps5",
    "playstation5": "ps5",
    "psp": "psp",
    "playstationportable": "psp",
    # Nintendo optical systems
    "gc": "gamecube",
    "gamecube": "gamecube",
    "wii": "wii",
    "wiiu": "wiiu",
    # Microsoft
    "xbox": "xbox",
    "xbox360": "xbox360",
    "xboxone": "xboxone",
    "xboxseries": "xboxseries",
    "xboxseriess": "xboxseries",
    "xboxseriesx": "xboxseries",
    # Sega optical systems
    "dreamcast": "dreamcast",
    "segacd": "segacd",
    "sega32xcd": "segacd",
    "saturn": "saturn",
    # Other optical systems
    "pcfx": "pcfx",
    "3do": "3do",
    "amiga32cd": "amiga32cd",
    "atarijaguarcd": "jaguarcd",
}


def infer_system_appearance(system_id: str, name: str) -> Tuple[str, str, bool]:
    key = normalize_launchbox_key(system_id or name)
    name_key = normalize_launchbox_key(name)
    token_source = " ".join(part for part in [system_id or "", name or ""] if part)
    tokens = set(title_tokens(token_source))

    def alias_matches(alias: str) -> bool:
        if alias == key or alias == name_key or alias in tokens:
            return True
        return False

    for alias, preset in sorted(CARTRIDGE_PRESET_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if alias_matches(alias):
            return ("cartridge", preset, True)

    for alias, preset in sorted(DISC_PRESET_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if alias_matches(alias):
            return ("disc", preset, False)

    return ("disc", "generic-disc", False)


def normalize_title_for_match(value: str) -> str:
    # Normalize accents and punctuation so inputs like "Pokemon" still match "Pokemon".
    ascii_text = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")
    lowered = ascii_text.lower().replace("&", " and ")
    lowered = re.sub(r"[^a-z0-9]+", " ", lowered)
    lowered = re.sub(r"\s+", " ", lowered).strip()
    return lowered


def metadata_lookup_title(title: str) -> str:
    # Physical-copy labels are not part of the provider's game or album title.
    title = re.sub(
        r"\s*\[(?=[^\]]*(?:disc only|steelbook|steelcase|edition|anniversary|signed|vinyl|limited|colored|coloured|pressing|box set|deluxe))[^\]]+\]\s*$",
        "", title, flags=re.IGNORECASE,
    )
    title = re.sub(
        r"\s+(?:GOTY Edition|\d+(?:st|nd|rd|th)\s+Anniversary(?:\s+Deluxe)?(?:\s+Edition)?(?:\s+Box Set)?)$",
        "", title, flags=re.IGNORECASE,
    )
    return title.strip()


def title_tokens(value: str) -> List[str]:
    return [token for token in normalize_title_for_match(value).split(" ") if token]


def normalize_esrb_rating(rating_str: Optional[str]) -> str:
    s = (rating_str or "").upper().strip()
    if "E10" in s or "EVERYONE 10" in s:
        return "E10+"
    if s.startswith("AO") or "ADULTS ONLY" in s:
        return "AO"
    if s.startswith("M") or "MATURE" in s:
        return "M"
    if s.startswith("T") or "TEEN" in s:
        return "T"
    if s.startswith("E") or "EVERYONE" in s:
        return "E"
    return "RP"


def parse_launchbox_date(date_str: Optional[str]) -> Optional[str]:
    """Convert 'January 31, 1997' → '1997-01-31'."""
    if not date_str:
        return None
    import datetime as dt
    cleaned = date_str.strip()
    cleaned = re.sub(r"\b(\d{1,2})(st|nd|rd|th)\b", r"\1", cleaned, flags=re.IGNORECASE)

    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %Y", "%b %Y", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            parsed = dt.datetime.strptime(cleaned, fmt)
            if fmt in ("%B %Y", "%b %Y"):
                return f"{parsed.year}-{parsed.month:02d}-01"
            return parsed.strftime("%Y-%m-%d")
        except ValueError:
            pass
    year_m = re.search(r"\b(19|20)\d{2}\b", cleaned)
    if year_m:
        return f"{year_m.group(0)}-01-01"
    return None


def parse_optional_int(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def normalize_release_date(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    value = value.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        return value
    if re.match(r"^\d{4}-\d{2}$", value):
        return f"{value}-01"
    if re.match(r"^\d{4}-\d{2}-\d{2}[Tt ]", value):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            pass
    return parse_launchbox_date(value)


def fetch_wikidata_game_data(title: str, platform: str) -> Optional[dict]:
    """Fetch minimal keyless metadata from Wikidata as a LaunchBox-down fallback."""

    search_response = requests.get(
        "https://www.wikidata.org/w/api.php",
        params={
            "action": "wbsearchentities",
            "format": "json",
            "language": "en",
            "type": "item",
            "search": title,
            "limit": 5,
        },
        timeout=20,
        headers={"User-Agent": "PS2MediaLibrary/1.0"},
    )
    search_response.raise_for_status()
    candidates = search_response.json().get("search", [])
    if not candidates:
        return None

    title_key = normalize_title_for_match(title)
    platform_key = normalize_title_for_match(platform)
    best_candidate = None
    best_score = -1

    for candidate in candidates:
        label = candidate.get("label", "")
        description = candidate.get("description", "") or ""
        candidate_score = 0

        if normalize_title_for_match(label) == title_key:
            candidate_score += 120
        elif title_key and title_key in normalize_title_for_match(label):
            candidate_score += 80

        if "video game" in description.lower() or "videogame" in description.lower():
            candidate_score += 35

        if platform_key and platform_key in normalize_title_for_match(description):
            candidate_score += 20

        if candidate_score > best_score:
            best_score = candidate_score
            best_candidate = candidate

    if not best_candidate or best_score < 60:
        return None

    entity_id = best_candidate.get("id")
    if not entity_id:
        return None

    entity_response = requests.get(
        "https://www.wikidata.org/w/api.php",
        params={
            "action": "wbgetentities",
            "format": "json",
            "ids": entity_id,
            "languages": "en",
            "props": "labels|descriptions|claims",
        },
        timeout=20,
        headers={"User-Agent": "PS2MediaLibrary/1.0"},
    )
    entity_response.raise_for_status()
    entity = (entity_response.json().get("entities") or {}).get(entity_id) or {}
    claims = entity.get("claims") or {}

    def claim_time(prop: str) -> Optional[str]:
        claim_entries = claims.get(prop) or []
        for claim in claim_entries:
            datavalue = (((claim.get("mainsnak") or {}).get("datavalue")) or {})
            value = datavalue.get("value") or {}
            time_value = value.get("time")
            if isinstance(time_value, str):
                normalized = time_value.lstrip("+")
                if len(normalized) >= 10:
                    return normalized[:10]
        return None

    release_date = claim_time("P577")
    year_released = parse_optional_int(release_date[:4] if release_date else None)
    description = ((entity.get("descriptions") or {}).get("en") or {}).get("value")

    return {
        "title": ((entity.get("labels") or {}).get("en") or {}).get("value") or best_candidate.get("label") or title,
        "platform": platform,
        "release_date": release_date,
        "year_released": year_released,
        "rating": None,
        "players": None,
        "cooperative": None,
        "publishers": [],
        "gameGenres": [],
        "notes": description,
        "coverImage": None,
        "spineImage": None,
        "discImage": None,
        "data_source": "wikidata",
        "is_partial_fallback": True,
        "completeness": {
            "metadata": True,
            "cover": False,
            "disc": False,
            "spine": False,
            "cart": False,
        },
    }


def launchbox_detail_payload(title: str, platform: str, launchbox_url: Optional[str] = None) -> dict:
    if launchbox_url:
        return fetch_launchbox_game_data_from_url(launchbox_url, platform, title)

    errors: List[str] = []

    try:
        return fetch_launchbox_game_data(title, platform)
    except HTTPException as exc:
        if exc.status_code == 409:
            raise
        logger.warning("LaunchBox lookup failed with HTTP %s", exc.status_code)
        errors.append(str(exc.detail))
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        logger.warning("LaunchBox request failed with HTTP %s", status or "unknown")
        errors.append(f"LaunchBox returned HTTP {status}." if status else "LaunchBox returned an HTTP error.")
    except requests.RequestException as exc:
        logger.warning("LaunchBox request failed: %s", type(exc).__name__)
        errors.append(f"LaunchBox request failed ({type(exc).__name__}).")

    metadata_match = find_launchbox_metadata_match(title, platform)
    if metadata_match:
        metadata_match["title"] = metadata_match.get("title") or title
        metadata_match["platform"] = metadata_match.get("platform") or platform
        metadata_match["coverImage"] = None
        metadata_match["spineImage"] = None
        metadata_match["discImage"] = None
        metadata_match["metadata_source"] = metadata_match.get("metadata_source") or "launchbox-metadata-zip"
        return metadata_match

    if errors:
        raise HTTPException(status_code=502, detail=f"LaunchBox detail lookup failed: {errors[-1]}")
    raise HTTPException(status_code=502, detail="LaunchBox detail lookup failed.")


def apply_cover_priority(title: str, platform: str, payload: dict) -> dict:
    launchbox_cover = payload.get("coverImage")
    selected_cover, selected_source = resolve_cover_image_with_priority(title, platform, launchbox_cover)
    payload["coverImage"] = selected_cover
    payload["cover_source"] = selected_source
    return payload


def fill_missing_primary_art(payload: dict) -> dict:
    # Disc/cart and spine artwork should only be set from explicit matches.
    # Do not infer them from cover art.
    return payload


def launchbox_completeness_from_payload(payload: dict, platform: str) -> dict:
    is_cartridge_platform = is_cartridge_platform_name(platform)
    has_disc = bool(payload.get("discImage"))
    has_cart = has_disc if is_cartridge_platform else False
    return {
        "metadata": True,
        "cover": bool(payload.get("coverImage")),
        "disc": has_disc,
        "spine": bool(payload.get("spineImage")),
        "cart": has_cart,
    }


def launchbox_unavailable_resources(completeness: Optional[dict], platform: str) -> List[str]:
    if not isinstance(completeness, dict):
        return []

    missing: List[str] = []
    if not bool(completeness.get("cover")):
        missing.append("cover")

    is_cartridge_platform = is_cartridge_platform_name(platform)
    if is_cartridge_platform:
        if not (bool(completeness.get("cart")) or bool(completeness.get("disc"))):
            missing.append("cart")
    elif not bool(completeness.get("disc")):
        missing.append("disc")

    if not bool(completeness.get("spine")):
        missing.append("spine")
    return missing


def launchbox_unavailable_status_message(resources: List[str], platform: str) -> str:
    if not resources:
        return ""
    labels: List[str] = []
    for resource in resources:
        if resource == "cover":
            labels.append("Box Art")
        elif resource == "disc":
            labels.append("Disc Art")
        elif resource == "cart":
            labels.append("Cart Art")
        elif resource == "spine":
            labels.append("Spine Art")

    if not labels:
        return ""
    return (
        "LaunchBox did not have "
        + ", ".join(labels)
        + f" for {platform}. Any missing fields were left unchanged."
    )


def fetch_game_data_with_fallback(title: str, platform: str) -> dict:
    try:
        payload = launchbox_detail_payload(title, platform)
        lb_completeness = launchbox_completeness_from_payload(payload, platform)
        payload["launchbox_completeness"] = lb_completeness
        payload = apply_cover_priority(title, platform, payload)
        payload = fill_missing_primary_art(payload)
        payload["data_source"] = "launchbox"
        payload["is_partial_fallback"] = False
        payload["completeness"] = {
            "metadata": True,
            "cover": bool(payload.get("coverImage")),
            "disc": bool(payload.get("discImage")),
            "spine": bool(payload.get("spineImage")),
            "cart": False,
        }
        unavailable_resources = launchbox_unavailable_resources(lb_completeness, platform)
        payload["launchbox_unavailable_resources"] = unavailable_resources
        payload["launchbox_status"] = launchbox_unavailable_status_message(unavailable_resources, platform)
        return payload
    except (HTTPException, requests.RequestException) as exc:
        if isinstance(exc, HTTPException) and exc.status_code == 409:
            raise
        igdb_payload = fetch_igdb_game_data(title, platform)
        if igdb_payload:
            igdb_payload = apply_cover_priority(title, platform, igdb_payload)
            igdb_payload = fill_missing_primary_art(igdb_payload)
            igdb_payload["launchbox_completeness"] = {
                "metadata": False,
                "cover": False,
                "disc": False,
                "spine": False,
                "cart": False,
            }
            igdb_payload["launchbox_unavailable_resources"] = []
            igdb_payload["launchbox_status"] = ""
            return igdb_payload

        if ENABLE_KEYLESS_METADATA_FALLBACK:
            try:
                metadata_payload = fetch_wikidata_game_data(title, platform)
                if metadata_payload:
                    metadata_payload = apply_cover_priority(title, platform, metadata_payload)
                    metadata_payload = fill_missing_primary_art(metadata_payload)
                    metadata_payload["launchbox_completeness"] = {
                        "metadata": False,
                        "cover": False,
                        "disc": False,
                        "spine": False,
                        "cart": False,
                    }
                    metadata_payload["launchbox_unavailable_resources"] = []
                    metadata_payload["launchbox_status"] = ""
                    return metadata_payload
            except Exception:
                pass

        primary_error = str(exc.detail) if isinstance(exc, HTTPException) else f"Request failed ({type(exc).__name__})."
        raise HTTPException(
            status_code=502,
            detail=(
                f"Could not fetch game data. {primary_error} "
                "No approved fallback source (IGDB/Wikidata) returned a match."
            ),
        ) from exc


def fetch_game_art_options_with_fallback(title: str, platform: str, art_type: str) -> dict:
    if art_type not in {"cover", "disc", "spine", "cart"}:
        raise HTTPException(status_code=400, detail="Invalid art_type. Use cover, disc, spine, or cart.")

    def append_unique(target: List[str], entries: List[str]) -> int:
        added = 0
        for entry in entries:
            if isinstance(entry, str) and entry and entry not in target:
                target.append(entry)
                added += 1
        return added

    options: List[str] = []
    source_counts: Dict[str, int] = {}
    status_notes: List[str] = []

    try:
        launchbox_payload = fetch_launchbox_game_art_options(title, platform, art_type)
        launchbox_list = launchbox_payload.get("options", []) if isinstance(launchbox_payload, dict) else []
        source_counts["launchbox"] = append_unique(options, launchbox_list)
    except Exception:
        source_counts["launchbox"] = 0
        status_notes.append(f"LaunchBox has no {art_type} art for this match.")

    if art_type == "cover":
        source_counts["igdb"] = append_unique(options, fetch_igdb_cover_options(title, platform, limit=8))

        libretro_cover = fetch_libretro_cover_image(title, platform)
        source_counts["libretro"] = append_unique(options, [libretro_cover] if libretro_cover else [])

    if ENABLE_MOBYGAMES_SCRAPE_FALLBACK:
        try:
            moby_payload = fetch_mobygames_game_art_options(title, platform, art_type)
            moby_list = moby_payload.get("options", []) if isinstance(moby_payload, dict) else []
            source_counts["mobygames"] = append_unique(options, moby_list)
        except Exception:
            source_counts["mobygames"] = 0
    else:
        source_counts["mobygames"] = 0

    if not options:
        status_notes.append("No approved fallback source returned images for this category.")

    is_cartridge_platform = is_cartridge_platform_name(platform)
    if art_type == "cover":
        art_label = "Box Art"
    elif art_type == "spine":
        art_label = "Spine Art"
    elif art_type == "cart" or (art_type == "disc" and is_cartridge_platform):
        art_label = "Cart Art"
    else:
        art_label = "Disc Art"

    status_message = ""
    if status_notes:
        status_message = f"{art_label} status: " + " ".join(status_notes)

    return {
        "title": title,
        "platform": platform,
        "artType": art_type,
        "options": options,
        "data_source": "launchbox-with-fallbacks",
        "source_breakdown": source_counts,
        "status_message": status_message,
    }


def apply_fetched_game_data_to_item(item: MediaItem, fetched: dict) -> None:
    source = (fetched.get("data_source") or "").lower()
    is_launchbox_source = source == "launchbox"

    item.cover_image = fetched.get("coverImage") or item.cover_image
    item.spine_image = fetched.get("spineImage") or item.spine_image
    item.disc_image = fetched.get("discImage") or item.disc_image

    incoming_release_date = normalize_release_date(fetched.get("release_date"))
    incoming_year_released = fetched.get("year_released")
    incoming_rating = normalize_esrb_rating(fetched.get("rating"))
    incoming_cooperative = fetched.get("cooperative")

    if is_launchbox_source:
        item.release_date = incoming_release_date or item.release_date
        item.year_released = incoming_year_released or item.year_released
        item.rating = incoming_rating or item.rating
        item.cooperative = incoming_cooperative or item.cooperative
    else:
        item.release_date = item.release_date or incoming_release_date
        item.year_released = item.year_released or incoming_year_released
        item.rating = item.rating or incoming_rating
        item.cooperative = item.cooperative or incoming_cooperative

    if fetched.get("notes") and (is_launchbox_source or not item.notes):
        item.notes = fetched.get("notes")

    publishers = [entry.strip() for entry in fetched.get("publishers", []) if isinstance(entry, str) and entry.strip()]
    game_genres = [entry.strip() for entry in fetched.get("gameGenres", []) if isinstance(entry, str) and entry.strip()]

    if publishers and (is_launchbox_source or not (item.publisher or "").strip()):
        item.publisher = ", ".join(publishers)
    if game_genres and (is_launchbox_source or not (item.genres or item.genre or "").strip()):
        item.genres = ", ".join(game_genres)
        item.genre = game_genres[0]

    players_int = parse_optional_int(fetched.get("players"))
    if players_int is not None:
        item.players = players_int


def is_blank_text(value: Optional[str]) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def set_optional_text(current_value: Optional[str], incoming_value: Optional[str], force: bool) -> Tuple[Optional[str], bool]:
    if not isinstance(incoming_value, str) or not incoming_value.strip():
        return current_value, False
    if force or is_blank_text(current_value):
        next_value = incoming_value.strip()
        return next_value, next_value != (current_value or "").strip()
    return current_value, False


def set_optional_int(current_value: Optional[int], incoming_value: Optional[int], force: bool) -> Tuple[Optional[int], bool]:
    if incoming_value is None:
        return current_value, False
    if force or current_value is None:
        return incoming_value, incoming_value != current_value
    return current_value, False


def process_fetch_tool_game_item(item: MediaItem, mode: str, force: bool) -> dict:
    if item.category != "Games":
        raise HTTPException(status_code=400, detail="Item is not a game")
    if not item.platform:
        raise HTTPException(status_code=400, detail="Game item must have a platform")

    fetched = fetch_game_data_with_fallback(item.title, item.platform)
    changed = False

    if mode in {"art", "all"}:
        for field_name, payload_key in (("cover_image", "coverImage"), ("disc_image", "discImage"), ("spine_image", "spineImage")):
            incoming = fetched.get(payload_key)
            if isinstance(incoming, str) and incoming.strip() and (force or is_blank_text(getattr(item, field_name))):
                if getattr(item, field_name) != incoming:
                    setattr(item, field_name, incoming)
                    changed = True

    if mode in {"details", "all"}:
        publishers = [entry.strip() for entry in fetched.get("publishers", []) if isinstance(entry, str) and entry.strip()]
        game_genres = [entry.strip() for entry in fetched.get("gameGenres", []) if isinstance(entry, str) and entry.strip()]

        item.notes, did_change = set_optional_text(item.notes, fetched.get("notes"), force)
        changed = changed or did_change

        item.publisher, did_change = set_optional_text(item.publisher, ", ".join(publishers) if publishers else None, force)
        changed = changed or did_change

        if game_genres:
            next_genres = ", ".join(game_genres)
            if force or is_blank_text(item.genres):
                if item.genres != next_genres:
                    item.genres = next_genres
                    changed = True
            if force or is_blank_text(item.genre):
                if item.genre != game_genres[0]:
                    item.genre = game_genres[0]
                    changed = True

        incoming_release_date = normalize_release_date(fetched.get("release_date"))
        item.release_date, did_change = set_optional_text(item.release_date, incoming_release_date, force)
        changed = changed or did_change

        incoming_year = parse_optional_int(fetched.get("year_released"))
        item.year_released, did_change = set_optional_int(item.year_released, incoming_year, force)
        changed = changed or did_change

        incoming_rating = normalize_esrb_rating(fetched.get("rating"))
        item.rating, did_change = set_optional_text(item.rating, incoming_rating, force)
        changed = changed or did_change

        item.cooperative, did_change = set_optional_text(item.cooperative, fetched.get("cooperative"), force)
        changed = changed or did_change

        incoming_players = parse_optional_int(fetched.get("players"))
        item.players, did_change = set_optional_int(item.players, incoming_players, force)
        changed = changed or did_change

    return {
        "id": item.id,
        "title": item.title,
        "category": item.category,
        "mode": mode,
        "changed": changed,
        "data_source": fetched.get("data_source", "launchbox"),
        "status_note": fetched.get("launchbox_status", ""),
    }


def selected_music_release(notes: Optional[str]) -> Optional[Tuple[str, str]]:
    releases = {release.lower() for release in re.findall(
        r"(?im)^\s*Release:\s*https://(musicbrainz\.org/release/[0-9a-f-]{36}|www\.discogs\.com/release/[1-9]\d*)\s*$",
        notes or "",
    )}
    if len(releases) > 1:
        raise HTTPException(status_code=409, detail="Multiple selected release links are recorded. Review the item's Overview and keep only the correct pressing before fetching.")
    if not releases:
        return None
    host_path = releases.pop()
    return ("musicbrainz" if host_path.startswith("musicbrainz.org/") else "discogs", host_path.rsplit("/", 1)[-1])


def process_fetch_tool_music_item(item: MediaItem, mode: str, force: bool, album_id: Optional[int] = None) -> dict:
    if item.category != "Music":
        raise HTTPException(status_code=400, detail="Item is not music")
    if not item.artist or not item.artist.strip():
        raise HTTPException(status_code=400, detail="Music item must have an artist")

    selected = selected_music_release(item.notes)
    if selected:
        if album_id is not None:
            raise HTTPException(status_code=409, detail="This item has a selected physical pressing. Review its release link before choosing digital-release data.")
        fetched = fetch_release(selected[1], selected[0], pricing_get)
        images = fetched.get("images") or []
        fetched["coverImage"] = images[0] if images else None
        fetched["release_date"] = normalize_release_date(fetched.get("release_date"))
        fetched["year_released"] = parse_optional_int((fetched.get("release_date") or "")[:4])
        source = selected[0]
    else:
        fetched = fetch_music_album_data(item.title, item.artist, deezer_album_id=album_id)
        source = "deezer"
        if metadata_lookup_title(item.title) != item.title:
            fetched["coverImage"] = None
            fetched["release_date"] = None
            fetched["year_released"] = None
            fetched["status_note"] = (
                "This title identifies a physical edition, but no pressing is selected. "
                "Digital-release artwork and dates were not applied; select the exact vinyl pressing in the editor."
            )
    changed = False

    if mode in {"art", "all"}:
        incoming_cover = fetched.get("coverImage")
        if isinstance(incoming_cover, str) and incoming_cover.strip() and (force or is_blank_text(item.cover_image)):
            if item.cover_image != incoming_cover:
                item.cover_image = incoming_cover
                changed = True

    if mode in {"details", "all"}:
        genre_value = fetched.get("genre")
        incoming_genres = [value.strip() for value in genre_value.split(",") if value.strip()] if isinstance(genre_value, str) else []
        can_update_genres = force or is_blank_text(item.genre)
        item.genre, did_change = set_optional_text(item.genre, incoming_genres[0] if incoming_genres else None, force)
        changed = changed or did_change
        if incoming_genres and can_update_genres:
            item.genres, did_change = set_optional_text(item.genres, ", ".join(incoming_genres), True)
            changed = changed or did_change

        item.notes, did_change = set_optional_text(item.notes, fetched.get("notes"), False)
        changed = changed or did_change

        incoming_release_date = normalize_release_date(fetched.get("release_date"))
        item.release_date, did_change = set_optional_text(item.release_date, incoming_release_date, force)
        changed = changed or did_change

        incoming_year = parse_optional_int(fetched.get("year_released"))
        item.year_released, did_change = set_optional_int(item.year_released, incoming_year, force)
        changed = changed or did_change

    return {
        "id": item.id,
        "title": item.title,
        "category": item.category,
        "mode": mode,
        "changed": changed,
        "data_source": source,
        "status_note": fetched.get("status_note", ""),
    }


def score_music_match(item: dict, artist: str, album: str) -> int:
    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9\s]", "", s.lower()).strip()

    ia = norm(item.get("artist", {}).get("name", "") if isinstance(item.get("artist"), dict) else item.get("artist", ""))
    iab = norm(item.get("title", ""))
    na, nab = norm(artist), norm(album)
    score = 0
    if na == ia:
        score += 100
    elif na in ia:
        score += 50
    if nab == iab:
        score += 100
    elif nab in iab:
        score += 40
    elif iab in nab:
        score += 20
    return score


def search_deezer_albums(album: str, artist: str) -> List[dict]:
    """Return the raw Deezer album search result list (up to 25 entries)."""
    lookup_album = metadata_lookup_title(album)
    url = f"https://api.deezer.com/search/album?q={quote(artist + ' ' + lookup_album)}&limit=25"
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise HTTPException(status_code=502, detail=f"Deezer search failed: {payload['error'].get('message', 'Provider error')}")
    items = payload.get("data", [])
    return items if isinstance(items, list) else []


def _deezer_candidate_is_exact(entry: dict, artist: str, album: str) -> bool:
    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9\s]", "", (s or "").lower()).strip()

    entry_artist = entry.get("artist")
    entry_artist_name = entry_artist.get("name", "") if isinstance(entry_artist, dict) else str(entry_artist or "")
    return norm(entry_artist_name) == norm(artist) and norm(entry.get("title", "")) == norm(album)


def choose_deezer_candidate(candidates: List[dict], artist: str, album: str) -> dict:
    """Select the best matching Deezer album search result.

    Mirrors `choose_launchbox_candidate`'s confidence/ambiguity contract, scaled to
    `score_music_match`'s 0-200 range: raises 404 if no candidate is a meaningful
    match, and 409 if the top two candidates are too close to disambiguate.
    """
    album = metadata_lookup_title(album)
    if not candidates:
        raise HTTPException(status_code=404, detail=f'Could not find "{album}" by {artist} on Deezer.')

    def score(entry: dict) -> int:
        return score_music_match(entry, artist, album)

    ranked = sorted(candidates, key=score, reverse=True)
    best = ranked[0]
    best_score = score(best)

    # 40 is the minimum meaningful score: a lone weak substring match tops out
    # around 20-50, so requiring >=40 filters out unrelated results.
    if best_score < 40:
        raise HTTPException(status_code=404, detail=f'Could not find "{album}" by {artist} on Deezer.')

    if len(ranked) > 1:
        second = ranked[1]
        second_score = score(second)
        best_is_exact = _deezer_candidate_is_exact(best, artist, album)
        second_is_exact = _deezer_candidate_is_exact(second, artist, album)

        if best_is_exact and not second_is_exact:
            return best

        # A gap < 30 points between the top two candidates means neither stands out
        # clearly enough to auto-select; surface a 409 so the caller can disambiguate.
        if second_score >= 40 and (best_score - second_score) < 30:
            raise HTTPException(
                status_code=409,
                detail=f'Found multiple close matches for "{album}" by {artist} on Deezer. Select a release from the album search in the editor.',
            )

    return best


def rank_deezer_search_results(album: str, artist: str, limit: int = 12) -> List[dict]:
    """Return a simplified, ranked candidate list for picker UIs."""
    items = search_deezer_albums(album, artist)
    ranked = sorted(items, key=lambda entry: score_music_match(entry, artist, metadata_lookup_title(album)), reverse=True)
    results = []
    for entry in ranked[:limit]:
        entry_artist = entry.get("artist")
        artist_name = entry_artist.get("name", "") if isinstance(entry_artist, dict) else str(entry_artist or "")
        results.append({
            "title": entry.get("title", ""),
            "artist": artist_name,
            "album_id": entry.get("id"),
            "cover": entry.get("cover_medium") or entry.get("cover_big") or entry.get("cover_xl") or "",
        })
    return results


def fetch_music_album_data(album: str, artist: str, deezer_album_id: Optional[int] = None) -> dict:
    """Fetch album metadata and cover art from Deezer API.

    If `deezer_album_id` is provided, that exact album is used directly (bypassing
    search/scoring) — used when the admin picks a specific candidate from a picker.
    """
    if deezer_album_id is not None:
        best: dict = {"id": deezer_album_id}
    else:
        items = search_deezer_albums(album, artist)
        best = choose_deezer_candidate(items, artist, album)
    album_details: dict = {}
    album_id = best.get("id")
    if album_id:
        try:
            detail_response = requests.get(
                f"https://api.deezer.com/album/{album_id}",
                timeout=20,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            detail_response.raise_for_status()
            detail_payload = detail_response.json()
            if isinstance(detail_payload, dict):
                album_details = detail_payload
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail=f"Deezer album lookup failed: {exc}") from exc
        if album_details.get("error"):
            raise HTTPException(status_code=502, detail=f"Deezer album lookup failed: {album_details['error'].get('message', 'Provider error')}")

    cover_url = (
        album_details.get("cover_xl")
        or album_details.get("cover_big")
        or album_details.get("cover_medium")
        or best.get("cover_xl")
        or best.get("cover_big")
        or best.get("cover_medium")
        or ""
    )
    physical_edition = metadata_lookup_title(album) != album
    cover_image = None
    if cover_url and not physical_edition:
        try:
            cover_image = fetch_image_data_uri(cover_url)
        except Exception:
            cover_image = None

    genres = []
    detail_genres_root = album_details.get("genres")
    detail_genres = detail_genres_root.get("data", []) if isinstance(detail_genres_root, dict) else []
    for entry in detail_genres:
        if isinstance(entry, dict):
            genre_name = str(entry.get("name") or "").strip()
            if genre_name:
                genres.append(genre_name)

    release_date = str(album_details.get("release_date") or "").strip() or None
    year_released = None
    if release_date:
        year_match = re.match(r"^(\d{4})", release_date)
        if year_match:
            year_released = int(year_match.group(1))

    detail_artist = album_details.get("artist")
    best_artist = best.get("artist")
    resolved_artist = artist
    if isinstance(detail_artist, dict):
        resolved_artist = detail_artist.get("name", artist)
    elif isinstance(best_artist, dict):
        resolved_artist = best_artist.get("name", artist)
    tracks_root = album_details.get("tracks")
    tracks = tracks_root.get("data", []) if isinstance(tracks_root, dict) else []
    track_titles = [entry.get("title") for entry in tracks if isinstance(entry, dict) and entry.get("title")]
    notes = "Digital-release track listing (Deezer):\n" + "\n".join(
        f"{index + 1}. {title}" for index, title in enumerate(track_titles)
    ) if track_titles else ""
    status_note = "Deezer describes a digital release. Use Find your vinyl pressing for edition-specific artwork."
    if not cover_image:
        status_note += " Cover download was unavailable; upload an image or select a verified pressing."
    if physical_edition:
        cover_image = None
        release_date = None
        year_released = None
        status_note = (
            "This title identifies a physical edition. Digital-release artwork and dates were not applied; "
            "select the exact vinyl pressing in the editor."
        )
    return {
        "title": album if metadata_lookup_title(album) != album else album_details.get("title") or best.get("title", album),
        "artist": resolved_artist,
        "genre": genres[0] if genres else "",
        "release_date": release_date,
        "year_released": year_released,
        "coverImage": cover_image,
        "notes": notes,
        "status_note": status_note,
    }


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def is_price_refresh_due(last_fetched_at: Optional[str]) -> bool:
    last_fetch = parse_iso_datetime(last_fetched_at)
    if not last_fetch:
        return True
    return (utc_now() - last_fetch) >= timedelta(days=PRICE_REFRESH_DUE_DAYS)


def pricing_throttle() -> None:
    global _pricing_last_request_at
    with _pricing_request_lock:
        elapsed = time.monotonic() - _pricing_last_request_at
        if elapsed < PRICE_MIN_REQUEST_INTERVAL:
            time.sleep(PRICE_MIN_REQUEST_INTERVAL - elapsed)
        _pricing_last_request_at = time.monotonic()


def pricing_headers(extra: Optional[dict] = None, url: str = "") -> dict:
    headers = {
        "User-Agent": PRICE_USER_AGENT,
        "Accept": "text/html" if urlparse(url).hostname == "www.pricecharting.com" else "application/json",
    }
    if DISCOGS_USER_TOKEN and urlparse(url).hostname == "api.discogs.com":
        headers["Authorization"] = f"Discogs token={DISCOGS_USER_TOKEN}"
    if extra:
        headers.update(extra)
    return headers


class PricingProviderUnavailable(HTTPException):
    def __init__(self, status_code: int, detail: str, challenged: bool = False):
        super().__init__(status_code=status_code, detail=detail)
        # A refusal that waiting a few minutes will not clear.
        self.challenged = challenged


def pricing_block_key(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    # A refused search page must not stop direct product lookups.
    if parsed.path == "/search-products":
        return f"{host}/search-products"
    # Both need extra account setup, so their refusals must not stop ordinary lookups.
    for optional in ("price_suggestions", "marketplace_insights"):
        if optional in parsed.path:
            return f"{host}/{optional}"
    return host


def pricing_refusal_message(host: str, seconds: float, challenged: bool) -> str:
    minutes = max(1, int((seconds + 59) // 60))
    if host == "www.pricecharting.com" and challenged:
        return (
            "PriceCharting is blocking automated lookups. Open the listing in your browser and enter the price "
            f"under Edit > Price & edition. Automatic lookups pause for {minutes} more minute(s)."
        )
    return f"{host} is temporarily unavailable or rate-limited. Wait {minutes} minute(s) before retrying."


def pricing_provider_blocked(category: str) -> bool:
    if category == "Games":
        hosts = ["api.ebay.com" if ebay_configured() else "www.pricecharting.com"]
    elif category == "Music":
        hosts = ["api.ebay.com"] if ebay_configured() else []
        if DISCOGS_USER_TOKEN or not hosts:
            hosts.append("api.discogs.com")
    else:
        return False
    now = time.monotonic()
    with _pricing_blocked_lock:
        return all(now < _pricing_blocked_until.get(host, 0) for host in hosts)


def ebay_configured() -> bool:
    return bool(EBAY_CLIENT_ID and EBAY_CLIENT_SECRET)


def ebay_access_token(scope: str) -> str:
    cached = _ebay_tokens.get(scope)
    if cached and time.monotonic() < cached[1]:
        return cached[0]
    try:
        response = requests.post(
            "https://api.ebay.com/identity/v1/oauth2/token",
            auth=(EBAY_CLIENT_ID, EBAY_CLIENT_SECRET),
            data={"grant_type": "client_credentials", "scope": scope},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        token = str(payload["access_token"])
        lifetime = float(payload.get("expires_in") or 7200)
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        reason = f" (HTTP {status})" if status else ""
        raise HTTPException(status_code=502, detail=f"eBay rejected the API keys or is unavailable{reason}.") from exc
    _ebay_tokens[scope] = (token, time.monotonic() + lifetime - 300)
    return token


def pricing_get(
    url: str, params: Optional[dict] = None, timeout: int = 25, headers: Optional[dict] = None
) -> requests.Response:
    host = urlparse(url).hostname or ""
    block_key = pricing_block_key(url)
    key = (url, tuple(sorted((params or {}).items())))
    with _pricing_get_lock:
        now = time.monotonic()
        cached = _pricing_response_cache.get(key)
        if cached and now - cached[0] < 3600:
            _pricing_response_cache.move_to_end(key)
            return cached[1]
        if host == "api.discogs.com" and not DISCOGS_USER_TOKEN:
            raise HTTPException(status_code=503, detail="Discogs requires a personal access token. Configure DISCOGS_USER_TOKEN on the backend; do not enter it into item forms.")
        with _pricing_blocked_lock:
            blocked_until = _pricing_blocked_until.get(block_key, 0)
        if now < blocked_until:
            # Only a PriceCharting challenge is given a cooldown longer than five minutes.
            challenged = host == "www.pricecharting.com" and blocked_until - now > 300
            raise PricingProviderUnavailable(
                status_code=503, detail=pricing_refusal_message(host, blocked_until - now, challenged),
                challenged=challenged,
            )
        if host == "api.ebay.com":
            today = utc_now().strftime("%Y-%m-%d")
            if _ebay_calls.get(today, 0) >= EBAY_DAILY_CALL_LIMIT:
                raise PricingProviderUnavailable(
                    status_code=503, detail="Today's eBay lookup limit is used up. Try again tomorrow.",
                )
            _ebay_calls[today] = _ebay_calls.get(today, 0) + 1
        pricing_throttle()
        with requests.get(url, params=params, headers=pricing_headers(headers, url=url), timeout=timeout, stream=True) as response:
            if response.status_code in {401, 403, 429, 503}:
                challenged = host == "www.pricecharting.com" and response.status_code == 403
                cooldown = 3600 if challenged else 300
                with _pricing_blocked_lock:
                    _pricing_blocked_until[block_key] = time.monotonic() + cooldown
                raise PricingProviderUnavailable(
                    status_code=503,
                    detail=f"{pricing_refusal_message(host, cooldown, challenged)} "
                    f"(HTTP {response.status_code}; no bypass or automatic retry was attempted.)",
                    challenged=challenged,
                )
            response.raise_for_status()
            content = io.BytesIO()
            for chunk in response.iter_content(chunk_size=65536):
                if content.tell() + len(chunk) > 2 * 1024 * 1024:
                    raise HTTPException(status_code=502, detail=f"{host} returned an oversized metadata response.")
                content.write(chunk)
            response._content = content.getvalue()
        _pricing_response_cache[key] = (time.monotonic(), response)
        _pricing_response_cache.move_to_end(key)
        while len(_pricing_response_cache) > 32:
            _pricing_response_cache.popitem(last=False)
        return response


def parse_money(value: str) -> Optional[float]:
    if not value:
        return None
    match = re.search(r"\$\s*([0-9]+(?:\.[0-9]+)?)", value)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def parse_first_money_after_label(text: str, label: str) -> Optional[float]:
    pattern = rf"{re.escape(label)}\s*\$\s*([0-9]+(?:\.[0-9]+)?)"
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def average(values: List[float]) -> Optional[float]:
    if not values:
        return None
    return sum(values) / len(values)


def compute_sales_window_metrics(sales_rows: List[Tuple[datetime, float]]) -> dict:
    today = utc_now()
    last_window_start = today - timedelta(days=365)
    prev_window_start = today - timedelta(days=730)

    last_values = [price for sold_at, price in sales_rows if last_window_start <= sold_at <= today]
    prev_values = [price for sold_at, price in sales_rows if prev_window_start <= sold_at < last_window_start]

    avg_last = average(last_values)
    avg_prev = average(prev_values)

    change_percent = None
    if avg_last is not None and avg_prev and avg_prev > 0:
        change_percent = ((avg_last - avg_prev) / avg_prev) * 100.0

    sold_range = None
    if last_values:
        sold_range = {"min": min(last_values), "max": max(last_values)}

    return {
        "avg_last": avg_last,
        "avg_prev": avg_prev,
        "change_percent": change_percent,
        "sold_range": sold_range,
    }


# Edition keywords used to detect premium/special releases on PriceCharting.
# When the query title does not contain any of these terms but a candidate does,
# the candidate is penalised to prevent collector's-edition prices from being
# returned for a base-game query (and vice versa).
PRICECHARTING_EDITION_TERMS = [
    "collector",          # "collector's edition", "collectors edition"
    "special edition",
    "limited edition",
    "game of the year",
    "goty",
    "definitive edition",
    "complete edition",
    "steelbook",
    "steelcase",          # user library uses "Steelcase"; PriceCharting may use "Steelbook" — both are kept
    "anniversary edition",
    "deluxe edition",
    "premium edition",
]


def _title_has_edition_term(normalized_title: str) -> bool:
    """Return True if *normalized_title* contains any premium-edition keyword."""
    return any(term in normalized_title for term in PRICECHARTING_EDITION_TERMS)


def score_pricecharting_candidate(candidate_title: str, candidate_platform: str, title: str, platform: str) -> int:
    score = 0
    score += score_mobygames_candidate(candidate_title, candidate_platform, title, platform)
    if "pal" in normalize_title_for_match(candidate_platform):
        score -= 18
    if "jp" in normalize_title_for_match(candidate_platform):
        score -= 12

    # Penalise edition mismatches so that a collector's/special-edition listing
    # is not chosen when the query is for the base game, and vice versa.
    target_has_edition = _title_has_edition_term(normalize_title_for_match(title))
    candidate_has_edition = _title_has_edition_term(normalize_title_for_match(candidate_title))
    if candidate_has_edition and not target_has_edition:
        # Candidate is a premium edition but the query is for the base game.
        score -= 50
    elif target_has_edition and not candidate_has_edition:
        # Query is for a premium edition but the candidate is the base game.
        score -= 30

    return score


def pricecharting_slugify(value: str) -> str:
    normalized = normalize_title_for_match(value)
    normalized = normalized.replace("&", " and ")
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return re.sub(r"-{2,}", "-", normalized)


def find_pricecharting_product_candidates(title: str, platform: str, limit: int = 8) -> List[dict]:
    """Return scored PriceCharting product candidates (score >= 50), best first."""
    search_url = "https://www.pricecharting.com/search-products"
    response = pricing_get(search_url, params={"type": "prices", "q": f"{title} {platform}"})

    candidates: List[Tuple[int, dict]] = []

    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="PriceCharting search returned an unreadable response. Use a specific public product URL instead.") from exc

    if isinstance(payload, dict):
        products = payload.get("products")
        if isinstance(products, list):
            for product in products:
                if not isinstance(product, dict):
                    continue
                product_name = product.get("productName")
                console_name = product.get("consoleName")
                if not isinstance(product_name, str) or not isinstance(console_name, str):
                    continue

                score = score_pricecharting_candidate(product_name, console_name, title, platform)
                if score < 50:
                    continue

                console_slug = pricecharting_slugify(console_name)
                product_slug = pricecharting_slugify(product_name)
                if not console_slug or not product_slug:
                    continue

                candidates.append((score, {
                    "title": product_name,
                    "platform": console_name,
                    "url": f"https://www.pricecharting.com/game/{console_slug}/{product_slug}",
                    "loose": parse_pricecharting_price(product.get("price1")),
                    "complete": parse_pricecharting_price(product.get("price3")),
                    "new": parse_pricecharting_price(product.get("price2")),
                }))

    candidates.sort(key=lambda entry: entry[0], reverse=True)
    return [entry[1] for entry in candidates[:limit]]


def format_pricecharting_match(match: dict) -> dict:
    """Format a single PriceCharting product match into the standard price_data shape."""
    loose_price = match.get("loose") if isinstance(match.get("loose"), (float, int)) else None
    cib_price = match.get("complete") if isinstance(match.get("complete"), (float, int)) else None
    new_price = match.get("new") if isinstance(match.get("new"), (float, int)) else None

    return {
        "kind": "game",
        "source": "pricecharting",
        "price_basis": "guide",
        "source_url": match.get("url"),
        "average": {
            "loose": {"value": loose_price, "url": f"{match.get('url')}?condition=Loose" if match.get("url") else None},
            "cib": {"value": cib_price, "url": f"{match.get('url')}?condition=Complete" if match.get("url") else None},
            "new": {"value": new_price, "url": f"{match.get('url')}?condition=New" if match.get("url") else None},
        },
        "average_change_percent": None,
        "sold_range": None,
        "sold_range_by_condition": {},
    }


def fetch_pricecharting_price_data(title: str, platform: str) -> Optional[dict]:
    """Automatic lookup: one request for the expected product page.

    Search is not used here; it is only attempted when the admin asks for alternatives.
    """
    lookup_title = re.sub(r"\s*\[disc only\]\s*$", "", title, flags=re.IGNORECASE).strip()
    platform_slug = pricecharting_platform_slug(platform)
    direct_url = f"https://www.pricecharting.com/game/{platform_slug}/{pricecharting_slugify(lookup_title)}"
    try:
        match = fetch_pricecharting_public_product(direct_url, title, platform)
    except requests.HTTPError as exc:
        if exc.response is None or exc.response.status_code != 404:
            raise
        match = None
    return format_pricecharting_match(match) if match else None


def pricecharting_platform_slug(platform: str) -> str:
    slug = pricecharting_slugify(platform)
    return PRICECHARTING_PLATFORM_ALIASES.get(slug, slug)


def parse_pricecharting_price(value) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit()):
        return float(value) / 100
    return parse_money(str(value))


def fetch_pricecharting_public_product(
    product_url: str, title: str, platform: str, trusted: bool = False
) -> Optional[dict]:
    """Read one public product page. A trusted URL was chosen by the admin, so only the platform is checked."""
    parsed = urlparse(product_url)
    segment = r"[A-Za-z0-9%][A-Za-z0-9%'&()!,.+:_-]*"
    if parsed.scheme != "https" or parsed.netloc != "www.pricecharting.com" or not re.fullmatch(rf"/game/{segment}/{segment}/?", parsed.path):
        raise HTTPException(status_code=400, detail="Select an HTTPS PriceCharting game product URL.")
    response = pricing_get(f"https://www.pricecharting.com{parsed.path}")
    soup = BeautifulSoup(response.text, "html.parser")
    heading = soup.select_one("#product_name")
    console = heading.find("a") if heading else None
    if not heading or not console:
        raise HTTPException(status_code=502, detail="PriceCharting did not return a readable product page.")
    candidate_title = heading.get_text(" ", strip=True).removesuffix(console.get_text(" ", strip=True)).strip()
    candidate_platform = console.get_text(" ", strip=True)
    if normalize_launchbox_key(pricecharting_platform_slug(platform)) not in normalize_launchbox_key(candidate_platform):
        return None
    if not trusted:
        if re.findall(r"\b\d+\b", normalize_launchbox_match_title(title)) != re.findall(r"\b\d+\b", normalize_launchbox_match_title(candidate_title)):
            return None
        if _title_has_edition_term(normalize_title_for_match(title)) != _title_has_edition_term(normalize_title_for_match(candidate_title)):
            return None
        if score_pricecharting_candidate(candidate_title, candidate_platform, title, platform) < 50:
            return None
    prices = {}
    for field, selector in (("loose", "#used_price .price"), ("complete", "#complete_price .price"), ("new", "#new_price .price")):
        element = soup.select_one(selector)
        prices[field] = parse_money(element.get_text(" ", strip=True)) if element else None
    if all(value is None for value in prices.values()):
        raise HTTPException(status_code=404, detail="This PriceCharting product has no current prices.")
    return {"title": candidate_title, "platform": candidate_platform, "url": response.url, **prices}


def score_discogs_release(result: dict, artist: str, album: str) -> int:
    release_title = result.get("title", "")
    release_artist, separator, release_album = release_title.partition(" - ")
    if separator and (
        normalize_title_for_match(artist) not in normalize_title_for_match(release_artist)
        or normalize_title_for_match(album) not in normalize_title_for_match(release_album)
    ):
        return 0
    if not separator:
        return 0
    score = score_music_match({"title": release_album if separator else release_title, "artist": {"name": release_artist if separator else ""}}, artist, album)
    community = result.get("community") if isinstance(result, dict) else {}
    if isinstance(community, dict):
        score += int(min(40, (community.get("have") or 0) / 800))
    year = parse_optional_int(result.get("year"))
    if year:
        score += 4
    return score


def discogs_release_is_limited(result: dict) -> bool:
    formats = result.get("formats") if isinstance(result, dict) else None
    haystack_parts: List[str] = []
    variant_text: List[str] = []

    if isinstance(formats, list):
        for fmt in formats:
            if not isinstance(fmt, dict):
                continue
            name = fmt.get("name")
            text = fmt.get("text")
            descriptions = fmt.get("descriptions") if isinstance(fmt.get("descriptions"), list) else []
            if isinstance(name, str):
                haystack_parts.append(name)
            if isinstance(text, str):
                haystack_parts.append(text)
                variant_text.append(text)
            for desc in descriptions:
                if isinstance(desc, str):
                    haystack_parts.append(desc)

    for candidate in result.get("format", []) if isinstance(result.get("format"), list) else []:
        if isinstance(candidate, str):
            haystack_parts.append(candidate)

    haystack = normalize_title_for_match(" ".join(haystack_parts))
    limited_terms = [
        "limited",
        "numbered",
        "record store day",
        "color",
        "coloured",
        "splatter",
        "picture disc",
        "box set",
    ]
    if any(term in haystack for term in limited_terms):
        return True
    # Discogs records vinyl colour variants as free text, for example "Blue Translucent".
    return bool(re.search(
        r"\b(clear|marbled?|translucent|transparent|red|blue|green|yellow|orange|purple|pink|white|gold|silver|smoke)\b",
        normalize_title_for_match(" ".join(variant_text)),
    ))


def classify_discogs_edition(result: dict) -> str:
    if discogs_release_is_limited(result):
        return "limited"
    words = [str(entry) for entry in result.get("format", [])] if isinstance(result.get("format"), list) else []
    for fmt in result.get("formats") or []:
        if isinstance(fmt, dict):
            words += [str(entry) for entry in fmt.get("descriptions") or []] + [str(fmt.get("text") or "")]
    return "repress" if re.search(r"\b(repress|reissue)\b", " ".join(words), re.IGNORECASE) else "standard"


def discogs_release_url(result: dict) -> Optional[str]:
    uri = result.get("uri") if isinstance(result, dict) else None
    if isinstance(uri, str) and uri.strip():
        if uri.startswith("http"):
            return uri
        return urljoin("https://www.discogs.com", uri)

    release_id = result.get("id") if isinstance(result, dict) else None
    if isinstance(release_id, int):
        return f"https://www.discogs.com/release/{release_id}"
    return None


def search_discogs_release_candidates(album: str, artist: str, limit: int = 8) -> List[dict]:
    """Return top-scored Discogs releases with per-release marketplace pricing for a picker UI."""
    search_url = "https://api.discogs.com/database/search"
    try:
        response = pricing_get(
            search_url,
            params={"q": f"{album} {artist}", "type": "release", "format": "Vinyl", "per_page": 25, "page": 1},
        )
        payload = response.json() if response.content else {}
    except HTTPException:
        raise
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Discogs release search failed: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Discogs returned unreadable release data.") from exc

    results = payload.get("results") if isinstance(payload, dict) else []
    if not isinstance(results, list) or not results:
        return []

    ranked = sorted(
        [entry for entry in results if isinstance(entry, dict) and score_discogs_release(entry, artist, metadata_lookup_title(album)) > 0],
        key=lambda entry: score_discogs_release(entry, artist, album),
        reverse=True,
    )

    candidates: List[dict] = []
    for release in ranked[:limit]:
        release_id = release.get("id")
        if not isinstance(release_id, int):
            continue
        price_value = None
        try:
            stats_response = pricing_get(f"https://api.discogs.com/marketplace/stats/{release_id}")
            stats_payload = stats_response.json() if stats_response.content else {}
            lowest_price = ((stats_payload or {}).get("lowest_price") or {}).get("value")
            if isinstance(lowest_price, (float, int)):
                price_value = float(lowest_price)
        except Exception:
            price_value = None

        candidates.append({
            "release_id": release_id,
            "title": release.get("title") or album,
            "year": parse_optional_int(release.get("year")),
            "is_limited": discogs_release_is_limited(release),
            "thumb": release.get("thumb") or release.get("cover_image") or "",
            "url": discogs_release_url(release),
            "lowest_price": price_value,
        })

    return candidates


def _format_discogs_single_release_price(price_value: float, edition: str, link: str, release_id: int) -> dict:
    link_with_anchor = f"{link}#marketplace"
    averages = {name: {"value": None, "url": None} for name in EDITIONS["Music"]}
    averages[edition] = {"value": price_value, "url": link_with_anchor}
    return {
        "kind": "music",
        "source": "discogs",
        "price_basis": "asking",
        "source_url": link_with_anchor,
        "release_id": release_id,
        "matched_edition": edition,
        "average": averages,
        "average_change_percent": None,
        "sold_range": None,
        "sold_range_by_condition": {},
    }


def fetch_discogs_lowest_price(release_id: int) -> Optional[float]:
    try:
        stats_response = pricing_get(f"https://api.discogs.com/marketplace/stats/{release_id}", params={"curr_abbr": "USD"})
        stats_payload = stats_response.json() if stats_response.content else {}
    except HTTPException:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Discogs marketplace pricing failed: {exc}") from exc

    lowest = (stats_payload or {}).get("lowest_price") or {}
    lowest_price = lowest.get("value")
    if not isinstance(lowest_price, (float, int)) or isinstance(lowest_price, bool) or lowest_price <= 0:
        return None
    if lowest.get("currency") not in {None, "USD"}:
        raise HTTPException(status_code=502, detail="Discogs did not supply pricing in USD.")
    return float(lowest_price)


def fetch_discogs_release_price_data(release_id: int) -> Optional[dict]:
    """Fetch price data for one explicitly-chosen Discogs release (picker selection)."""
    try:
        release_response = pricing_get(f"https://api.discogs.com/releases/{release_id}")
        release_payload = release_response.json() if release_response.content else {}
    except HTTPException:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Discogs release details failed: {exc}") from exc

    price_value = fetch_discogs_lowest_price(release_id)
    if price_value is None:
        return None
    edition = classify_discogs_edition(release_payload) if isinstance(release_payload, dict) else "standard"
    link = discogs_release_url(release_payload) if isinstance(release_payload, dict) else None
    link = link or f"https://www.discogs.com/release/{release_id}"
    return _format_discogs_single_release_price(price_value, edition, link, release_id)


def fetch_discogs_price_data(album: str, artist: str, barcode: Optional[str] = None) -> Optional[dict]:
    """Estimate each edition from the most-collected matching vinyl pressing.

    Uses one search plus at most one marketplace lookup per edition.
    """
    target = metadata_lookup_title(album)
    query = {"release_title": target, "artist": artist, "type": "release", "format": "Vinyl", "per_page": 25, "page": 1}
    searches = [query]
    if barcode:
        searches.insert(0, {"barcode": barcode, "type": "release", "format": "Vinyl", "per_page": 25, "page": 1})

    matches: List[dict] = []
    for params in searches:
        try:
            response = pricing_get("https://api.discogs.com/database/search", params=params)
            payload = response.json() if response.content else {}
        except HTTPException:
            raise
        except requests.RequestException as exc:
            raise HTTPException(status_code=502, detail=f"Discogs price search failed: {exc}") from exc
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="Discogs returned unreadable search data.") from exc
        results = payload.get("results") if isinstance(payload, dict) else []
        matches = [
            entry for entry in results or []
            if isinstance(entry, dict) and isinstance(entry.get("id"), int)
            and score_discogs_release(entry, artist, target) >= 80
        ]
        # Scoring accepts substrings ("Dark" in "Dark Side"), so require the same album name.
        wanted = normalize_title_for_match(target)
        matches = [
            entry for entry in matches
            if normalize_title_for_match(re.sub(r"\s*[\(\[][^\)\]]*[\)\]]\s*$", "", entry["title"].partition(" - ")[2])) == wanted
        ]
        if matches:
            break

    def collectors(entry: dict) -> int:
        community = entry.get("community")
        return community.get("have") or 0 if isinstance(community, dict) else 0

    representatives: Dict[str, dict] = {}
    for entry in sorted(matches, key=collectors, reverse=True):
        representatives.setdefault(classify_discogs_edition(entry), entry)

    averages = {edition: {"value": None, "url": None} for edition in EDITIONS["Music"]}
    releases = {}
    for edition, entry in representatives.items():
        value = fetch_discogs_lowest_price(entry["id"])
        if value is None:
            continue
        url = f"{discogs_release_url(entry)}#marketplace"
        averages[edition] = {"value": value, "url": url}
        releases[edition] = {"release_id": entry["id"], "title": entry["title"], "year": parse_optional_int(entry.get("year"))}
    if not releases:
        return None

    return {
        "kind": "music",
        "source": "discogs",
        "price_basis": "asking",
        "estimate": True,
        "source_url": next(averages[edition]["url"] for edition in releases),
        "average": averages,
        "releases": releases,
        "average_change_percent": None,
        "sold_range": None,
        "sold_range_by_condition": {},
    }


def fetch_discogs_music_art_option_urls(album: str, artist: str) -> List[str]:
    search_url = "https://api.discogs.com/database/search"
    results = []
    try:
        response = pricing_get(
            search_url,
            params={
                "release_title": album,
                "artist": artist,
                "q": f"{album} {artist}",
                "type": "release",
                "per_page": 25,
                "page": 1,
            },
        )
        payload = response.json() if response.content else {}
        parsed_results = payload.get("results") if isinstance(payload, dict) else []
        if isinstance(parsed_results, list):
            results = parsed_results
    except HTTPException:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Discogs art search failed: {exc}") from exc

    options: List[str] = []
    seen_canonical = set()
    for entry in results:
        if not isinstance(entry, dict):
            continue
        for key in ("cover_image", "thumb"):
            image_url = entry.get(key)
            if not isinstance(image_url, str):
                continue
            image_url = image_url.strip()
            if not image_url:
                continue
            parsed = urlparse(image_url)
            canonical = f"{parsed.netloc.lower()}{parsed.path}"
            if canonical in seen_canonical:
                continue
            seen_canonical.add(canonical)
            options.append(image_url)
        if len(options) >= 12:
            break

    if options:
        return options

    raise HTTPException(status_code=404, detail=f'No Discogs artwork found for "{album}" by {artist}. Select an exact vinyl release or upload your own cover photograph.')


def fetch_deezer_music_art_option_urls(album: str, artist: str) -> List[str]:
    def deezer_canonical_art_key(image_url: str) -> str:
        parsed = urlparse(image_url)
        host = parsed.netloc.lower()
        path = parsed.path

        # Deezer CDN URLs are often the same cover hash with different size suffixes.
        # Canonicalize to host + cover hash so size variants collapse to one image.
        if host.endswith("dzcdn.net"):
            match = re.search(r"/images/cover/([^/]+)/", path)
            if match:
                return f"{host}/images/cover/{match.group(1).lower()}"

        if host == "api.deezer.com":
            match = re.search(r"/album/(\d+)/image", path)
            if match:
                return f"{host}/album/{match.group(1)}"

        return f"{host}{path}"

    url = f"https://api.deezer.com/search/album?q={quote(artist + ' ' + album)}&limit=40"
    try:
        response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        items = response.json().get("data", [])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not query Deezer art options: {exc}") from exc

    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=404, detail=f'Could not find art options for "{album}" by {artist} on Deezer.')

    ranked = sorted(
        [entry for entry in items if isinstance(entry, dict)],
        key=lambda entry: score_music_match(entry, artist, album),
        reverse=True,
    )

    options: List[str] = []
    seen_album_ids = set()
    seen_canonical = set()
    for entry in ranked[:20]:
        album_id = entry.get("id")
        if album_id is not None:
            album_key = str(album_id)
            if album_key in seen_album_ids:
                continue
            seen_album_ids.add(album_key)

        best_image_url = None
        for key in ("cover_xl", "cover_big", "cover_medium", "cover", "cover_small"):
            image_url = entry.get(key)
            if isinstance(image_url, str) and image_url.strip():
                best_image_url = image_url.strip()
                break

        if best_image_url:
            canonical = deezer_canonical_art_key(best_image_url)
            if canonical and canonical not in seen_canonical:
                seen_canonical.add(canonical)
                options.append(best_image_url)

        if len(options) >= 16:
            break

    if not options:
        raise HTTPException(status_code=404, detail=f'Could not find art options for "{album}" by {artist} on Deezer.')

    return options


def price_pin_identity(item: MediaItem) -> str:
    owner = item.artist if item.category == "Music" else item.platform
    return f"{(item.title or '').strip().lower()}|{(owner or '').strip().lower()}"


def remembered_price_source(item: MediaItem, key: str):
    """The listing the admin picked earlier, unless the item has since been renamed."""
    data = parse_price_data(item.price_data_json)
    return data.get(key) if data.get("pinned_for") == price_pin_identity(item) else None


def fetch_catalog_price_data(item: MediaItem) -> Optional[dict]:
    """PriceCharting for games, Discogs for music."""
    if item.category == "Games":
        platform = (item.platform or "").strip()
        if not platform:
            return None
        pinned_url = remembered_price_source(item, "pinned_url")
        if isinstance(pinned_url, str):
            match = fetch_pricecharting_public_product(pinned_url, item.title, platform, trusted=True)
            return format_pricecharting_match(match) if match else None
        return fetch_pricecharting_price_data(item.title, platform)
    if item.category == "Music":
        artist = (item.artist or "").strip()
        if not artist:
            return None
        selected = selected_music_release(item.notes)
        if selected and selected[0] == "discogs":
            return fetch_discogs_release_price_data(int(selected[1]))
        pinned_release = remembered_price_source(item, "pinned_release_id")
        if isinstance(pinned_release, int):
            return fetch_discogs_release_price_data(pinned_release)
        saved_barcode = item_barcode(parse_price_data(item.price_data_json))
        if saved_barcode:
            return fetch_discogs_price_data(item.title, artist, saved_barcode)
        barcode = re.search(r"(?im)^\s*Barcode:\s*([0-9][0-9 -]{6,})\s*$", item.notes or "")
        if selected and barcode:
            return fetch_discogs_price_data(item.title, artist, re.sub(r"\D", "", barcode.group(1)))
        return fetch_discogs_price_data(item.title, artist)
    return None


def search_ebay_listings(item: MediaItem) -> Tuple[list, list]:
    """Active and sold listings: by barcode when one is saved, otherwise by keywords."""
    owner = (item.artist if item.category == "Music" else item.platform) or ""
    params = {"category_ids": ebay_market.CATEGORY_IDS[item.category], "limit": 100}
    keywords = {"q": ebay_market.search_query(item.category, item.title, owner)}
    barcode = item_barcode(parse_price_data(item.price_data_json))

    def request(path: str, scope: str, query: dict, list_key: str, price_key: str) -> list:
        token = ebay_access_token(scope)
        try:
            response = pricing_get(
                f"https://api.ebay.com{path}", params={**params, **query},
                headers={"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"},
            )
            payload = response.json() if response.content else {}
        except (requests.RequestException, ValueError) as exc:
            raise HTTPException(status_code=502, detail="eBay search failed.") from exc
        return ebay_market.parse_listings(payload, list_key, price_key)

    def search(path: str, scope: str, extra: dict, list_key: str, price_key: str) -> list:
        if barcode:
            try:
                listings = request(path, scope, {**extra, "gtin": barcode}, list_key, price_key)
            except PricingProviderUnavailable:
                raise
            except HTTPException:
                listings = []
            matched = ebay_market.matching_listings(item.category, item.title, owner, listings)
            if any(row["edition"] for row in matched):
                return listings
        return request(path, scope, {**extra, **keywords}, list_key, price_key)

    base_scope = "https://api.ebay.com/oauth/api_scope"
    active = search(
        "/buy/browse/v1/item_summary/search", base_scope,
        {"filter": "buyingOptions:{FIXED_PRICE},priceCurrency:USD"}, "itemSummaries", "price",
    )
    sold = []
    if EBAY_INSIGHTS_ENABLED:
        try:
            sold = search(
                "/buy/marketplace_insights/v1_beta/item_sales/search",
                f"{base_scope}/buy.marketplace.insights", {}, "itemSales", "lastSoldPrice",
            )
        except HTTPException as exc:
            logger.warning("eBay sold prices unavailable: %s", exc.detail)
    return active, sold


def fetch_ebay_market(item: MediaItem) -> dict:
    owner = (item.artist if item.category == "Music" else item.platform) or ""
    excluded = excluded_listings(parse_price_data(item.price_data_json))
    active, sold = (
        ebay_market.group_listings(item.category, item.title, owner, listings, excluded)
        for listings in search_ebay_listings(item)
    )
    sold_url = ebay_market.web_search_url(item.category, item.title, owner, sold=True)
    return {
        "fetched_at": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "active": active,
        "sold": {edition: {**entry, "url": sold_url} for edition, entry in sold.items()},
        "search_url": ebay_market.web_search_url(item.category, item.title, owner),
        "sold_url": sold_url,
    }


def fetch_discogs_suggestions(catalog: dict) -> dict:
    """Discogs' sales-based suggestion for a VG+ copy. Needs the account's seller settings."""
    global _discogs_suggestions_off_until
    releases = {edition: entry.get("release_id") for edition, entry in (catalog.get("releases") or {}).items()}
    if not releases and catalog.get("release_id"):
        releases = {catalog.get("matched_edition") or "standard": catalog["release_id"]}
    suggested = {}
    for edition, release_id in releases.items():
        if time.monotonic() < _discogs_suggestions_off_until:
            break
        try:
            response = pricing_get(f"https://api.discogs.com/marketplace/price_suggestions/{release_id}")
            entry = (response.json() or {}).get("Very Good Plus (VG+)") or {}
        except (HTTPException, requests.RequestException, ValueError, AttributeError) as exc:
            logger.info("Discogs price suggestions unavailable: %s", exc)
            _discogs_suggestions_off_until = time.monotonic() + 600
            break
        value = entry.get("value")
        if isinstance(value, (int, float)) and value > 0 and entry.get("currency") in {None, "USD"}:
            suggested[edition] = {"value": round(float(value), 2), "url": f"https://www.discogs.com/release/{release_id}"}
    return suggested


def combine_price_sources(item: MediaItem, fetch_catalog) -> Optional[dict]:
    """Keep each provider's figures apart under "markets"; one of them supplies the headline price."""
    catalog = None
    errors: List[HTTPException] = []
    if fetch_catalog:
        try:
            catalog = fetch_catalog()
        except HTTPException as exc:
            if not ebay_configured():
                raise
            errors.append(exc)

    markets = {}
    if ebay_configured():
        try:
            markets["ebay"] = fetch_ebay_market(item)
        except HTTPException as exc:
            errors.append(exc)
    if catalog and catalog.get("source") == "discogs":
        markets["discogs"] = {
            "fetched_at": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "active": {
                edition: entry for edition, entry in catalog["average"].items() if entry.get("value") is not None
            },
            "suggested": fetch_discogs_suggestions(catalog),
        }
    for error in errors:
        logger.warning("Price source failed for item %s: %s", item.id, error.detail)

    if catalog:
        return {**catalog, "markets": markets} if markets else catalog

    ebay = markets.get("ebay")
    values = {**ebay["active"], **ebay["sold"]} if ebay else {}
    if not values:
        if errors:
            raise errors[0]
        # Excluding every listing for an item must still replace the figure built from them.
        if not (ebay and excluded_listings(parse_price_data(item.price_data_json))):
            return None
    averages = {
        edition: {
            "value": values[edition]["value"] if edition in values else None,
            "url": values[edition]["url"] if edition in values else None,
        }
        for edition in EDITIONS[item.category]
    }
    return {
        "kind": "game" if item.category == "Games" else "music",
        "source": "ebay",
        "price_basis": "sold" if ebay["sold"] else "asking",
        "source_url": ebay["sold_url"] if ebay["sold"] else ebay["search_url"],
        "average": averages,
        "markets": markets,
        "average_change_percent": None,
        "sold_range": None,
        "sold_range_by_condition": {},
    }


def fetch_price_data_for_item(item: MediaItem) -> Optional[dict]:
    if item.category == "Games":
        if not (item.platform or "").strip():
            return None
        # With eBay keys, PriceCharting is only asked for a listing the admin chose.
        use_catalog = not ebay_configured() or isinstance(remembered_price_source(item, "pinned_url"), str)
    elif item.category == "Music":
        if not (item.artist or "").strip():
            return None
        use_catalog = bool(DISCOGS_USER_TOKEN) or not ebay_configured()
    else:
        return None
    return combine_price_sources(item, (lambda: fetch_catalog_price_data(item)) if use_catalog else None)


def apply_price_data_to_item(item: MediaItem, price_data: Optional[dict]) -> None:
    if not price_data:
        return
    previous = parse_price_data(item.price_data_json)
    data = dict(price_data)
    identity = price_pin_identity(item)
    markets = dict(data.get("markets") or {})
    # A provider that failed this time keeps its dated figures.
    if previous.get("identity") == identity:
        for source, market in (previous.get("markets") or {}).items():
            markets.setdefault(source, market)
    if markets:
        data["markets"] = markets
        data["identity"] = identity
    # The admin's own settings survive every refresh.
    for key in ("manual", "barcode", "ebay_excluded", "target"):
        if previous.get(key):
            data[key] = previous[key]
    if previous.get("pinned_for") == price_pin_identity(item) and "pinned_for" not in data:
        for key in ("pinned_for", "pinned_url", "pinned_release_id"):
            if key in previous:
                data[key] = previous[key]
    # A single chosen pressing describes the owned copy, whatever Discogs calls it.
    matched = data.get("matched_edition")
    if item.owned_edition in EDITIONS["Music"] and matched and item.owned_edition != matched:
        averages = {name: {"value": None, "url": None} for name in EDITIONS["Music"]}
        averages[item.owned_edition] = data["average"][matched]
        data["average"] = averages
        data["matched_edition"] = item.owned_edition
    item.price_data_json = json.dumps(data, separators=(",", ":"))
    item.price_last_fetched_at = utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_selected_price_data(item: MediaItem, product_url: Optional[str], release_id: Optional[int]) -> Optional[dict]:
    """Fetch the source named in the request and remember it for later refreshes."""
    if product_url and item.category == "Games" and item.platform:
        match = fetch_pricecharting_public_product(product_url, item.title, item.platform, trusted=True)
        if not match:
            return None
        chosen = {**format_pricecharting_match(match), "pinned_url": match["url"], "pinned_for": price_pin_identity(item)}
        return combine_price_sources(item, lambda: chosen)
    if release_id is not None and item.category == "Music":
        fetched = fetch_discogs_release_price_data(release_id)
        if not fetched:
            return None
        chosen = {**fetched, "pinned_release_id": release_id, "pinned_for": price_pin_identity(item)}
        return combine_price_sources(item, lambda: chosen)
    return fetch_price_data_for_item(item)


def record_item_price_history(session: Session, subject: str, item: MediaItem) -> None:
    if not PRICE_HISTORY_RECORD_API:
        return
    record_fetched_prices(session, subject, parse_price_data(item.price_data_json), utc_now().strftime("%Y-%m-%d"))


def no_price_match_message(category: str) -> str:
    if category == "Games" and ebay_configured():
        return "No eBay listing clearly stated its edition. Log a price on the chart, or enter one under Edit > Price & edition."
    if category == "Games":
        return (
            "No automatic match. Paste the product URL under Show Alternatives, "
            "or enter prices under Edit > Price & edition."
        )
    return (
        "No priced vinyl listing matched. Choose a release under Show Alternatives, "
        "or enter prices under Edit > Price & edition."
    )


def fetch_and_store_price_data_for_item(item: MediaItem, force: bool = False) -> bool:
    if item.category not in {"Games", "Music"}:
        return False
    if not force and not is_price_refresh_due(item.price_last_fetched_at):
        return False

    fetched = fetch_price_data_for_item(item)
    if not fetched:
        return False

    apply_price_data_to_item(item, fetched)
    return True


def serialize_price_fetch_result(price_data: dict) -> dict:
    return {
        "price_data_json": json.dumps(price_data, separators=(",", ":")),
        "price_last_fetched_at": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def fetch_image_data_uri(image_url: str) -> Optional[str]:
    if not image_url:
        return None
    try:
        response = requests.get(image_url, timeout=20, headers=DEFAULT_HTTP_HEADERS)
    except requests.RequestException:
        if image_url.startswith("https://gamesdb-images.launchbox.gg/"):
            response = requests.get(image_url.replace("https://", "http://", 1), timeout=20, headers=DEFAULT_HTTP_HEADERS)
        else:
            raise
    response.raise_for_status()
    content_type = response.headers.get("content-type", "image/jpeg").split(";", 1)[0].strip() or "image/jpeg"
    encoded = base64.b64encode(response.content).decode("utf-8")
    return f"data:{content_type};base64,{encoded}"


def mobygames_throttle() -> None:
    global _mobygames_last_request_at

    elapsed = time.monotonic() - _mobygames_last_request_at
    if elapsed < MOBYGAMES_MIN_REQUEST_INTERVAL:
        time.sleep(MOBYGAMES_MIN_REQUEST_INTERVAL - elapsed)
    _mobygames_last_request_at = time.monotonic()


def fetch_mobygames_html(url: str) -> str:
    cached = _mobygames_html_cache.get(url)
    if cached is not None:
        return cached

    mobygames_throttle()
    response = requests.get(url, timeout=20, headers=MOBYGAMES_HTTP_HEADERS)
    response.raise_for_status()
    _mobygames_html_cache[url] = response.text
    return response.text


def fetch_mobygames_soup(url: str) -> BeautifulSoup:
    return BeautifulSoup(fetch_mobygames_html(url), "html.parser")


def extract_mobygames_link(href: str) -> Optional[str]:
    if not href:
        return None
    if href.startswith("/"):
        href = urljoin("https://www.bing.com", href)
    parsed = urlparse(href)
    if "mobygames.com" in parsed.netloc and "/game/" in parsed.path:
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
    if "bing.com" not in parsed.netloc:
        return None

    query_url = parse_qs(parsed.query).get("u") or parse_qs(parsed.query).get("url") or parse_qs(parsed.query).get("q")
    if not query_url:
        return None
    candidate = unquote(query_url[0])
    candidate_parsed = urlparse(candidate)
    if "mobygames.com" in candidate_parsed.netloc and "/game/" in candidate_parsed.path:
        return f"{candidate_parsed.scheme}://{candidate_parsed.netloc}{candidate_parsed.path}".rstrip("/")
    return None


def mobygames_platform_aliases(platform: str) -> List[str]:
    normalized = normalize_title_for_match(platform)
    aliases = [normalized]
    alias_map = {
        "nintendo 3ds": ["3ds", "nintendo 3ds"],
        "nintendo ds": ["ds", "nintendo ds", "nds"],
        "playstation 2": ["ps2", "playstation 2"],
        "playstation 3": ["ps3", "playstation 3"],
        "playstation 4": ["ps4", "playstation 4"],
        "xbox 360": ["xbox 360"],
        "xbox": ["xbox"],
        "wii": ["wii"],
        "gamecube": ["gamecube", "gc"],
        "game boy": ["game boy", "gb"],
        "game boy advance": ["game boy advance", "gba"],
        "playstation portable": ["psp", "playstation portable"],
        "playstation vita": ["ps vita", "vita", "playstation vita"],
        "nintendo switch": ["switch", "nintendo switch"],
    }
    for key, values in alias_map.items():
        if normalized == key:
            aliases.extend(values)
            break
    deduped: List[str] = []
    for alias in aliases:
        alias = alias.strip()
        if alias and alias not in deduped:
            deduped.append(alias)
    return deduped


def score_mobygames_candidate(candidate_title: str, candidate_platform: str, title: str, platform: str) -> int:
    target_title = normalize_launchbox_key(title)
    candidate_title_key = normalize_launchbox_key(candidate_title)
    target_title_loose = normalize_title_for_match(title)
    candidate_title_loose = normalize_title_for_match(candidate_title)
    target_tokens = set(title_tokens(title))
    candidate_tokens = set(title_tokens(candidate_title))
    score = 0

    if candidate_title_key == target_title:
        score += 140
    elif target_title and (target_title in candidate_title_key or candidate_title_key in target_title):
        score += 90

    if target_tokens and candidate_tokens:
        overlap = len(target_tokens.intersection(candidate_tokens))
        union = len(target_tokens.union(candidate_tokens))
        if union:
            score += int((overlap / union) * 80)

    if candidate_title_loose == target_title_loose:
        score += 20

    platform_haystack = normalize_title_for_match(candidate_platform)
    for alias in mobygames_platform_aliases(platform):
        if alias and alias in platform_haystack:
            score += 35
            break

    return score


def resolve_mobygames_game_detail(title: str, platform: str) -> Tuple[str, BeautifulSoup, str, str]:
    query = quote(f'site:mobygames.com/game "{title}" "{platform}"')
    search_url = f"https://www.bing.com/search?q={query}"
    search_response = requests.get(search_url, timeout=20, headers=MOBYGAMES_HTTP_HEADERS)
    search_response.raise_for_status()
    search_soup = BeautifulSoup(search_response.text, "html.parser")

    candidates: List[dict] = []
    seen_urls = set()
    for link in search_soup.find_all("a", href=True):
        resolved_href = extract_mobygames_link(link.get("href", ""))
        if not resolved_href or resolved_href in seen_urls:
            continue

        candidate_title = link.get_text(" ", strip=True)
        platform_slug = ""
        path_parts = [part for part in urlparse(resolved_href).path.split("/") if part]
        if len(path_parts) >= 3 and path_parts[0] == "game":
            platform_slug = path_parts[1].replace("-", " ")

        seen_urls.add(resolved_href)
        candidates.append({
            "title": candidate_title,
            "platform": platform_slug,
            "href": resolved_href,
        })

    if not candidates:
        raise HTTPException(status_code=404, detail=f'MobyGames could not find "{title}" for {platform}.')

    best_match = max(candidates, key=lambda candidate: score_mobygames_candidate(candidate["title"], candidate["platform"], title, platform))
    best_score = score_mobygames_candidate(best_match["title"], best_match["platform"], title, platform)
    if best_score < 90:
        raise HTTPException(status_code=404, detail=f'MobyGames did not return a confident match for "{title}" on {platform}.')

    detail_url = best_match["href"]
    detail_soup = fetch_mobygames_soup(detail_url)
    resolved_title = detail_soup.find("h1").get_text(" ", strip=True) if detail_soup.find("h1") else best_match["title"]
    resolved_platform = best_match["platform"] or platform
    return detail_url, detail_soup, resolved_platform, resolved_title


def mobygames_region_score(context: str) -> int:
    normalized = normalize_title_for_match(context)
    if any(term in normalized for term in ["north america", "usa", "u s a", "united states"]):
        return 2
    if re.search(r"\bus\b", normalized):
        return 2
    if any(term in normalized for term in ["japan", "europe", "germany", "france", "spain", "italy", "australia", "korea"]):
        return -1
    return 0


def mobygames_image_url(image_tag) -> Optional[str]:
    for attribute in ["data-src", "data-lazy", "src"]:
        image_url = image_tag.get(attribute)
        if image_url:
            return image_url.split(" ", 1)[0]
    srcset = image_tag.get("srcset")
    if srcset:
        return srcset.split(",", 1)[0].split(" ", 1)[0]
    return None


def mobygames_collect_context(image_tag) -> str:
    parts: List[str] = []
    for attribute in ["alt", "title", "aria-label"]:
        value = image_tag.get(attribute)
        if value:
            parts.append(value)

    parent = image_tag.parent
    if parent:
        parent_text = parent.get_text(" ", strip=True)
        if parent_text:
            parts.append(parent_text)

    ancestor = parent.parent if parent else None
    if ancestor:
        ancestor_text = ancestor.get_text(" ", strip=True)
        if ancestor_text:
            parts.append(ancestor_text)

    return " | ".join(part for part in parts if part)


def mobygames_art_type_matches(context: str, art_type: str, platform: str) -> bool:
    normalized = normalize_title_for_match(context)
    cartridge_platform = is_cartridge_platform_name(platform)

    if art_type == "cover":
        return any(term in normalized for term in ["cover", "box front", "front cover", "front box", "box"])
    if art_type == "spine":
        return any(term in normalized for term in ["spine", "side"])
    if art_type == "disc":
        if cartridge_platform:
            return any(term in normalized for term in ["cartridge", "cart", "label", "media"])
        return any(term in normalized for term in ["disc", "cd", "dvd", "media"])
    if art_type == "cart":
        return any(term in normalized for term in ["cartridge", "cart", "label"])
    return False


def mobygames_cover_gallery_links(detail_soup: BeautifulSoup, detail_url: str) -> List[str]:
    links: List[str] = []
    for anchor in detail_soup.find_all("a", href=True):
        href = anchor.get("href", "")
        label = anchor.get_text(" ", strip=True)
        full_url = urljoin(detail_url, href)
        parsed = urlparse(full_url)
        path = parsed.path.lower()
        if "/covers/" not in path and "cover" not in label.lower():
            continue
        normalized_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if normalized_url not in links:
            links.append(normalized_url)
    return links[:4]


def mobygames_extract_art_urls(page_soup: BeautifulSoup, page_url: str, art_type: str, platform: str) -> List[str]:
    candidates: List[Tuple[int, str]] = []
    seen = set()

    for image_tag in page_soup.find_all("img"):
        image_url = mobygames_image_url(image_tag)
        if not image_url or image_url.startswith("data:"):
            continue

        full_image_url = urljoin(page_url, image_url)
        if full_image_url in seen:
            continue

        context = mobygames_collect_context(image_tag)
        if not mobygames_art_type_matches(context, art_type, platform):
            continue

        region_score = mobygames_region_score(context)
        if region_score <= 0:
            continue

        seen.add(full_image_url)
        candidates.append((region_score, full_image_url))

    candidates.sort(key=lambda item: item[0], reverse=True)
    return [image_url for _score, image_url in candidates[:12]]


def fetch_mobygames_game_art_options(title: str, platform: str, art_type: str) -> dict:
    if art_type not in {"cover", "spine", "disc", "cart"}:
        raise HTTPException(status_code=400, detail="Invalid art_type. Use cover, disc, spine, or cart.")

    detail_url, detail_soup, resolved_platform, resolved_title = resolve_mobygames_game_detail(title, platform)
    gallery_urls = mobygames_cover_gallery_links(detail_soup, detail_url)
    search_pages = [detail_url, *gallery_urls]

    image_urls: List[str] = []
    for page_url in search_pages:
        page_soup = detail_soup if page_url == detail_url else fetch_mobygames_soup(page_url)
        for image_url in mobygames_extract_art_urls(page_soup, page_url, art_type, resolved_platform):
            if image_url not in image_urls:
                image_urls.append(image_url)

    if not image_urls:
        raise HTTPException(
            status_code=404,
            detail=f"MobyGames did not return an approved NTSC-US {art_type} image for {resolved_title}.",
        )

    data_uri_options: List[str] = []
    for image_url in image_urls:
        try:
            image_data = fetch_image_data_uri(image_url)
        except Exception:
            continue
        if image_data and image_data not in data_uri_options:
            data_uri_options.append(image_data)

    if not data_uri_options:
        raise HTTPException(status_code=502, detail="Could not download approved MobyGames art options.")

    return {
        "title": resolved_title,
        "platform": platform,
        "artType": art_type,
        "options": data_uri_options,
    }


def first_text_from_definition(detail_soup: BeautifulSoup, label: str) -> Optional[str]:
    for term in detail_soup.find_all("dt"):
        if term.get_text(" ", strip=True) != label:
            continue
        definition = term.find_next("dd")
        if not definition:
            return None
        text_parts = [part.get_text(" ", strip=True) for part in definition.find_all("a")]
        if text_parts:
            return ", ".join(part for part in text_parts if part)
        text = definition.get_text(" ", strip=True)
        return text or None
    return None


def section_image_by_region(detail_soup: BeautifulSoup, section_title: str, region: str = "North America") -> Optional[str]:
    images = section_images_by_region(detail_soup, section_title, region)
    return images[0] if images else None


def section_images_by_region(detail_soup: BeautifulSoup, section_title: str, region: str = "North America") -> List[str]:
    target = normalize_launchbox_key(section_title)
    heading = None
    for item in detail_soup.find_all(["h2", "h3"]):
        heading_text = item.get_text(" ", strip=True)
        normalized_heading = normalize_launchbox_key(heading_text)
        if normalized_heading == target:
            heading = item
            break
        if target and (target in normalized_heading or normalized_heading in target):
            heading = item
            break
    if not heading:
        return []
    article = heading.find_parent("article")
    if not article:
        return []
    images = []
    for image in article.find_all("img"):
        image_url = image.get("src")
        if not image_url:
            continue
        images.append((image.get("alt", ""), image_url))
    if not images:
        return []

    region_lower = (region or "").lower().strip()
    preferred = [image_url for alt, image_url in images if region_lower and region_lower in (alt or "").lower()]
    fallback = [image_url for alt, image_url in images if image_url not in preferred]

    ordered = preferred + fallback
    deduped: List[str] = []
    for image_url in ordered:
        if image_url and image_url not in deduped:
            deduped.append(image_url)
    return deduped


def section_image_from_titles(detail_soup: BeautifulSoup, titles: List[str], region: str = "North America") -> Optional[str]:
    images = section_images_from_titles(detail_soup, titles, region, limit=1)
    return images[0] if images else None


def section_images_from_titles(detail_soup: BeautifulSoup, titles: List[str], region: str = "North America", limit: int = 20) -> List[str]:
    collected: List[str] = []
    for title in titles:
        image_urls = section_images_by_region(detail_soup, title, region)
        if not image_urls:
            continue
        for image_url in image_urls:
            if image_url and image_url not in collected:
                collected.append(image_url)
                if len(collected) >= limit:
                    return collected
    return collected


def is_cartridge_platform_name(platform: Optional[str]) -> bool:
    case_type, _preset, _inferred = infer_system_appearance(platform or "", platform or "")
    return case_type == "cartridge"


def launchbox_disc_section_titles(platform: Optional[str]) -> List[str]:
    if is_cartridge_platform_name(platform):
        return [
            "Cart - Front",
            "Cartridge - Front",
            "Cartridge",
            "Cart",
            "Label - Front",
            "Disc",
        ]
    return ["Disc"]


def score_launchbox_candidate(candidate: dict, title: str, platform: str) -> int:
    """Score how well a LaunchBox search candidate matches the given title/platform."""
    title = normalize_launchbox_match_title(title)
    candidate = {**candidate, "title": normalize_launchbox_match_title(candidate["title"])}
    target_title = normalize_launchbox_key(title)
    target_title_loose = normalize_title_for_match(title)
    target_tokens = set(title_tokens(title))
    target_platform = normalize_launchbox_key(platform)

    candidate_title = normalize_launchbox_key(candidate["title"])
    candidate_title_loose = normalize_title_for_match(candidate["title"])
    candidate_tokens = set(title_tokens(candidate["title"]))
    candidate_platform = normalize_launchbox_key(candidate["platform"])
    candidate_score = 0

    if candidate_title and candidate_title == target_title:
        candidate_score += 140
    elif candidate_title and target_title and (target_title in candidate_title or candidate_title in target_title):
        candidate_score += 90

    if target_tokens and candidate_tokens:
        overlap = len(target_tokens.intersection(candidate_tokens))
        union = len(target_tokens.union(candidate_tokens))
        if union:
            candidate_score += int((overlap / union) * 80)

    if target_title_loose and candidate_title_loose:
        similarity = SequenceMatcher(None, target_title_loose, candidate_title_loose).ratio()
        candidate_score += int(similarity * 50)

    if target_platform and candidate_platform and (target_platform in candidate_platform or candidate_platform in target_platform):
        candidate_score += 35
    if candidate["title"].strip().lower() == title.strip().lower():
        candidate_score += 10
    return candidate_score


def normalize_launchbox_match_title(title: str) -> str:
    normalized = normalize_title_for_match(metadata_lookup_title(title))
    numerals = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
    return " ".join(numerals.get(token, token) for token in normalized.split())


def choose_launchbox_candidate(candidates: list, title: str, platform: str) -> dict:
    """Select the best matching candidate from LaunchBox search results.

    Raises HTTPException 404 if no candidate meets the confidence threshold.
    Raises HTTPException 409 if multiple candidates are too close to disambiguate.
    Returns the best matching candidate dict.
    """
    target_title_loose = normalize_launchbox_match_title(title)
    target_platform = normalize_launchbox_key(platform)
    target_numbers = re.findall(r"\b\d+\b", target_title_loose)
    candidates = [
        candidate for candidate in candidates
        if normalize_launchbox_key(candidate.get("platform", ""))
        and (target_platform in normalize_launchbox_key(candidate["platform"])
             or normalize_launchbox_key(candidate["platform"]) in target_platform)
        and (not target_numbers or re.findall(r"\b\d+\b", normalize_launchbox_match_title(candidate["title"])) == target_numbers)
    ]
    if not candidates:
        raise HTTPException(status_code=404, detail=f'LaunchBox could not find "{title}" for {platform}.')

    def score(candidate: dict) -> int:
        return score_launchbox_candidate(candidate, title, platform)

    def is_exact_title_and_platform(candidate: dict) -> bool:
        candidate_title_loose = normalize_launchbox_match_title(candidate.get("title", ""))
        candidate_platform_key = normalize_launchbox_key(candidate.get("platform", ""))
        return (
            bool(candidate_title_loose)
            and candidate_title_loose == target_title_loose
            and bool(candidate_platform_key)
            and (candidate_platform_key in target_platform or target_platform in candidate_platform_key)
        )

    sorted_candidates = sorted(candidates, key=score, reverse=True)
    best_match = sorted_candidates[0]
    best_score = score(best_match)

    # 55 is the minimum meaningful score: a platform-only match tops out at ~45,
    # so a score ≥ 55 requires at least some title relevance.
    if best_score < 55:
        raise HTTPException(status_code=404, detail=f'LaunchBox could not find "{title}" for {platform}.')

    if len(sorted_candidates) > 1:
        second_score = score(sorted_candidates[1])
        best_is_exact = is_exact_title_and_platform(best_match)
        second_is_exact = is_exact_title_and_platform(sorted_candidates[1])

        # If a single candidate has exact title+platform alignment, trust it.
        if best_is_exact and not second_is_exact:
            return best_match

        # A gap < 30 points between the top two candidates means neither stands out
        # clearly enough to auto-select; surface a 409 so the caller can disambiguate.
        if second_score >= 55 and (best_score - second_score) < 30:
            raise HTTPException(
                status_code=409,
                detail=f'LaunchBox found multiple close matches for "{title}". Please be more specific.',
            )

    return best_match


def search_launchbox_candidates(title: str) -> list:
    """Search LaunchBox for candidate games matching the given title.

    Returns a list of dicts with "title", "platform", and "href" keys.
    """
    search_url = f"https://gamesdb.launchbox-app.com/games/results/{quote(title.strip(), safe='')}"
    search_response = requests.get(search_url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    search_response.raise_for_status()
    search_soup = BeautifulSoup(search_response.text, "html.parser")

    candidates = []
    for link in search_soup.find_all("a", href=True):
        href = link.get("href", "")
        if not href.startswith("/games/details/"):
            continue
        heading = link.find("h3")
        if not heading:
            continue
        candidate_title = heading.get_text(" ", strip=True)
        platform_block = link.find("p")
        candidate_platform = platform_block.get_text(" ", strip=True) if platform_block else ""
        candidates.append({
            "title": candidate_title,
            "platform": candidate_platform,
            "href": href,
        })
    return candidates


def resolve_launchbox_game_detail(title: str, platform: str) -> Tuple[str, BeautifulSoup, str, str]:
    lookup_title = metadata_lookup_title(title)
    roman_numbers = {"2": "II", "3": "III", "4": "IV", "5": "V", "6": "VI", "7": "VII", "8": "VIII", "9": "IX"}
    roman_title = re.sub(r"\b[2-9]\b", lambda match: roman_numbers[match.group()], lookup_title)
    queries = list(dict.fromkeys([title, lookup_title, roman_title]))
    for query in queries:
        candidates = search_launchbox_candidates(query)
        try:
            best_match = choose_launchbox_candidate(candidates, lookup_title, platform)
            break
        except HTTPException as exc:
            if exc.status_code != 404 or query == queries[-1]:
                raise

    detail_url = urljoin("https://gamesdb.launchbox-app.com", best_match["href"])
    detail_response = requests.get(detail_url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    detail_response.raise_for_status()
    detail_soup = BeautifulSoup(detail_response.text, "html.parser")
    resolved_platform = first_text_from_definition(detail_soup, "Platform") or best_match["platform"] or platform
    resolved_title = detail_soup.find("h1").get_text(" ", strip=True) if detail_soup.find("h1") else best_match["title"]
    return detail_url, detail_soup, resolved_platform, resolved_title


def normalize_launchbox_detail_url(raw_url: str) -> str:
    candidate = (raw_url or "").strip()
    if not candidate:
        raise HTTPException(status_code=400, detail="LaunchBox URL is required.")

    parsed = urlparse(candidate)
    if not parsed.scheme and not parsed.netloc:
        parsed = urlparse(f"https://{candidate}")

    if parsed.scheme not in {"http", "https"}:
        raise HTTPException(status_code=400, detail="LaunchBox URL must use http or https.")

    host = (parsed.netloc or "").lower()
    if host not in {"gamesdb.launchbox-app.com", "www.gamesdb.launchbox-app.com"}:
        raise HTTPException(status_code=400, detail="URL must point to gamesdb.launchbox-app.com.")

    path = (parsed.path or "").rstrip("/")
    if not path.startswith("/games/details/"):
        raise HTTPException(status_code=400, detail="LaunchBox URL must be a game details page.")

    return f"https://gamesdb.launchbox-app.com{path}"


def parse_launchbox_game_data(detail_url: str, detail_soup: BeautifulSoup, resolved_platform: str, resolved_title: str) -> dict:

    release_date = first_text_from_definition(detail_soup, "Release Date")
    release_date_iso = parse_launchbox_date(release_date)
    year_released = None
    if release_date_iso:
        year_match = re.search(r"(19|20)\d{2}", release_date_iso)
        if year_match:
            year_released = int(year_match.group(0))

    overview_heading = next((item for item in detail_soup.find_all(["h2", "h3"]) if item.get_text(" ", strip=True) == "Overview"), None)
    notes = None
    if overview_heading:
        overview_article = overview_heading.find_parent("article")
        if overview_article:
            overview_parts = [paragraph.get_text(" ", strip=True) for paragraph in overview_article.find_all("p") if paragraph.get_text(" ", strip=True)]
            notes = "\n\n".join(overview_parts) if overview_parts else None

    cover_section_url = section_image_from_titles(detail_soup, ["Box - Front"])
    disc_section_titles = launchbox_disc_section_titles(resolved_platform)
    disc_section_url = section_image_from_titles(detail_soup, disc_section_titles)
    spine_section_url = section_image_from_titles(
        detail_soup,
        [
            "Box - Spine",
            "Box Spine",
            "Spine",
            "Box - Spine (Left)",
            "Box - Spine (Right)",
            "Box - Side",
            "Case - Spine",
        ],
    )

    cover_image = safe_fetch_image_data_uri(urljoin(detail_url, cover_section_url)) if cover_section_url else None
    disc_image = safe_fetch_image_data_uri(urljoin(detail_url, disc_section_url)) if disc_section_url else None
    spine_image = safe_fetch_image_data_uri(urljoin(detail_url, spine_section_url)) if spine_section_url else None

    return {
        "title": resolved_title,
        "platform": resolved_platform,
        "release_date": release_date_iso,
        "year_released": year_released,
        "rating": first_text_from_definition(detail_soup, "ESRB"),
        "players": first_text_from_definition(detail_soup, "Max Players"),
        "cooperative": first_text_from_definition(detail_soup, "Cooperative"),
        "publishers": [entry for entry in (first_text_from_definition(detail_soup, "Publishers") or "").split(",") if entry.strip()],
        "gameGenres": [entry for entry in (first_text_from_definition(detail_soup, "Genre") or "").split(",") if entry.strip()],
        "notes": notes,
        "coverImage": cover_image,
        "spineImage": spine_image,
        "discImage": disc_image,
    }


def fetch_launchbox_game_data_from_url(launchbox_url: str, fallback_platform: str, fallback_title: str) -> dict:
    detail_url = normalize_launchbox_detail_url(launchbox_url)
    detail_response = requests.get(detail_url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    detail_response.raise_for_status()
    detail_soup = BeautifulSoup(detail_response.text, "html.parser")

    resolved_platform = first_text_from_definition(detail_soup, "Platform") or fallback_platform
    resolved_title = detail_soup.find("h1").get_text(" ", strip=True) if detail_soup.find("h1") else fallback_title
    return parse_launchbox_game_data(detail_url, detail_soup, resolved_platform, resolved_title)


def fetch_launchbox_game_data(title: str, platform: str) -> dict:
    detail_url, detail_soup, resolved_platform, resolved_title = resolve_launchbox_game_detail(title, platform)
    return parse_launchbox_game_data(detail_url, detail_soup, resolved_platform, resolved_title)


def fetch_launchbox_game_art_options(title: str, platform: str, art_type: str) -> dict:
    detail_url, detail_soup, resolved_platform, resolved_title = resolve_launchbox_game_detail(title, platform)

    if art_type == "cover":
        section_titles = ["Box - Front"]
    elif art_type == "spine":
        section_titles = [
            "Box - Spine",
            "Box Spine",
            "Spine",
            "Box - Spine (Left)",
            "Box - Spine (Right)",
            "Box - Side",
            "Case - Spine",
        ]
    elif art_type == "disc":
        section_titles = launchbox_disc_section_titles(resolved_platform)
    elif art_type == "cart":
        section_titles = [
            "Cart - Front",
            "Cartridge - Front",
            "Cartridge",
            "Cart",
            "Label - Front",
        ]
    else:
        raise HTTPException(status_code=400, detail="Invalid art_type. Use cover, disc, spine, or cart.")

    section_urls = section_images_from_titles(detail_soup, section_titles, limit=24)

    if art_type in {"disc", "cart"} and is_cartridge_platform_name(resolved_platform) and not section_urls:
        section_urls = section_images_from_titles(detail_soup, ["Box - Front"], limit=24)

    if art_type == "spine" and not section_urls:
        section_urls = section_images_from_titles(detail_soup, ["Box - Front"], limit=24)

    if not section_urls:
        raise HTTPException(status_code=404, detail="No LaunchBox art options found for that category.")

    data_uri_options: List[str] = []
    for section_url in section_urls:
        image_url = urljoin(detail_url, section_url)
        try:
            image_data = fetch_image_data_uri(image_url)
        except Exception:
            continue
        if image_data and image_data not in data_uri_options:
            data_uri_options.append(image_data)

    if not data_uri_options:
        raise HTTPException(status_code=502, detail="Could not download LaunchBox art options.")

    return {
        "title": resolved_title,
        "platform": resolved_platform,
        "artType": art_type,
        "options": data_uri_options,
    }


SYSTEM_LOGO_SOURCE_URLS: Dict[str, str] = {
    "ps2": "https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg",
    "playstation2": "https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg",
    "ps3": "https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg",
    "playstation3": "https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg",
    "ps4": "https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg",
    "playstation4": "https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg",
    "nintendods": "https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg",
    "nds": "https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg",
    "nintendo3ds": "https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg",
    "3ds": "https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg",
    "wii": "https://upload.wikimedia.org/wikipedia/commons/b/bc/Wii.svg",
    "xbox": "https://upload.wikimedia.org/wikipedia/commons/0/06/Xbox_wordmark.svg",
    "xbox360": "https://upload.wikimedia.org/wikipedia/commons/1/1b/Xbox_360_logo.svg",
}


def fetch_system_logo_data(name: str) -> dict:
    normalized_name = normalize_launchbox_key(name)
    if not normalized_name:
        raise HTTPException(status_code=400, detail="System name is required.")

    logo_url = SYSTEM_LOGO_SOURCE_URLS.get(normalized_name)
    if not logo_url:
        for key, candidate_url in SYSTEM_LOGO_SOURCE_URLS.items():
            if key in normalized_name or normalized_name in key:
                logo_url = candidate_url
                break

    if not logo_url:
        raise HTTPException(
            status_code=404,
            detail="No known logo source for that system yet. You can still upload a logo manually.",
        )

    try:
        logo_image = fetch_image_data_uri(logo_url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch system logo image: {exc}") from exc

    if not logo_image:
        raise HTTPException(status_code=404, detail="System logo image could not be loaded.")

    return {
        "name": name,
        "logoImage": logo_image,
    }


def media_item_to_game_data(item: MediaItem) -> dict:
    def split_csv(value: Optional[str]) -> List[str]:
        if not value:
            return []
        return [entry.strip() for entry in value.split(",") if entry.strip()]

    return {
        "title": item.title,
        "platform": item.platform,
        "release_date": item.release_date,
        "year_released": item.year_released,
        "rating": item.rating,
        "players": str(item.players) if item.players is not None else None,
        "cooperative": item.cooperative,
        "publishers": split_csv(item.publisher),
        "gameGenres": split_csv(item.genres or item.genre),
        "notes": item.notes,
        "coverImage": item.cover_image,
        "spineImage": item.spine_image,
        "discImage": item.disc_image,
    }


def find_cached_game_item(session: Session, title: str, platform: str, item_id: Optional[int]) -> Optional[MediaItem]:
    if item_id is not None:
        item = session.get(MediaItem, item_id)
        if item and item.category == "Games":
            return item
        return None

    title_key = normalize_launchbox_key(title)
    platform_key = normalize_launchbox_key(platform)
    items = session.exec(select(MediaItem).where(MediaItem.category == "Games")).all()
    for item in items:
        if normalize_launchbox_key(item.title or "") == title_key and normalize_launchbox_key(item.platform or "") == platform_key:
            return item
    return None


def require_admin(authorization: Optional[str]) -> None:
    admin_auth.require_admin(authorization)


def normalize_system_id_slug(value: str) -> str:
    """Slugify a proposed system id (lowercase, non-alphanumeric runs -> '-').

    Prevents punctuation-heavy names from breaking `/api/systems/{system_id}`
    routes on update/delete/reorder.
    """
    return re.sub(r"[^a-z0-9]+", "-", (value or "").strip().lower()).strip("-")


DEFAULT_SYSTEMS = [
    {"system_id": "3ds", "name": "Nintendo 3DS", "short_name": "3DS", "logo": "3DS",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/8/89/Nintendo_3DS_logo.svg", "case_type": "cartridge", "appearance_preset": "3ds"},
    {"system_id": "nds", "name": "Nintendo DS", "short_name": "NDS", "logo": "NDS",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/a/af/Nintendo_DS_Logo.svg", "case_type": "cartridge", "appearance_preset": "nds"},
    {"system_id": "ps2", "name": "PlayStation 2", "short_name": "PS2", "logo": "PS2",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/7/76/PlayStation_2_logo.svg", "case_type": "disc", "appearance_preset": "ps2"},
    {"system_id": "ps3", "name": "PlayStation 3", "short_name": "PS3", "logo": "PS3",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/d/dc/PlayStation_3_logo.svg", "case_type": "disc", "appearance_preset": "ps3"},
    {"system_id": "ps4", "name": "PlayStation 4", "short_name": "PS4", "logo": "PS4",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/8/87/PlayStation_4_logo_and_wordmark.svg", "case_type": "disc", "appearance_preset": "ps4"},
    {"system_id": "wii", "name": "Wii", "short_name": "Wii", "logo": "Wii",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/b/bc/Wii.svg", "case_type": "disc", "appearance_preset": "wii"},
    {"system_id": "xbox", "name": "Xbox", "short_name": "XBX", "logo": "XBX",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/0/06/Xbox_wordmark.svg", "case_type": "disc", "appearance_preset": "xbox"},
    {"system_id": "xbox360", "name": "Xbox 360", "short_name": "360", "logo": "360",
     "logo_url": "https://upload.wikimedia.org/wikipedia/commons/1/1b/Xbox_360_logo.svg", "case_type": "disc", "appearance_preset": "xbox360"},
]
DEFAULT_SYSTEM_IDS = {system["system_id"] for system in DEFAULT_SYSTEMS}


def ensure_systems() -> None:
    """Initialize default gaming systems unless they were deliberately removed."""
    with Session(engine) as session:
        removed_ids = set(session.exec(select(RemovedDefaultSystem.system_id)).all())
        for order, system_data in enumerate(DEFAULT_SYSTEMS):
            if system_data["system_id"] in removed_ids:
                continue
            existing = session.exec(select(GameSystem).where(GameSystem.system_id == system_data["system_id"])).first()
            if not existing:
                logo_image_data = None
                try:
                    logo_image_data = fetch_image_data_uri(system_data["logo_url"])
                except Exception:
                    pass  # If fetching fails, just leave logo_image as None

                system = GameSystem(
                    system_id=system_data["system_id"],
                    name=system_data["name"],
                    short_name=system_data["short_name"],
                    logo=system_data["logo"],
                    logo_image=logo_image_data,
                    case_type=system_data["case_type"],
                    appearance_preset=system_data["appearance_preset"],
                    is_cartridge_inferred=False,
                    display_order=order,
                )
                session.add(system)
        session.commit()


def svg_data_uri(svg: str) -> str:
        return f"data:image/svg+xml;utf8,{quote(svg)}"


def make_case_cover_art(label: str, accent: str, accent_dark: str) -> str:
        svg = f"""
<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 720 1080'>
    <defs>
        <linearGradient id='bg' x1='0' y1='0' x2='1' y2='1'>
            <stop offset='0%' stop-color='{accent}'/>
            <stop offset='100%' stop-color='{accent_dark}'/>
        </linearGradient>
    </defs>
    <rect width='720' height='1080' fill='url(#bg)'/>
    <rect x='34' y='34' width='652' height='1012' rx='26' fill='none' stroke='rgba(255,255,255,0.42)' stroke-width='6'/>
    <text x='360' y='450' fill='white' font-family='Arial, sans-serif' font-size='90' font-weight='700' text-anchor='middle'>CASE FIT</text>
    <text x='360' y='565' fill='white' font-family='Arial, sans-serif' font-size='80' font-weight='700' text-anchor='middle'>{label}</text>
    <text x='360' y='662' fill='rgba(255,255,255,0.92)' font-family='Arial, sans-serif' font-size='44' font-weight='600' text-anchor='middle'>ICON SCALE TEST</text>
</svg>
""".strip()
        return svg_data_uri(svg)


def make_case_spine_art(label: str, accent: str, accent_dark: str) -> str:
        svg = f"""
<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 140 1080'>
    <defs>
        <linearGradient id='spine' x1='0' y1='0' x2='0' y2='1'>
            <stop offset='0%' stop-color='{accent}'/>
            <stop offset='100%' stop-color='{accent_dark}'/>
        </linearGradient>
    </defs>
    <rect width='140' height='1080' fill='url(#spine)'/>
    <rect x='12' y='12' width='116' height='1056' rx='14' fill='none' stroke='rgba(255,255,255,0.34)' stroke-width='4'/>
    <text x='70' y='540' fill='white' font-family='Arial, sans-serif' font-size='52' font-weight='700' text-anchor='middle' transform='rotate(-90 70 540)'>{label}</text>
</svg>
""".strip()
        return svg_data_uri(svg)


def make_disc_or_cartridge_art(label: str, accent: str, accent_dark: str, cartridge: bool) -> str:
        if cartridge:
                svg = f"""
<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 440 540'>
    <defs>
        <linearGradient id='cart' x1='0' y1='0' x2='1' y2='1'>
            <stop offset='0%' stop-color='{accent}'/>
            <stop offset='100%' stop-color='{accent_dark}'/>
        </linearGradient>
    </defs>
    <rect width='440' height='540' rx='24' fill='url(#cart)'/>
    <rect x='22' y='22' width='396' height='496' rx='16' fill='none' stroke='rgba(255,255,255,0.42)' stroke-width='5'/>
    <text x='220' y='280' fill='white' font-family='Arial, sans-serif' font-size='62' font-weight='700' text-anchor='middle'>{label}</text>
</svg>
""".strip()
                return svg_data_uri(svg)

        svg = f"""
<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 640 640'>
    <defs>
        <radialGradient id='disc' cx='35%' cy='30%' r='70%'>
            <stop offset='0%' stop-color='{accent}'/>
            <stop offset='100%' stop-color='{accent_dark}'/>
        </radialGradient>
    </defs>
    <circle cx='320' cy='320' r='312' fill='url(#disc)'/>
    <circle cx='320' cy='320' r='88' fill='rgba(0,0,0,0.36)'/>
    <text x='320' y='540' fill='white' font-family='Arial, sans-serif' font-size='58' font-weight='700' text-anchor='middle'>{label}</text>
</svg>
""".strip()
        return svg_data_uri(svg)


def ensure_console_test_games() -> None:
        presets = [
                {"platform": "PlayStation 2", "short": "PS2", "accent": "#2a49c8", "accent_dark": "#121a52", "cartridge": False},
                {"platform": "PlayStation 3", "short": "PS3", "accent": "#1f5ec6", "accent_dark": "#12264f", "cartridge": False},
                {"platform": "PlayStation 4", "short": "PS4", "accent": "#0f55aa", "accent_dark": "#0b1e3f", "cartridge": False},
                {"platform": "Nintendo DS", "short": "NDS", "accent": "#535a69", "accent_dark": "#1f2330", "cartridge": True},
                {"platform": "Nintendo 3DS", "short": "3DS", "accent": "#b3262d", "accent_dark": "#4f1215", "cartridge": True},
                {"platform": "Wii", "short": "WII", "accent": "#9ca7b8", "accent_dark": "#4b5665", "cartridge": False},
                {"platform": "Xbox", "short": "XBOX", "accent": "#2f9d44", "accent_dark": "#144920", "cartridge": False},
                {"platform": "Xbox 360", "short": "360", "accent": "#4ea95f", "accent_dark": "#244d2c", "cartridge": False},
        ]

        with Session(engine) as session:
                existing_platforms = {
                        platform
                        for platform in session.exec(
                                select(MediaItem.platform).where(MediaItem.category == "Games")
                        ).all()
                        if platform
                }

                created_any = False
                for preset in presets:
                        platform = preset["platform"]
                        if platform in existing_platforms:
                                continue

                        label = preset["short"]
                        cover = make_case_cover_art(label, preset["accent"], preset["accent_dark"])
                        spine = make_case_spine_art(label, preset["accent"], preset["accent_dark"])
                        disc = make_disc_or_cartridge_art(label, preset["accent"], preset["accent_dark"], preset["cartridge"])

                        item = MediaItem(
                                title=f"{platform} Case Fit Test",
                                category="Games",
                                platform=platform,
                                genre="Action",
                                genres="Action",
                                year_released=2006,
                                rating="E",
                                players=1,
                                cooperative="No",
                                publisher="PS2 Media Library",
                                notes="Auto-generated QA entry for verifying per-console case, spine, and cover scaling.",
                                cover_image=cover,
                                spine_image=spine,
                                disc_image=disc,
                        )
                        session.add(item)
                        created_any = True

                if created_any:
                        session.commit()


def refresh_due_price_data(limit: int = PRICE_REFRESH_BATCH_SIZE, force: bool = False) -> int:
    global _pricing_refresh_cursor
    updated_count = 0
    attempted_count = 0
    with _pricing_refresh_lock, Session(engine) as session:
        items = session.exec(
            select(MediaItem)
            .where((MediaItem.category == "Games") | (MediaItem.category == "Music"))
            .order_by(MediaItem.id)
        ).all()

        for index, item in enumerate(items):
            if item.id == _pricing_refresh_cursor:
                items = items[index + 1:] + items[:index + 1]
                break

        for item in items:
            if attempted_count >= limit:
                break
            if item.category == "Games" and not (
                (ebay_configured() or PRICE_AUTO_REFRESH_GAMES) and (item.platform or "").strip()
            ):
                continue
            if item.category == "Music" and not (item.artist or "").strip():
                continue

            if not force and not is_price_refresh_due(item.price_last_fetched_at):
                continue
            if pricing_provider_blocked(item.category):
                continue

            _pricing_refresh_cursor = item.id
            attempted_count += 1
            try:
                if fetch_and_store_price_data_for_item(item, force=True):
                    session.add(item)
                    record_item_price_history(session, f"media:{item.id}", item)
                    session.commit()
                    updated_count += 1
            except Exception as exc:
                logger.warning("Price refresh failed for item %s: %s", item.id, exc)
                session.rollback()

    return updated_count


def pricing_refresh_scheduler_loop() -> None:
    while True:
        try:
            refresh_due_price_data()
        except Exception as exc:
            logger.warning("Scheduled monthly price refresh cycle failed: %s", exc)
        time.sleep(PRICE_REFRESH_INTERVAL_SECONDS)


def start_pricing_refresh_scheduler() -> None:
    global _pricing_scheduler_started
    if _pricing_scheduler_started or not ENABLE_PRICE_AUTO_REFRESH:
        return
    _pricing_scheduler_started = True
    thread = threading.Thread(target=pricing_refresh_scheduler_loop, daemon=True, name="pricing-refresh-scheduler")
    thread.start()


def process_next_price_job() -> bool:
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        jobs = session.exec(
            select(PriceJob, MediaItem)
            .outerjoin(MediaItem, MediaItem.id == PriceJob.item_id)
            .where(PriceJob.status == "queued")
            .order_by(PriceJob.item_id)
        ).all()
        job = None
        item = None
        for queued_job, queued_item in jobs:
            if queued_item is None or not pricing_provider_blocked(queued_item.category):
                job = queued_job
                item = queued_item
                break
        if not job:
            session.commit()
            return False
        if item is None:
            session.delete(job)
            session.commit()
            return True
        snapshot = item.dict()
        job.status = "running"
        job.message = None
        session.add(job)
        session.commit()

    candidate = MediaItem(**snapshot)
    message = None
    failure_reason = None
    deferred = False
    try:
        if not fetch_and_store_price_data_for_item(candidate, force=True):
            message = "No price was available from the provider."
            failure_reason = "no_price"
    except PricingProviderUnavailable as exc:
        logger.warning("Price enrichment deferred for item %s: %s", snapshot["id"], exc.detail)
        if exc.challenged:
            message = exc.detail
            failure_reason = "provider_challenge"
        else:
            message = "The price provider is temporarily unavailable; the job will retry after its cooldown."
            deferred = True
    except Exception:
        logger.exception("Price enrichment failed for item %s", snapshot["id"])
        message = "The price provider failed. Retry when it is available."
        failure_reason = "provider_error"

    event = None
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        job = session.get(PriceJob, snapshot["id"])
        item = session.get(MediaItem, snapshot["id"])
        if not job or job.status != "running":
            session.commit()
            return True
        if item is None:
            session.delete(job)
        elif any(
            getattr(item, field) != snapshot[field]
            for field in ("title", "category", "platform", "artist", "notes", "price_data_json", "price_last_fetched_at")
        ):
            job.status = "superseded"
            job.message = "The item changed before the price lookup completed."
            session.add(job)
            event = {"event": "price_job.superseded", "item_id": snapshot["id"]}
        elif deferred:
            job.status = "queued"
            job.message = message
            session.add(job)
        elif message:
            job.status = "failed"
            job.message = message
            session.add(job)
            event = {"event": "price_job.failed", "item_id": snapshot["id"], "reason": failure_reason}
        else:
            item.price_data_json = candidate.price_data_json
            item.price_last_fetched_at = candidate.price_last_fetched_at
            job.status = "done"
            job.message = None
            session.add(item)
            session.add(job)
            record_item_price_history(session, f"media:{item.id}", item)
        session.commit()
    if event:
        logger.warning("%s", json.dumps(event))
    return True


def recover_price_jobs() -> None:
    with Session(engine) as session:
        jobs = session.exec(select(PriceJob).where(PriceJob.status == "running")).all()
        for job in jobs:
            job.status = "queued"
            session.add(job)
        session.commit()
    if jobs:
        logger.warning("%s", json.dumps({"event": "price_jobs.recovered", "count": len(jobs)}))


def price_job_loop() -> None:
    needs_recovery = False
    while True:
        try:
            if needs_recovery:
                recover_price_jobs()
                needs_recovery = False
            if process_next_price_job():
                continue
        except Exception:
            logger.exception("%s", json.dumps({"event": "price_job.worker_error"}))
            needs_recovery = True
        time.sleep(5)


_price_job_worker: Optional[threading.Thread] = None


def start_price_job_worker() -> None:
    global _price_job_worker
    if _price_job_worker is not None or not ENABLE_PRICE_AUTO_REFRESH:
        return
    recover_price_jobs()
    worker = threading.Thread(target=price_job_loop, daemon=True, name="price-job-worker")
    worker.start()
    _price_job_worker = worker


def run_price_maintenance() -> None:
    """Drop price records past the retention period and note today's collection value."""
    now = utc_now()
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        removed = purge_old_price_data(session, now.date())
        snapshot_collection_value(session, now.strftime("%Y-%m-%d"))
        session.commit()
    if removed:
        logger.info("Removed %s price record(s) older than one year.", removed)


def price_maintenance_loop() -> None:
    while True:
        try:
            run_price_maintenance()
        except Exception:
            logger.exception("Price maintenance failed")
        time.sleep(24 * 60 * 60)


_price_maintenance_started = False


def start_price_maintenance() -> None:
    global _price_maintenance_started
    if _price_maintenance_started:
        return
    _price_maintenance_started = True
    threading.Thread(target=price_maintenance_loop, daemon=True, name="price-maintenance").start()


@app.on_event("startup")
def on_startup() -> None:
    if not ADMIN_PASSWORD.strip():
        raise RuntimeError("ADMIN_PASSWORD must be configured before starting the API")
    check_schema_compatibility()
    create_db_and_tables()
    run_schema_migrations()
    # Continue normalizing older entries created by clients that omit genres.
    ensure_genres_column()
    ensure_systems()
    start_price_job_worker()
    start_pricing_refresh_scheduler()
    start_price_maintenance()


@app.get("/api/health")
def health() -> dict:
    with Session(engine) as session:
        session.exec(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/api/admin/price-jobs")
def list_price_jobs(authorization: Optional[str] = Header(default=None)) -> List[PriceJob]:
    require_admin(authorization)
    with Session(engine) as session:
        return session.exec(select(PriceJob).where(PriceJob.status != "done").order_by(PriceJob.item_id)).all()


@app.get("/api/admin/price-job-status")
def price_job_status(response: Response, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    if not ENABLE_PRICE_AUTO_REFRESH:
        worker = "disabled"
    elif _price_job_worker is not None and _price_job_worker.is_alive():
        worker = "running"
    else:
        worker = "stopped"
    with Session(engine) as session:
        jobs = session.exec(select(PriceJob).where(PriceJob.status != "done").order_by(PriceJob.item_id)).all()
    response.headers["Cache-Control"] = "no-store"
    return {"worker": worker, "jobs": jobs}


@app.get("/api/collection/overview")
def collection_overview(response: Response) -> dict:
    return collection.collection_overview(engine, response)


@app.get("/api/collection/index", response_model=List[collection.CollectionIndexItem])
def collection_index(category: Literal["Games", "Music"], platform: Optional[str] = None) -> Response:
    return collection.collection_index(engine, category, platform)


@app.get("/api/collection/page", response_model=List[MediaItem])
def collection_page(ids: List[int] = Query(...)) -> Response:
    return collection.collection_page(engine, ids)


@app.post("/api/admin/price-jobs/{item_id}/retry")
def retry_price_job(item_id: int, authorization: Optional[str] = Header(default=None)) -> PriceJob:
    require_admin(authorization)
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        job = session.get(PriceJob, item_id)
        if not job or not session.get(MediaItem, item_id):
            raise HTTPException(status_code=404, detail="Price job not found")
        if job.status not in {"failed", "superseded"}:
            raise HTTPException(status_code=409, detail="Price job is not ready to retry")
        job.status = "queued"
        job.message = None
        session.add(job)
        session.commit()
        session.refresh(job)
        return job


@app.get("/api/media", response_model=Union[List[MediaItem], MediaPage])
def read_media(
    category: Optional[str] = None,
    platform: Optional[str] = None,
    genre: Optional[str] = None,
    year_min: Optional[int] = None,
    year_max: Optional[int] = None,
    players: Optional[int] = None,
    search: Optional[str] = None,
    prefer: Optional[str] = Header(default=None),
    after_id: Optional[int] = Query(default=None, ge=0),
    through_id: Optional[int] = Query(default=None, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
) -> Response:
    return collection.read_media(
        engine, category, platform, genre, year_min, year_max, players, search,
        prefer, after_id, through_id, page_size,
    )


@app.get("/api/media/{item_id}/artwork/{field}")
def read_media_artwork(item_id: int, field: Literal["cover_image", "spine_image", "disc_image"]) -> Response:
    return collection.read_media_artwork(engine, item_id, field)


@app.get("/api/media/{item_id}", response_model=MediaItem)
def read_media_item(item_id: int) -> MediaItem:
    with Session(engine) as session:
        item = session.get(MediaItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media item not found")
        return item


@app.post("/api/media/{item_id}/share-link")
def create_media_share_link(item_id: int) -> dict:
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        if not session.get(MediaItem, item_id):
            raise HTTPException(status_code=404, detail="Media item not found")
        link = session.exec(select(MediaShareLink).where(MediaShareLink.item_id == item_id)).first()
        if not link:
            link = MediaShareLink(token=uuid4().hex, item_id=item_id)
            session.add(link)
            session.commit()
        return {"token": link.token}


@app.get("/api/shared-media/{token}", response_model=MediaItem)
def read_shared_media(token: str, response: Response) -> MediaItem:
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise HTTPException(
            status_code=404, detail="Shared item not found", headers={"Cache-Control": "no-store"}
        )
    with Session(engine) as session:
        item = session.exec(
            select(MediaItem).join(MediaShareLink, MediaShareLink.item_id == MediaItem.id)
            .where(MediaShareLink.token == token)
        ).first()
        if not item:
            raise HTTPException(
                status_code=404, detail="Shared item not found", headers={"Cache-Control": "no-store"}
            )
        response.headers["Cache-Control"] = "no-store"
        return item


@app.post("/api/admin/login")
def admin_login(payload: AdminLoginRequest, request: Request) -> dict:
    client = request.client.host if request.client else "unknown"
    return {"token": admin_auth.login(payload.password, ADMIN_PASSWORD, client)}


@app.post("/api/admin/logout")
def admin_logout(authorization: Optional[str] = Header(default=None)) -> dict:
    admin_auth.logout(authorization)
    return {"success": True}

@app.post("/api/media", response_model=MediaItem)
def create_media_item(item: MediaItem, authorization: Optional[str] = Header(default=None)) -> MediaItem:
    require_admin(authorization)
    with Session(engine) as session:
        session.add(item)
        session.flush()
        if not item.price_data_json:
            session.add(PriceJob(item_id=item.id))
        session.commit()
        session.refresh(item)
        return item


@app.post("/api/wishlist/transfers/media", response_model=MediaItem)
def transfer_wishlist_media(
    transfer: WishlistMediaTransfer, authorization: Optional[str] = Header(default=None)
) -> MediaItem:
    require_admin(authorization)
    item = transfer.item
    expected_category = "Games" if transfer.wishlistKind == "games" else "Music"
    if not transfer.wishlistId.strip() or item.id is not None or item.category != expected_category:
        raise HTTPException(status_code=422, detail="Invalid wish list transfer.")

    record_key = (transfer.wishlistKind, transfer.wishlistId)
    with Session(engine) as session:
        if session.get(WishlistTransferRecord, record_key):
            raise HTTPException(status_code=409, detail="This wish list entry was already transferred. Check the library.")

    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        if session.get(WishlistTransferRecord, record_key):
            raise HTTPException(status_code=409, detail="This wish list entry was already transferred. Check the library.")
        session.add(item)
        session.flush()
        if not item.price_data_json:
            session.add(PriceJob(item_id=item.id))
        session.add(WishlistTransferRecord(wishlist_kind=transfer.wishlistKind, wishlist_id=transfer.wishlistId))
        move_price_history(session, f"wishlist:{transfer.wishlistId}", f"media:{item.id}")
        session.commit()
        session.refresh(item)
        return item

@app.put("/api/media/{item_id}", response_model=MediaItem)
def update_media_item(item_id: int, updated: MediaItem, authorization: Optional[str] = Header(default=None)) -> MediaItem:
    require_admin(authorization)
    with Session(engine) as session:
        item = session.get(MediaItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media item not found")
        item_data = updated.dict(exclude_unset=True)
        if "id" in item_data and item_data["id"] != item_id:
            raise HTTPException(status_code=422, detail="Media item ID cannot be changed")
        item_data.pop("id", None)
        for key, value in item_data.items():
            setattr(item, key, value)
        session.add(item)
        session.commit()
        session.refresh(item)
        return item

@app.delete("/api/media/{item_id}")
def delete_media_item(item_id: int, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        item = session.get(MediaItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media item not found")
        job = session.get(PriceJob, item_id)
        if job:
            session.delete(job)
        link = session.exec(select(MediaShareLink).where(MediaShareLink.item_id == item_id)).first()
        if link:
            session.delete(link)
        delete_price_history(session, f"media:{item_id}")
        session.delete(item)
        session.commit()
        return {"success": True}

@app.get("/api/filters")
def get_filters() -> dict:
    with Session(engine) as session:
        categories = session.exec(
            select(MediaItem.category).distinct().order_by(MediaItem.category)
        ).all()
        platforms = session.exec(
            select(MediaItem.platform).distinct().order_by(MediaItem.platform)
        ).all()
        genres = session.exec(
            select(MediaItem.genre).distinct().order_by(MediaItem.genre)
        ).all()
        extra_genres = session.exec(
            select(MediaItem.genres).distinct().order_by(MediaItem.genres)
        ).all()
        years = session.exec(
            select(MediaItem.year_released).distinct().order_by(MediaItem.year_released)
        ).all()
        genre_values = sorted(
            {
                genre.strip()
                for value in [*genres, *extra_genres]
                if value
                for genre in value.split(",")
                if genre.strip()
            }
        )
        return {
            "categories": categories,
            "platforms": platforms,
            "genres": genre_values,
            "years": sorted([year for year in years if year is not None]),
        }


LAUNCHBOX_SEARCH_MAX_RESULTS = 15


def rank_launchbox_search_results(title: str, platform: str, limit: int = LAUNCHBOX_SEARCH_MAX_RESULTS) -> List[dict]:
    """Return a ranked, deduplicated LaunchBox candidate list for picker UIs."""
    candidates = search_launchbox_candidates(title)
    ranked = sorted(candidates, key=lambda candidate: score_launchbox_candidate(candidate, title, platform), reverse=True)

    results = []
    seen = set()
    for candidate in ranked:
        launchbox_url = urljoin("https://gamesdb.launchbox-app.com", candidate["href"])
        dedupe_key = (candidate["title"], candidate["platform"])
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        results.append({
            "title": candidate["title"],
            "platform": candidate["platform"],
            "launchbox_url": launchbox_url,
        })
        if len(results) >= limit:
            break

    return results


@app.post("/api/launchbox/search")
def search_launchbox_games(payload: LaunchboxSearchRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    title = payload.title.strip()
    platform = (payload.platform or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="Game title is required.")

    return {"results": rank_launchbox_search_results(title, platform)}



@app.post("/api/launchbox/game-data")
def fetch_game_data(payload: LaunchboxGameDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    title = payload.title.strip()
    platform = payload.platform.strip()
    launchbox_url = (payload.launchbox_url or "").strip()
    if not title or not platform:
        raise HTTPException(status_code=400, detail="Game title and platform are required.")

    cached_item: Optional[MediaItem] = None
    if not launchbox_url:
        with Session(engine) as session:
            cached_item = find_cached_game_item(session, title, platform, payload.item_id)
            if cached_item and cached_item.cover_image and cached_item.disc_image and cached_item.spine_image:
                data = media_item_to_game_data(cached_item)
                data["data_source"] = "cache"
                return data

    if launchbox_url:
        fetched = fetch_launchbox_game_data_from_url(launchbox_url, platform, title)
        lb_completeness = launchbox_completeness_from_payload(fetched, platform)
        fetched["launchbox_completeness"] = lb_completeness
        unavailable_resources = launchbox_unavailable_resources(lb_completeness, platform)
        fetched["launchbox_unavailable_resources"] = unavailable_resources
        fetched["launchbox_status"] = launchbox_unavailable_status_message(unavailable_resources, platform)
        fetched = apply_cover_priority(title, platform, fetched)
        fetched["data_source"] = "launchbox"
    else:
        fetched = fetch_game_data_with_fallback(title, platform)

    if payload.item_id is not None:
        with Session(engine) as session:
            item_to_update = find_cached_game_item(session, title, platform, payload.item_id)
            if item_to_update:
                apply_fetched_game_data_to_item(item_to_update, fetched)

                session.add(item_to_update)
                session.commit()
                session.refresh(item_to_update)
                data = media_item_to_game_data(item_to_update)
                data["data_source"] = fetched.get("data_source", "launchbox")
                data["is_partial_fallback"] = bool(fetched.get("is_partial_fallback"))
                data["completeness"] = fetched.get("completeness")
                data["launchbox_completeness"] = fetched.get("launchbox_completeness")
                data["launchbox_unavailable_resources"] = fetched.get("launchbox_unavailable_resources", [])
                data["launchbox_status"] = fetched.get("launchbox_status", "")
                return data

    fetched["launchbox_completeness"] = fetched.get("launchbox_completeness")
    fetched["launchbox_unavailable_resources"] = fetched.get("launchbox_unavailable_resources", [])
    fetched["launchbox_status"] = fetched.get("launchbox_status", "")
    return fetched


@app.post("/api/refresh-game/{item_id}")
def refresh_game_data(item_id: int, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)

    with Session(engine) as session:
        item = session.get(MediaItem, item_id)
        if not item or item.category != "Games":
            raise HTTPException(status_code=404, detail="Game item not found")

        if not item.title or not item.platform:
            raise HTTPException(status_code=400, detail="Game must have title and platform to refresh data")

        fetched = fetch_game_data_with_fallback(item.title, item.platform)
        apply_fetched_game_data_to_item(item, fetched)

        session.add(item)
        session.commit()
        session.refresh(item)

        data = media_item_to_game_data(item)
        data["data_source"] = fetched.get("data_source", "launchbox")
        data["is_partial_fallback"] = bool(fetched.get("is_partial_fallback"))
        data["completeness"] = fetched.get("completeness")
        data["launchbox_completeness"] = fetched.get("launchbox_completeness")
        data["launchbox_unavailable_resources"] = fetched.get("launchbox_unavailable_resources", [])
        data["launchbox_status"] = fetched.get("launchbox_status", "")
        return data


@app.api_route("/api/pricing/fetch/{item_id}", methods=["GET", "POST"], response_model=MediaItem)
def fetch_item_price_data(
    item_id: int,
    payload: Optional[WishlistPriceFetchRequest] = Body(default=None),
    authorization: Optional[str] = Header(default=None),
) -> MediaItem:
    require_admin(authorization)
    product_url = payload.product_url if payload else None
    release_id = payload.release_id if payload else None

    with Session(engine) as session:
        item = session.get(MediaItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media item not found")
        if item.category not in {"Games", "Music"}:
            raise HTTPException(status_code=400, detail="Price data is only available for game and music items")

        try:
            fetched = fetch_selected_price_data(item, product_url, release_id)
            if fetched:
                apply_price_data_to_item(item, fetched)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Could not fetch price data: {exc}") from exc

        if not fetched:
            raise HTTPException(status_code=404, detail=no_price_match_message(item.category))

        session.add(item)
        record_item_price_history(session, f"media:{item.id}", item)
        session.commit()
        session.refresh(item)
        return item


@app.post("/api/pricing/fetch-wishlist", response_model=MediaItem)
def fetch_wishlist_item_price_data(
    request: WishlistPriceFetchRequest,
    authorization: Optional[str] = Header(default=None),
) -> MediaItem:
    require_admin(authorization)

    title = request.title.strip()
    category = request.category.strip()
    platform = (request.platform or "").strip() or None
    artist = (request.artist or "").strip() or None

    if not title:
        raise HTTPException(status_code=400, detail="Title is required")
    if category not in {"Games", "Music"}:
        raise HTTPException(status_code=400, detail="Price data is only available for game and music items")
    if category == "Games" and not platform:
        raise HTTPException(status_code=400, detail="Platform is required to fetch game price data")
    if category == "Music" and not artist:
        raise HTTPException(status_code=400, detail="Artist is required to fetch music price data")

    item = MediaItem(
        title=title, category=category, platform=platform, artist=artist, genre="", notes=request.notes,
        owned_edition=request.owned_edition, price_data_json=request.price_data_json,
    )
    try:
        fetched = fetch_selected_price_data(item, request.product_url, request.release_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch price data: {exc}") from exc

    if not fetched:
        raise HTTPException(status_code=404, detail=no_price_match_message(category))

    apply_price_data_to_item(item, fetched)
    wishlist_id = (request.wishlist_id or "").strip()
    if wishlist_id:
        with Session(engine) as session:
            record_item_price_history(session, f"wishlist:{wishlist_id}", item)
            session.commit()
    return item


def validated_history_subject(session: Session, subject: str) -> str:
    kind, _, key = subject.partition(":")
    if kind == "media" and re.fullmatch(r"\d{1,12}", key):
        if not session.get(MediaItem, int(key)):
            raise HTTPException(status_code=404, detail="Media item not found")
    elif kind != "wishlist" or not key.strip() or len(key) > 100:
        raise HTTPException(status_code=422, detail="Unknown price history subject.")
    return subject


@app.get("/api/price-history")
def read_price_history(subject: str, response: Response, authorization: Optional[str] = Header(default=None)) -> List[PriceHistory]:
    if not PRICE_HISTORY_PUBLIC:
        require_admin(authorization)
    response.headers["Cache-Control"] = "no-store"
    with Session(engine) as session:
        validated_history_subject(session, subject)
        return session.exec(
            select(PriceHistory).where(PriceHistory.subject == subject)
            .order_by(PriceHistory.recorded_on, PriceHistory.id)
        ).all()


def logged_point(entry: Union[PriceHistoryEntry, PriceHistoryBatch], value: float, recorded_on: str) -> PriceHistory:
    if entry.edition not in {edition for editions in EDITIONS.values() for edition in editions}:
        raise HTTPException(status_code=422, detail="Unknown edition.")
    if not 0 < value <= 1_000_000:
        raise HTTPException(status_code=422, detail="Enter a price above zero.")
    try:
        recorded = datetime.strptime(recorded_on, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Enter the date as YYYY-MM-DD.") from exc
    # A day's grace covers browsers ahead of UTC.
    if recorded > (utc_now() + timedelta(days=1)).date():
        raise HTTPException(status_code=422, detail="The date cannot be in the future.")
    if recorded.isoformat() < retention_cutoff(utc_now().date()):
        raise HTTPException(status_code=422, detail="Prices older than a year are not kept.")
    return PriceHistory(
        subject=entry.subject, source=entry.source, kind=entry.kind, edition=entry.edition,
        value=round(value, 2), recorded_on=recorded.isoformat(), origin="logged",
        note=(entry.note or "").strip()[:200] or None,
    )


@app.post("/api/price-history")
def log_price(entry: PriceHistoryEntry, authorization: Optional[str] = Header(default=None)) -> PriceHistory:
    require_admin(authorization)
    point = logged_point(entry, entry.value, entry.recorded_on)
    with Session(engine) as session:
        validated_history_subject(session, entry.subject)
        session.add(point)
        session.commit()
        session.refresh(point)
        return point


@app.post("/api/price-history/batch")
def log_prices(batch: PriceHistoryBatch, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    if not 0 < len(batch.points) <= 100:
        raise HTTPException(status_code=422, detail="Save between 1 and 100 prices at a time.")
    points = [logged_point(batch, row.value, row.recorded_on) for row in batch.points]
    with Session(engine) as session:
        validated_history_subject(session, batch.subject)
        added = log_price_points(session, points)
        session.commit()
        return {"added": len(added), "skipped": len(points) - len(added)}


def price_history_names(session: Session, subjects: set) -> Dict[str, Tuple[str, str, str]]:
    names: Dict[str, Tuple[str, str, str]] = {}
    for item in session.exec(select(MediaItem)).all():
        owner = item.artist if item.category == "Music" else item.platform
        names[f"media:{item.id}"] = (item.title, item.category, owner or "")
    for entry in session.exec(select(SyncedWishlistEntry)).all():
        subject = f"wishlist:{entry.wishlist_id}"
        if subject in subjects and entry.item_json:
            item = parse_price_data(entry.item_json)
            names[subject] = (
                str(item.get("title") or ""), str(item.get("category") or "Games"),
                str(item.get("artist") or item.get("platform") or ""),
            )
    return names


def spreadsheet_text(value: str) -> str:
    """Stop spreadsheet apps from running a title as a formula."""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


@app.get("/api/price-history/export.csv")
def export_price_history(authorization: Optional[str] = Header(default=None)) -> Response:
    require_admin(authorization)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Title", "Category", "Platform or artist", "List", "Source", "Type", "Edition", "Price USD", "Date", "Recorded by", "Note"])
    with Session(engine) as session:
        points = session.exec(
            select(PriceHistory).order_by(PriceHistory.subject, PriceHistory.recorded_on, PriceHistory.id)
        ).all()
        names = price_history_names(session, {point.subject for point in points})
    for point in points:
        title, category, owner = names.get(point.subject, (point.subject, "", ""))
        writer.writerow([
            spreadsheet_text(title), category, spreadsheet_text(owner),
            "wishlist" if point.subject.startswith("wishlist:") else "collection",
            point.source, point.kind, point.edition, f"{point.value:.2f}", point.recorded_on,
            "you" if point.origin == "logged" else "fetch", spreadsheet_text(point.note or ""),
        ])
    return Response(
        content="\ufeff" + output.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="price-history.csv"', "Cache-Control": "no-store"},
    )


@app.get("/api/collection/value-history")
def collection_value_history(response: Response, authorization: Optional[str] = Header(default=None)) -> List[CollectionValueSnapshot]:
    require_admin(authorization)
    response.headers["Cache-Control"] = "no-store"
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        snapshot_collection_value(session, utc_now().strftime("%Y-%m-%d"))
        session.commit()
        return session.exec(select(CollectionValueSnapshot).order_by(CollectionValueSnapshot.recorded_on)).all()


@app.get("/api/pricing/status")
def pricing_status(response: Response, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    response.headers["Cache-Control"] = "no-store"
    now = time.monotonic()

    def blocked(host: str) -> int:
        with _pricing_blocked_lock:
            return max(0, int(_pricing_blocked_until.get(host, 0) - now))

    return {
        "ebay": {
            "configured": ebay_configured(), "sold_enabled": EBAY_INSIGHTS_ENABLED,
            "calls_today": _ebay_calls.get(utc_now().strftime("%Y-%m-%d"), 0),
            "daily_limit": EBAY_DAILY_CALL_LIMIT, "blocked_seconds": blocked("api.ebay.com"),
        },
        "discogs": {"configured": bool(DISCOGS_USER_TOKEN), "blocked_seconds": blocked("api.discogs.com")},
        "pricecharting": {"blocked_seconds": blocked("www.pricecharting.com")},
    }


@app.post("/api/pricing/ebay-listings")
def ebay_listings(payload: EbayListingsRequest, response: Response, authorization: Optional[str] = Header(default=None)) -> dict:
    """The listings behind an item's eBay figures, so wrong ones can be excluded."""
    require_admin(authorization)
    response.headers["Cache-Control"] = "no-store"
    if not ebay_configured():
        raise HTTPException(status_code=503, detail="eBay API keys are not configured yet.")
    owner = ((payload.artist if payload.category == "Music" else payload.platform) or "").strip()
    if payload.category not in EDITIONS or not payload.title.strip() or not owner:
        raise HTTPException(status_code=422, detail="A title and a platform or artist are required.")
    item = MediaItem(
        title=payload.title.strip(), category=payload.category, genre="", platform=payload.platform,
        artist=payload.artist, price_data_json=payload.price_data_json,
    )
    excluded = set(excluded_listings(parse_price_data(payload.price_data_json)))
    active, sold = (
        [
            {**row, "excluded": row["item_id"] in excluded}
            for row in ebay_market.matching_listings(payload.category, item.title, owner, listings)
        ]
        for listings in search_ebay_listings(item)
    )
    return {"active": active, "sold": sold}


@app.delete("/api/price-history/{point_id}")
def remove_price_point(point_id: int, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    with Session(engine) as session:
        point = session.get(PriceHistory, point_id)
        if not point:
            raise HTTPException(status_code=404, detail="Price point not found")
        session.delete(point)
        session.commit()
        return {"success": True}


@app.post("/api/pricing/game-candidates")
def fetch_game_price_candidates(payload: PriceChartingPriceDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    """Return ranked PriceCharting product candidates so an admin can pick a specific listing."""
    require_admin(authorization)
    title = payload.title.strip()
    platform = payload.platform.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Game title is required.")
    if not platform:
        raise HTTPException(status_code=400, detail="Platform is required.")

    try:
        candidates = find_pricecharting_product_candidates(title, platform)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not search PriceCharting: {exc}") from exc

    if not candidates:
        raise HTTPException(status_code=404, detail=f'No PriceCharting listings found for "{title}" ({platform}).')

    results = []
    for match in candidates:
        formatted = format_pricecharting_match(match)
        results.append({
            "title": match.get("title"),
            "platform": match.get("platform"),
            "product_url": match.get("url"),
            "average": formatted["average"],
        })

    return {"results": results}


@app.post("/api/pricing/game-data")
def fetch_game_price_data(payload: PriceChartingPriceDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    title = payload.title.strip()
    platform = payload.platform.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Game title is required.")
    if not platform:
        raise HTTPException(status_code=400, detail="Platform is required.")

    try:
        if payload.product_url:
            match = fetch_pricecharting_public_product(payload.product_url, title, platform)
            fetched = format_pricecharting_match(match) if match else None
        else:
            fetched = fetch_pricecharting_price_data(title, platform)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch game price data: {exc}") from exc

    if not fetched:
        raise HTTPException(status_code=404, detail="No pricing data match was found for this game")

    result = serialize_price_fetch_result(fetched)
    result["title"] = title
    result["platform"] = platform
    return result


@app.post("/api/pricing/music-candidates")
def fetch_music_price_candidates(payload: DiscogsPriceDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    """Return ranked Discogs release candidates so an admin can pick a specific pressing."""
    require_admin(authorization)
    title = payload.title.strip()
    artist = payload.artist.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Album title is required.")
    if not artist:
        raise HTTPException(status_code=400, detail="Artist is required.")

    try:
        candidates = search_discogs_release_candidates(title, artist)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not search Discogs: {exc}") from exc

    if not candidates:
        raise HTTPException(status_code=404, detail=f'No Discogs listings found for "{title}" by {artist}.')

    return {"results": candidates}


@app.post("/api/pricing/music-data")
def fetch_music_price_data(payload: DiscogsPriceDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    title = payload.title.strip()
    artist = payload.artist.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Album title is required.")
    if not artist:
        raise HTTPException(status_code=400, detail="Artist is required.")

    try:
        if payload.release_id is not None:
            fetched = fetch_discogs_release_price_data(payload.release_id)
        else:
            fetched = fetch_price_data_for_item(MediaItem(title=title, artist=artist, category="Music", genre="", notes=payload.notes))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch music price data: {exc}") from exc

    if not fetched:
        raise HTTPException(status_code=404, detail="No pricing data match was found for this album")

    result = serialize_price_fetch_result(fetched)
    result["title"] = title
    result["artist"] = artist
    return result



@app.post("/api/pricing/refresh-monthly")
def refresh_monthly_price_data(authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    refreshed = refresh_due_price_data(limit=max(PRICE_REFRESH_BATCH_SIZE, 20), force=False)
    return {"refreshed": refreshed}


@app.api_route("/api/fetch-tools/game/{item_id}", methods=["GET", "POST"])
def fetch_tools_game_item(
    item_id: int,
    payload: Optional[FetchToolItemRequest] = Body(default=None),
    mode: Optional[str] = Query(default=None),
    force: Optional[bool] = Query(default=None),
    authorization: Optional[str] = Header(default=None),
) -> dict:
    require_admin(authorization)
    resolved_mode = ((payload.mode if payload else None) or mode or "all").strip().lower()
    if resolved_mode not in {"art", "details", "all"}:
        raise HTTPException(status_code=400, detail="Invalid mode. Use art, details, or all")
    resolved_force = payload.force if payload is not None else bool(force)

    with Session(engine) as session:
        item = session.get(MediaItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media item not found")
        if item.category != "Games":
            raise HTTPException(status_code=400, detail="Fetch tool endpoint expects a game item")

        try:
            result = process_fetch_tool_game_item(item, resolved_mode, bool(resolved_force))
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Could not fetch game data: {exc}") from exc

        if result.get("changed"):
            session.add(item)
            session.commit()
            session.refresh(item)

        return result


@app.api_route("/api/fetch-tools/music/{item_id}", methods=["GET", "POST"])
def fetch_tools_music_item(
    item_id: int,
    payload: Optional[FetchToolItemRequest] = Body(default=None),
    mode: Optional[str] = Query(default=None),
    force: Optional[bool] = Query(default=None),
    authorization: Optional[str] = Header(default=None),
) -> dict:
    require_admin(authorization)
    resolved_mode = ((payload.mode if payload else None) or mode or "all").strip().lower()
    if resolved_mode not in {"art", "details", "all"}:
        raise HTTPException(status_code=400, detail="Invalid mode. Use art, details, or all")
    resolved_force = payload.force if payload is not None else bool(force)
    resolved_album_id = payload.album_id if payload is not None else None

    with Session(engine) as session:
        item = session.get(MediaItem, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="Media item not found")
        if item.category != "Music":
            raise HTTPException(status_code=400, detail="Fetch tool endpoint expects a music item")

        try:
            result = process_fetch_tool_music_item(item, resolved_mode, bool(resolved_force), album_id=resolved_album_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Could not fetch music data: {exc}") from exc

        if result.get("changed"):
            session.add(item)
            session.commit()
            session.refresh(item)

        return result


@app.post("/api/fetch-tools/music-preview")
def preview_music_fetch(payload: MusicFetchPreviewRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    if payload.mode not in {"art", "details", "all"}:
        raise HTTPException(status_code=400, detail="Invalid mode. Use art, details, or all")
    item = MediaItem(
        title=payload.title, artist=payload.artist, category="Music", genre=payload.genre or "",
        notes=payload.notes, cover_image=payload.cover_image,
        release_date=payload.release_date, year_released=payload.year_released,
    )
    try:
        result = process_fetch_tool_music_item(item, payload.mode, payload.force, payload.album_id)
    except HTTPException:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch music data: {exc}") from exc
    return {
        **result, "coverImage": item.cover_image, "genre": item.genre, "genres": item.genres,
        "release_date": item.release_date, "year_released": item.year_released, "notes": item.notes,
    }


@app.post("/api/launchbox/game-art-options")
def fetch_game_art_options(payload: LaunchboxGameArtOptionsRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)

    title = payload.title.strip()
    platform = payload.platform.strip()
    art_type = payload.art_type.strip().lower()
    if not title or not platform:
        raise HTTPException(status_code=400, detail="Game title and platform are required.")

    if art_type not in {"cover", "disc", "spine", "cart"}:
        raise HTTPException(status_code=400, detail="Invalid art_type. Use cover, disc, spine, or cart.")

    try:
        return fetch_game_art_options_with_fallback(title, platform, art_type)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch art options: {exc}") from exc


@app.post("/api/discogs/music-art-options")
def fetch_music_art_options(payload: DiscogsMusicArtOptionsRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)

    title = payload.title.strip()
    artist = payload.artist.strip()
    if not title or not artist:
        raise HTTPException(status_code=400, detail="Album title and artist are required.")

    discogs_options: List[str] = []
    deezer_options: List[str] = []
    discogs_error = ""
    deezer_error = ""

    try:
        discogs_options = fetch_discogs_music_art_option_urls(title, artist)
    except HTTPException as exc:
        discogs_error = str(exc.detail)
    except Exception as exc:
        discogs_error = f"Discogs error: {exc}"

    try:
        deezer_options = fetch_deezer_music_art_option_urls(title, artist)
    except HTTPException as exc:
        deezer_error = str(exc.detail)
    except Exception as exc:
        deezer_error = f"Deezer error: {exc}"

    merged: List[str] = []
    for option in discogs_options + deezer_options:
        if option and option not in merged:
            merged.append(option)
        if len(merged) >= 24:
            break

    if not merged:
        detail_bits = [bit for bit in (discogs_error, deezer_error) if bit]
        detail = " | ".join(detail_bits) if detail_bits else f'Could not find art options for "{title}" by {artist}.'
        raise HTTPException(status_code=404, detail=detail)

    source_labels = []
    if discogs_options:
        source_labels.append(f"Discogs ({len(discogs_options)})")
    if deezer_options:
        source_labels.append(f"Deezer ({len(deezer_options)})")
    source_summary = ", ".join(source_labels) if source_labels else "available sources"

    return {
        "kind": "music",
        "source": "discogs+deezer",
        "status_message": f"Found {len(merged)} art options from {source_summary}.",
        "options_by_source": {
            "discogs": discogs_options,
            "deezer": deezer_options,
        },
        "options": merged,
    }


@app.post("/api/deezer/search")
def search_deezer_albums_endpoint(payload: DeezerSearchRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    """Return ranked Deezer album candidates so an admin can pick a specific release."""
    require_admin(authorization)
    album = payload.title.strip()
    artist = (payload.artist or "").strip()
    if not album:
        raise HTTPException(status_code=400, detail="Album title is required.")

    try:
        results = rank_deezer_search_results(album, artist)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not search Deezer: {exc}") from exc

    return {"results": results}


@app.post("/api/music/releases/search")
def search_music_releases(payload: MusicReleaseSearchRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    if not payload.title.strip() or not payload.artist.strip():
        raise HTTPException(status_code=400, detail="Enter an album title and artist before searching releases.")
    try:
        results = search_releases(metadata_lookup_title(payload.title), payload.artist.strip(), payload.source, pricing_get, payload.page)
        return {"results": results, "has_more": len(results) == 50 and payload.page < 100}
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Release search provider is unavailable: {exc}") from exc


@app.post("/api/music/releases/data")
def get_music_release(payload: MusicReleaseRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    try:
        data = fetch_release(payload.release_id, payload.source, pricing_get)
        data["release_date"] = normalize_release_date(data["release_date"])
        data["year_released"] = parse_optional_int((data["release_date"] or "")[:4])
        return data
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Release metadata provider is unavailable: {exc}") from exc


@app.post("/api/deezer/music-data")
def fetch_music_data(payload: DeezerMusicDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    title = payload.title.strip()
    artist = payload.artist.strip()
    if not title or not artist:
        raise HTTPException(status_code=400, detail="Album title and artist are required.")

    try:
        selected = selected_music_release(payload.notes)
        result = fetch_music_album_data(title, artist, deezer_album_id=payload.album_id)
        if selected:
            result["coverImage"] = None
            result["release_date"] = None
            result["year_released"] = None
            result["status_note"] = (
                "The draft has a selected physical pressing. Digital-release artwork and dates were not applied."
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch music data: {exc}") from exc


@app.post("/api/bulk/games")
def bulk_upload_games(payload: BulkGamesRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    """Bulk-create game entries with LaunchBox -> IGDB -> Libretro fallback for game data/art."""
    require_admin(authorization)
    platform = (payload.platform or "").strip()
    if not platform:
        raise HTTPException(status_code=400, detail="A platform filter selection is required for bulk game upload.")

    results = []
    for raw_line in payload.items:
        line = raw_line.strip()
        if not line:
            continue
        title_part = line
        if not title_part:
            results.append({"line": line, "status": "error", "error": "Invalid format - provide a game title per line"})
            continue
        try:
            game_data = fetch_game_data_with_fallback(title_part, platform)
        except HTTPException as exc:
            if exc.status_code == 409:
                try:
                    candidates = rank_launchbox_search_results(title_part, platform, limit=5)
                except Exception:
                    candidates = []
                item = MediaItem(
                    title=normalize_game_title(title_part),
                    category="Games",
                    platform=platform,
                    genre="Action",
                )
                with Session(engine) as session:
                    session.add(item)
                    session.commit()
                    session.refresh(item)
                    results.append({
                        "line": line,
                        "status": "needs_review",
                        "id": item.id,
                        "title": item.title,
                        "error": exc.detail,
                        "candidates": candidates,
                    })
                continue
            results.append({"line": line, "status": "error", "error": exc.detail})
            continue
        except Exception as exc:
            results.append({"line": line, "status": "error", "error": str(exc)})
            continue

        game_genres = game_data.get("gameGenres", [])
        publishers = game_data.get("publishers", [])
        release_date_raw = game_data.get("release_date")
        release_date_iso = parse_launchbox_date(release_date_raw)
        year_released = game_data.get("year_released")
        players_raw = game_data.get("players")
        try:
            players_int = int(players_raw) if players_raw else None
        except (ValueError, TypeError):
            players_int = None

        item = MediaItem(
            title=normalize_game_title(game_data.get("title", title_part)),
            category="Games",
            platform=platform,
            genre=game_genres[0] if game_genres else "Action",
            genres=", ".join(game_genres) if game_genres else None,
            release_date=release_date_iso,
            year_released=year_released,
            rating=normalize_esrb_rating(game_data.get("rating")),
            players=players_int,
            cooperative=game_data.get("cooperative", "No"),
            publisher=", ".join(publishers) if publishers else None,
            notes=game_data.get("notes"),
            cover_image=game_data.get("coverImage"),
            spine_image=game_data.get("spineImage"),
            disc_image=game_data.get("discImage"),
        )
        with Session(engine) as session:
            session.add(item)
            session.commit()
            session.refresh(item)
            results.append(
                {
                    "line": line,
                    "status": "success",
                    "id": item.id,
                    "title": item.title,
                    "unavailable_resources": game_data.get("launchbox_unavailable_resources", []),
                    "status_note": game_data.get("launchbox_status", ""),
                }
            )

    return {"results": results}


@app.post("/api/bulk/music")
def bulk_upload_music(payload: BulkMusicRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    """Bulk-create music entries by fetching cover art from Deezer."""
    require_admin(authorization)
    results = []
    for raw_line in payload.items:
        line = raw_line.strip()
        if not line:
            continue
        if " - " not in line:
            results.append({"line": line, "status": "error", "error": "Invalid format - use: Album Title - Artist"})
            continue
        album_part, artist_part = line.rsplit(" - ", 1)
        album_part = album_part.strip()
        artist_part = artist_part.strip()
        try:
            music_data = fetch_music_album_data(album_part, artist_part)
        except HTTPException as exc:
            if exc.status_code == 409:
                try:
                    candidates = rank_deezer_search_results(album_part, artist_part, limit=5)
                except Exception:
                    candidates = []
                item = MediaItem(
                    title=album_part,
                    category="Music",
                    platform=None,
                    genre="",
                    artist=artist_part,
                )
                with Session(engine) as session:
                    session.add(item)
                    session.commit()
                    session.refresh(item)
                    results.append({
                        "line": line,
                        "status": "needs_review",
                        "id": item.id,
                        "title": item.title,
                        "error": exc.detail,
                        "candidates": candidates,
                    })
                continue
            results.append({"line": line, "status": "error", "error": exc.detail})
            continue
        except Exception as exc:
            results.append({"line": line, "status": "error", "error": str(exc)})
            continue

        item = MediaItem(
            title=music_data.get("title", album_part),
            category="Music",
            platform=None,
            genre="",
            artist=music_data.get("artist", artist_part),
            cover_image=music_data.get("coverImage"),
        )
        with Session(engine) as session:
            session.add(item)
            session.commit()
            session.refresh(item)
            results.append({"line": line, "status": "success", "id": item.id, "title": item.title})

    return {"results": results}


# ── WISHLIST MANAGEMENT ──

def synced_wishlist_entry(entry: SyncedWishlistEntry) -> dict:
    return {
        "wishlistId": entry.wishlist_id,
        "revision": entry.revision,
        "item": json.loads(entry.item_json) if entry.item_json is not None else None,
    }


@app.get("/api/wishlist/synced/{kind}")
def get_synced_wishlist(kind: Literal["console", "music"], response: Response) -> List[dict]:
    response.headers["Cache-Control"] = "no-store"
    with Session(engine) as session:
        entries = session.exec(
            select(SyncedWishlistEntry).where(SyncedWishlistEntry.kind == kind)
        ).all()
        return [synced_wishlist_entry(entry) for entry in entries]


@app.post("/api/wishlist/synced/{kind}/changes")
def change_synced_wishlist(
    kind: Literal["console", "music"],
    change: SyncedWishlistChange,
    authorization: Optional[str] = Header(default=None),
) -> dict:
    require_admin(authorization)
    wishlist_id = change.wishlistId
    if not wishlist_id.strip():
        raise HTTPException(status_code=422, detail="A valid wish list ID is required.")
    if change.item is not None:
        label = "name" if kind == "console" else "title"
        if (change.item.get("wishlistId") != wishlist_id
            or not isinstance(change.item.get(label), str)):
            raise HTTPException(status_code=422, detail="Invalid wish list item.")

    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        entry = session.get(SyncedWishlistEntry, (kind, wishlist_id))
        current = synced_wishlist_entry(entry) if entry else {
            "wishlistId": wishlist_id, "revision": 0, "item": None,
        }
        if current["revision"] != change.baseRevision:
            if entry is not None and current["revision"] > change.baseRevision and current["item"] == change.item:
                return {"status": "applied", **current}
            raise HTTPException(status_code=409, detail={"message": "Wish list item changed.", **current})
        if entry is None:
            entry = SyncedWishlistEntry(kind=kind, wishlist_id=wishlist_id, revision=1)
        else:
            entry.revision += 1
        entry.item_json = json.dumps(change.item, separators=(",", ":"), ensure_ascii=False) if change.item is not None else None
        session.add(entry)
        if change.item is None:
            delete_price_history(session, f"wishlist:{wishlist_id}")
        session.commit()
        session.refresh(entry)
        return {"status": "applied", **synced_wishlist_entry(entry)}


def _wishlist_game_to_dict(wg: WishlistGame) -> dict:
    return {
        "wishlistId": wg.wishlist_id,
        "wishlistKind": (wg.category or "Games").lower(),
        "id": wg.id,
        "title": wg.title,
        "category": wg.category,
        "platform": wg.platform,
        "genre": wg.genre or "",
        "genres": wg.genres,
        "year_released": wg.year_released,
        "release_date": wg.release_date,
        "rating": wg.rating,
        "players": wg.players,
        "cooperative": wg.cooperative,
        "artist": wg.artist,
        "publisher": wg.publisher,
        "format": wg.format,
        "region": wg.region,
        "cover_image": wg.cover_image,
        "spine_image": wg.spine_image,
        "disc_image": wg.disc_image,
        "tags": wg.tags,
        "notes": wg.notes,
        "star_rating": wg.star_rating,
        "price_data_json": wg.price_data_json,
        "price_last_fetched_at": wg.price_last_fetched_at,
        "owned_edition": wg.owned_edition,
        "sortOrder": wg.sort_order,
    }


def _dict_to_wishlist_game(data: dict, existing: Optional[WishlistGame] = None) -> WishlistGame:
    """Populate a WishlistGame from an incoming dict (upsert helper)."""
    wg = existing or WishlistGame(wishlist_id=str(data.get("wishlistId") or data.get("wishlist_id", "")).strip())
    wg.title = str(data.get("title") or "").strip() or wg.title
    wg.category = str(data.get("category") or "Games")
    wg.platform = data.get("platform")
    wg.genre = data.get("genre")
    wg.genres = data.get("genres")
    yr = data.get("year_released")
    wg.year_released = int(yr) if yr is not None else None
    wg.release_date = data.get("release_date")
    wg.rating = data.get("rating")
    players = data.get("players")
    wg.players = int(players) if players is not None else None
    wg.cooperative = data.get("cooperative")
    wg.artist = data.get("artist")
    wg.publisher = data.get("publisher")
    wg.format = data.get("format")
    wg.region = data.get("region")
    wg.cover_image = data.get("cover_image")
    wg.spine_image = data.get("spine_image")
    wg.disc_image = data.get("disc_image")
    wg.tags = data.get("tags")
    wg.notes = data.get("notes")
    sr = data.get("star_rating")
    wg.star_rating = int(sr) if sr is not None else None
    wg.price_data_json = data.get("price_data_json")
    wg.price_last_fetched_at = data.get("price_last_fetched_at")
    # Browsers still running the previous release omit the field.
    if "owned_edition" in data:
        wg.owned_edition = data.get("owned_edition")
    so = data.get("sortOrder") or data.get("sort_order") or 0
    wg.sort_order = int(so) if so is not None else 0
    return wg


@app.get("/api/wishlist/games")
def get_wishlist_games(category: Optional[str] = None) -> List[dict]:
    """Return all server-stored wish list items, sorted by sort_order."""
    with Session(engine) as session:
        query = select(WishlistGame).order_by(WishlistGame.sort_order, WishlistGame.id)
        if category:
            query = query.where(WishlistGame.category == category)
        items = session.exec(query).all()
        return [_wishlist_game_to_dict(wg) for wg in items]


def _wishlist_game_comparable(item: Optional[dict]) -> Optional[tuple]:
    if item is None:
        return None
    fields = (
        "title", "category", "platform", "genre", "genres", "year_released",
        "release_date", "rating", "players", "cooperative", "artist", "publisher", "format", "region",
        "cover_image", "spine_image", "disc_image", "tags", "notes", "star_rating",
        "price_data_json", "price_last_fetched_at", "owned_edition",
    )
    values = {**item, "category": item.get("category") or "Games", "genre": item.get("genre") or ""}
    return tuple(values.get(field) for field in fields)


@app.post("/api/wishlist/games/changes/apply")
def change_wishlist_game(
    change: WishlistGameChange,
    authorization: Optional[str] = Header(default=None),
) -> dict:
    """Apply one change only if its previous value still matches the server."""
    require_admin(authorization)
    wishlist_id = change.wishlistId.strip()
    if not wishlist_id:
        raise HTTPException(status_code=422, detail="A wish list ID is required.")
    for item in (change.base, change.item):
        if item is not None and item.get("wishlistId") != wishlist_id:
            raise HTTPException(status_code=422, detail="Wish list item ID does not match the change.")
    if change.item is not None and not str(change.item.get("title") or "").strip():
        raise HTTPException(status_code=422, detail="A wish list title is required.")

    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        existing = session.exec(
            select(WishlistGame).where(WishlistGame.wishlist_id == wishlist_id)
        ).first()
        current = _wishlist_game_to_dict(existing) if existing else None
        if _wishlist_game_comparable(current) == _wishlist_game_comparable(change.item):
            return {"status": "applied", "item": current}
        if _wishlist_game_comparable(current) != _wishlist_game_comparable(change.base):
            raise HTTPException(status_code=409, detail={"message": "Wish list item changed.", "current": current})
        if change.item is None:
            if existing:
                session.delete(existing)
            delete_price_history(session, f"wishlist:{wishlist_id}")
            session.commit()
            return {"status": "applied", "item": None}

        data = dict(change.item)
        if existing:
            data["sortOrder"] = existing.sort_order
        updated = _dict_to_wishlist_game(data, existing)
        session.add(updated)
        session.commit()
        session.refresh(updated)
        return {"status": "applied", "item": _wishlist_game_to_dict(updated)}


@app.put("/api/wishlist/games/sync")
def sync_wishlist_games(
    payload: List[dict],
    authorization: Optional[str] = Header(default=None),
    confirm_replacement: Optional[str] = Header(default=None, alias="X-Confirm-Wishlist-Replacement"),
) -> dict:
    """Bulk-sync the wish list: upsert every item by wishlist_id and remove
    any server rows whose wishlist_id is not present in the incoming list.
    """
    require_admin(authorization)
    if confirm_replacement != "true":
        raise HTTPException(status_code=428, detail="Explicit confirmation is required to replace the entire wish list.")
    incoming_ids: set[str] = set()
    ordered_ids: list[str] = []
    for order, data in enumerate(payload):
        wishlist_id = str(data.get("wishlistId") or data.get("wishlist_id") or "").strip()
        if not wishlist_id:
            raise HTTPException(status_code=422, detail=f"Wish list item {order + 1} is missing an ID.")
        if wishlist_id in incoming_ids:
            raise HTTPException(status_code=422, detail=f"Duplicate wish list ID: {wishlist_id}")
        incoming_ids.add(wishlist_id)
        ordered_ids.append(wishlist_id)

    with Session(engine) as session:
        for order, (data, wishlist_id) in enumerate(zip(payload, ordered_ids)):
            data["sortOrder"] = order
            existing = session.exec(
                select(WishlistGame).where(WishlistGame.wishlist_id == wishlist_id)
            ).first()
            wg = _dict_to_wishlist_game(data, existing)
            session.add(wg)

        # Remove rows that were deleted on the client
        all_server = session.exec(select(WishlistGame)).all()
        for row in all_server:
            if row.wishlist_id not in incoming_ids:
                delete_price_history(session, f"wishlist:{row.wishlist_id}")
                session.delete(row)

        session.commit()

    return {"synced": len(incoming_ids)}


@app.post("/api/wishlist/games/{wishlist_id}")
def upsert_wishlist_game(
    wishlist_id: str,
    data: dict,
    authorization: Optional[str] = Header(default=None),
) -> dict:
    """Create or update a single wish list item."""
    require_admin(authorization)
    with Session(engine) as session:
        existing = session.exec(
            select(WishlistGame).where(WishlistGame.wishlist_id == wishlist_id)
        ).first()
        data["wishlistId"] = wishlist_id
        wg = _dict_to_wishlist_game(data, existing)
        session.add(wg)
        session.commit()
        session.refresh(wg)
        return _wishlist_game_to_dict(wg)


@app.delete("/api/wishlist/games/{wishlist_id}")
def delete_wishlist_game(
    wishlist_id: str,
    authorization: Optional[str] = Header(default=None),
) -> dict:
    """Delete a single wish list item by wishlist_id."""
    require_admin(authorization)
    with Session(engine) as session:
        wg = session.exec(
            select(WishlistGame).where(WishlistGame.wishlist_id == wishlist_id)
        ).first()
        if not wg:
            raise HTTPException(status_code=404, detail="Wish list item not found")
        session.delete(wg)
        delete_price_history(session, f"wishlist:{wishlist_id}")
        session.commit()
    return {"success": True}


# ── SYSTEM MANAGEMENT ──

@app.get("/api/systems", response_model=List[dict])
def get_systems():
    """Get all gaming systems with their logos, sorted by display_order."""
    with Session(engine) as session:
        systems = session.exec(select(GameSystem).order_by(GameSystem.display_order)).all()
        return [
            {
                "id": s.system_id,
                "name": s.name,
                "shortName": s.short_name,
                "logo": s.logo,
                "logoImage": s.logo_image,
                "caseType": s.case_type,
                "appearancePreset": s.appearance_preset,
                "isCartridgeInferred": s.is_cartridge_inferred,
                "displayOrder": s.display_order,
            }
            for s in systems
        ]


def _system_creation_fields(system_data: dict) -> dict:
    raw_system_id = system_data.get("id", "").strip()
    system_id = normalize_system_id_slug(raw_system_id)
    name = system_data.get("name", "").strip()
    short_name = system_data.get("shortName", "").strip()
    logo = system_data.get("logo", "").strip()
    logo_image_url = system_data.get("logoImageUrl", "").strip()
    case_type = (system_data.get("caseType") or "").strip().lower()
    appearance_preset = (system_data.get("appearancePreset") or "").strip().lower() or None
    if not system_id or not name or not short_name:
        raise HTTPException(status_code=400, detail="Missing required fields: id, name, shortName")
    return {
        "system_id": system_id, "name": name, "short_name": short_name,
        "logo": logo, "logo_image_url": logo_image_url, "case_type": case_type,
        "appearance_preset": appearance_preset,
    }


def _build_new_system(fields: dict) -> GameSystem:
    inferred_case_type, inferred_preset, inferred_flag = infer_system_appearance(fields["system_id"], fields["name"])
    case_type = fields["case_type"]
    logo_image_url = fields["logo_image_url"]
    logo_image_data = None
    if logo_image_url.startswith("data:image"):
        logo_image_data = logo_image_url
    elif logo_image_url:
        try:
            logo_image_data = fetch_image_data_uri(logo_image_url)
        except requests.RequestException as exc:
            logger.warning("Could not load logo for system '%s': %s", fields["name"], exc)
    return GameSystem(
        system_id=fields["system_id"],
        name=fields["name"],
        short_name=fields["short_name"],
        logo=fields["logo"],
        logo_image=logo_image_data,
        case_type=case_type if case_type in {"disc", "cartridge", "hybrid"} else inferred_case_type,
        appearance_preset=fields["appearance_preset"] or inferred_preset,
        is_cartridge_inferred=inferred_flag and not case_type,
    )


def _validate_new_system(session: Session, system_id: str, name: str) -> None:
    systems = session.exec(select(GameSystem)).all()
    if any(system.system_id == system_id for system in systems):
        raise HTTPException(status_code=409, detail="System ID already exists")
    if any(system.name.casefold() == name.casefold() for system in systems):
        raise HTTPException(status_code=409, detail="System name already exists")


def _add_new_system(session: Session, system: GameSystem) -> None:
    _validate_new_system(session, system.system_id, system.name)
    session.add(system)
    removed = session.get(RemovedDefaultSystem, system.system_id)
    if removed:
        session.delete(removed)


def _created_system_response(system: GameSystem) -> dict:
    return {
        "id": system.system_id,
        "name": system.name,
        "shortName": system.short_name,
        "logo": system.logo,
        "logoImage": system.logo_image,
        "caseType": system.case_type,
        "appearancePreset": system.appearance_preset,
        "isCartridgeInferred": system.is_cartridge_inferred,
        "displayOrder": system.display_order,
    }


@app.post("/api/systems")
def create_system(system_data: dict, authorization: Optional[str] = Header(default=None)):
    """Create a new gaming system with optional image URL or base64 data."""
    require_admin(authorization)
    fields = _system_creation_fields(system_data)
    with Session(engine) as session:
        _validate_new_system(session, fields["system_id"], fields["name"])
    system = _build_new_system(fields)
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        _add_new_system(session, system)
        session.commit()
        session.refresh(system)
        return _created_system_response(system)


@app.post("/api/wishlist/transfers/console")
def transfer_wishlist_console(
    transfer: WishlistConsoleTransfer, authorization: Optional[str] = Header(default=None)
) -> dict:
    require_admin(authorization)
    if not transfer.wishlistId.strip():
        raise HTTPException(status_code=422, detail="A wish list ID is required.")
    for key in ("id", "name", "shortName", "logo", "logoImageUrl", "caseType", "appearancePreset"):
        value = transfer.item.get(key)
        if value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail=f"Invalid system field: {key}")
        if value is None and key in ("id", "name", "shortName", "logo", "logoImageUrl") and key in transfer.item:
            raise HTTPException(status_code=422, detail=f"Invalid system field: {key}")
    fields = _system_creation_fields(transfer.item)
    record_key = ("console", transfer.wishlistId)
    with Session(engine) as session:
        if session.get(WishlistTransferRecord, record_key):
            raise HTTPException(status_code=409, detail="This wish list entry was already transferred. Check the library.")
        _validate_new_system(session, fields["system_id"], fields["name"])
    system = _build_new_system(fields)
    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        if session.get(WishlistTransferRecord, record_key):
            raise HTTPException(status_code=409, detail="This wish list entry was already transferred. Check the library.")
        _add_new_system(session, system)
        session.add(WishlistTransferRecord(wishlist_kind="console", wishlist_id=transfer.wishlistId))
        session.commit()
        session.refresh(system)
        return _created_system_response(system)


@app.post("/api/systems/logo-data")
def fetch_system_logo(payload: SystemLogoDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    return fetch_system_logo_data(payload.name.strip())


@app.post("/api/system-logo-data")
def fetch_system_logo_alias(payload: SystemLogoDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    return fetch_system_logo_data(payload.name.strip())


@app.post("/api/logo/system-data")
def fetch_system_logo_stable(payload: SystemLogoDataRequest, authorization: Optional[str] = Header(default=None)) -> dict:
    require_admin(authorization)
    return fetch_system_logo_data(payload.name.strip())


@app.put("/api/systems/{system_id}")
def update_system(system_id: str, system_data: dict, authorization: Optional[str] = Header(default=None)):
    """Update an existing gaming system."""
    require_admin(authorization)

    logo_image_url = system_data.get("logoImageUrl", "").strip()
    update_logo_image = False
    logo_image_data = None
    if logo_image_url.startswith("data:image"):
        logo_image_data = logo_image_url
        update_logo_image = True
    elif logo_image_url:
        with Session(engine) as session:
            if not session.exec(select(GameSystem).where(GameSystem.system_id == system_id)).first():
                raise HTTPException(status_code=404, detail="System not found")
        try:
            logo_image_data = fetch_image_data_uri(logo_image_url)
            update_logo_image = True
        except requests.RequestException as exc:
            logger.warning("Could not load logo for system '%s': %s", system_id, exc)

    with Session(engine) as session:
        session.exec(text("BEGIN IMMEDIATE"))
        system = session.exec(select(GameSystem).where(GameSystem.system_id == system_id)).first()
        if not system:
            raise HTTPException(status_code=404, detail="System not found")

        old_name = system.name
        if "name" in system_data and system_data["name"].strip():
            new_name = system_data["name"].strip()
            if new_name != old_name:
                others = session.exec(select(GameSystem).where(GameSystem.id != system.id)).all()
                if any(other.name.casefold() in {old_name.casefold(), new_name.casefold()} for other in others):
                    raise HTTPException(status_code=409, detail="System names must be unique before renaming.")
            system.name = new_name
        if "shortName" in system_data and system_data["shortName"].strip():
            system.short_name = system_data["shortName"].strip()
        if "logo" in system_data:
            system.logo = system_data["logo"].strip()
        if "caseType" in system_data:
            requested_case_type = (system_data.get("caseType") or "").strip().lower()
            if requested_case_type in {"disc", "cartridge", "hybrid"}:
                system.case_type = requested_case_type
                system.is_cartridge_inferred = False
            elif requested_case_type in {"", "auto"}:
                system.case_type = ""
        if "appearancePreset" in system_data:
            requested_preset = (system_data.get("appearancePreset") or "").strip().lower()
            system.appearance_preset = requested_preset or None
        
        if update_logo_image:
            system.logo_image = logo_image_data

        if not system.case_type or not system.appearance_preset:
            inferred_case_type, inferred_preset, inferred_flag = infer_system_appearance(system.system_id, system.name)
            if not system.case_type:
                system.case_type = inferred_case_type
            if not system.appearance_preset:
                system.appearance_preset = inferred_preset
            system.is_cartridge_inferred = bool(inferred_flag and system.case_type == "cartridge")
        
        if system.name != old_name:
            params = {"old_name": old_name, "new_name": system.name}
            session.execute(text(
                "UPDATE mediaitem SET platform = :new_name WHERE category = 'Games' AND platform = :old_name"
            ), params)
            session.execute(text(
                "UPDATE wishlistgame SET platform = :new_name WHERE category = 'Games' AND platform = :old_name"
            ), params)
        session.add(system)
        session.commit()
        session.refresh(system)
        
        return {
            "id": system.system_id,
            "name": system.name,
            "shortName": system.short_name,
            "logo": system.logo,
            "logoImage": system.logo_image,
            "caseType": system.case_type,
            "appearancePreset": system.appearance_preset,
            "isCartridgeInferred": system.is_cartridge_inferred,
            "displayOrder": system.display_order,
        }


@app.post("/api/systems/{system_id}")
def systems_post_compat(system_id: str, system_data: dict, authorization: Optional[str] = Header(default=None)) -> dict:
    """Compatibility handler for clients posting to /api/systems/logo-data.

    Some deployments can resolve /api/systems/logo-data through the dynamic
    /api/systems/{system_id} matcher first. Accept that path and route it to
    the logo fetch logic instead of returning 405.
    """
    require_admin(authorization)

    if system_id == "logo-data":
        name = (system_data.get("name") or "").strip()
        return fetch_system_logo_data(name)

    raise HTTPException(status_code=405, detail="Method Not Allowed")


@app.delete("/api/systems/{system_id}")
def delete_system(system_id: str, authorization: Optional[str] = Header(default=None)):
    """Delete a gaming system."""
    require_admin(authorization)
    
    with Session(engine) as session:
        system = session.exec(select(GameSystem).where(GameSystem.system_id == system_id)).first()
        if not system:
            raise HTTPException(status_code=404, detail="System not found")

        if system_id in DEFAULT_SYSTEM_IDS and not session.get(RemovedDefaultSystem, system_id):
            session.add(RemovedDefaultSystem(system_id=system_id))
        session.delete(system)
        session.commit()
        
        return {"success": True}


@app.patch("/api/systems/reorder")
def reorder_systems(payload: dict, authorization: Optional[str] = Header(default=None)):
    """Update display order for systems.
    
    Expected payload: {"order": ["system_id_1", "system_id_2", ...]}
    """
    require_admin(authorization)
    
    system_ids = payload.get("order", [])
    if not system_ids or not isinstance(system_ids, list):
        raise HTTPException(status_code=400, detail="Expected 'order' array of system IDs")
    
    with Session(engine) as session:
        for order, system_id in enumerate(system_ids):
            system = session.exec(select(GameSystem).where(GameSystem.system_id == system_id)).first()
            if system:
                system.display_order = order
                session.add(system)
        session.commit()
        
        return {"success": True}


@app.api_route(
    "/api",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
@app.api_route(
    "/api/{api_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
def unknown_api_endpoint(api_path: str = "") -> None:
    raise HTTPException(status_code=404, detail="API endpoint not found.")


if FRONTEND_BUILD_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_BUILD_DIR), html=True), name="frontend")

    @app.get("/{path_name:path}")
    async def frontend(path_name: str) -> FileResponse:
        file_path = FRONTEND_BUILD_DIR / path_name
        if file_path.exists():
            return FileResponse(file_path)
        return FileResponse(FRONTEND_BUILD_DIR / "index.html")
else:
    @app.get("/{path_name:path}")
    async def frontend(path_name: str):
        raise HTTPException(status_code=503, detail="Frontend build not found. Run npm run build.")
