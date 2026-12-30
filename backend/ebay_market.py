"""Turns eBay search results into per-edition prices. No network access here."""

import re
import statistics
from typing import Iterable, List, Optional, Tuple
from urllib.parse import urlencode

CATEGORY_IDS = {"Games": "139973", "Music": "176985"}

# (title, price in USD, eBay condition ID, listing URL, eBay item ID)
Listing = Tuple[str, float, str, str, str]

_PLATFORMS = {
    "ps1": ("ps1", "psx", "playstation 1", "playstation", "ps one"),
    "ps2": ("ps2", "playstation 2"),
    "ps3": ("ps3", "playstation 3"),
    "ps4": ("ps4", "playstation 4"),
    "ps5": ("ps5", "playstation 5"),
    "psp": ("psp",),
    "xbox360": ("xbox 360",),
    "xbox": ("xbox",),
    "wii": ("wii",),
    "wiiu": ("wii u",),
    "gamecube": ("gamecube", "game cube"),
    "switch": ("switch",),
    "nds": ("nintendo ds", "nds"),
    "3ds": ("3ds",),
    "n64": ("n64", "nintendo 64"),
    "snes": ("snes", "super nintendo"),
    "nes": ("nes", "nintendo entertainment system"),
    "genesis": ("genesis", "mega drive"),
    "gba": ("gba", "game boy advance", "gameboy advance"),
    "dreamcast": ("dreamcast",),
}
# A shorter platform name must not accept a later console's listings.
_OTHER_PLATFORMS = {
    "ps1": r"\b(ps[2-5]|psp|playstation [2-5]|playstation portable|vita)\b",
    "xbox": r"\b(xbox 360|xbox one|series [xs])\b",
    "wii": r"\bwii u\b",
    "nes": r"\b(snes|super nintendo)\b",
}
_STOPWORDS = {"the", "a", "an", "of", "and"}
_SEQUELS = {"2", "3", "4", "5", "6", "7", "8", "9", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"}
_GAME_REJECT = (
    r"\b(lot|bundle|manual only|case only|box only|art ?work only|insert only|no game|no disc|repro|"
    r"reproduction|poster|strategy guide|soundtrack|controller|console|display|demo)\b"
)
_GAME_SPECIAL = r"\b(collectors?|limited edition|special edition|steelbook|premium edition|deluxe)\b"
_MUSIC_REJECT = r"\b(cd|cassette|8 track|7 inch|45 rpm|shirt|poster only|lot|bundle|no record|jacket only|sleeve only)\b"


def _normalize(value: str) -> str:
    text = (value or "").lower().replace("&", " and ").replace("'", "").replace("\u2019", "")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def search_query(category: str, title: str, owner: str) -> str:
    title = re.sub(r"\s*[\[\(].*?[\]\)]", "", title or "").strip() or title
    if category == "Games":
        return f"{title} {owner}".strip()[:100]
    return f"{owner} {title} vinyl".strip()[:100]


def web_search_url(category: str, title: str, owner: str, sold: bool = False) -> str:
    query = {"_nkw": search_query(category, title, owner), "_sacat": CATEGORY_IDS[category]}
    if sold:
        query.update({"LH_Sold": "1", "LH_Complete": "1"})
    return f"https://www.ebay.com/sch/i.html?{urlencode(query)}"


def _platform(platform: str) -> Tuple[str, Tuple[str, ...]]:
    """Listings write "PS2" and "PlayStation 2" interchangeably, whichever the library uses."""
    name = _normalize(platform)
    for candidate in (name, re.sub(r"^(sony|microsoft|nintendo|sega) ", "", name)):
        compact = candidate.replace(" ", "")
        for key, aliases in _PLATFORMS.items():
            if compact == key or compact in (alias.replace(" ", "") for alias in aliases):
                return key, aliases
    return "", (name,)


def listing_matches(category: str, listing_title: str, title: str, owner: str) -> bool:
    listing = _normalize(listing_title)
    wanted = _normalize(re.sub(r"\s*[\[\(].*?[\]\)]", "", title or "")) or _normalize(title)
    words = listing.split()
    tokens = [token for token in wanted.split() if token not in _STOPWORDS] or wanted.split()
    if not tokens or any(token not in words for token in tokens):
        return False

    def rejected(pattern: str) -> bool:
        found = re.search(pattern, listing)
        return bool(found and not re.search(pattern, wanted))

    if category == "Games":
        if rejected(_GAME_REJECT) or rejected(_GAME_SPECIAL):
            return False
        # "God of War" must not accept "God of War II".
        last = words.index(tokens[-1])
        if last + 1 < len(words) and words[last + 1] in _SEQUELS:
            return False
        key, aliases = _platform(owner)
        if key in _OTHER_PLATFORMS and rejected(_OTHER_PLATFORMS[key]):
            return False
        return any(re.search(rf"\b{re.escape(alias)}\b", listing) for alias in aliases if alias)

    artist = [token for token in _normalize(owner).split() if token not in _STOPWORDS]
    if any(token not in words for token in artist) or rejected(_MUSIC_REJECT):
        return False
    return bool(re.search(r"\b(vinyl|lp|2lp|record)\b", listing))


def classify_listing(category: str, listing_title: str, condition_id: str) -> Optional[str]:
    """Return the edition a listing represents, or None when it does not say."""
    listing = _normalize(listing_title)
    if category == "Music":
        if re.search(r"\b(limited|colou?red|colou?r vinyl|numbered|exclusive|variant|rsd|record store day|splatter|marbled?)\b", listing):
            return "limited"
        if re.search(r"\b(repress|reissue|remaster(ed)?)\b", listing):
            return "repress"
        return "standard"
    if re.search(r"\b(disc only|game only|cart only|cartridge only|loose)\b", listing):
        return "loose"
    if re.search(r"\b(no manual|missing manual|without manual|no case)\b", listing):
        return None
    if str(condition_id) == "1000" or re.search(r"\b(sealed|brand new)\b", listing):
        return "new"
    if re.search(r"\b(cib|complete|manual)\b", listing):
        return "cib"
    return None


def matching_listings(category: str, title: str, owner: str, listings: Iterable[Listing]) -> List[dict]:
    """Listings for this item, each with the edition it counts towards (None when unstated)."""
    return [
        {
            "item_id": item_id, "title": listing_title, "price": price, "url": url,
            "edition": classify_listing(category, listing_title, condition_id),
        }
        for listing_title, price, condition_id, url, item_id in listings
        if price > 0 and listing_matches(category, listing_title, title, owner)
    ]


def group_listings(
    category: str, title: str, owner: str, listings: Iterable[Listing], excluded: Iterable[str] = ()
) -> dict:
    """Median, lowest and count per edition."""
    grouped: dict = {}
    skip = set(excluded)
    for row in matching_listings(category, title, owner, listings):
        edition, price, url = row["edition"], row["price"], row["url"]
        if edition and row["item_id"] not in skip:
            grouped.setdefault(edition, []).append((price, url))
    search_url = web_search_url(category, title, owner)
    return {
        edition: {
            "value": round(statistics.median(price for price, _ in rows), 2),
            "low": round(min(price for price, _ in rows), 2),
            "count": len(rows),
            "url": search_url,
        }
        for edition, rows in grouped.items()
    }


def parse_listings(payload, list_key: str, price_key: str) -> List[Listing]:
    rows = payload.get(list_key) if isinstance(payload, dict) else None
    listings: List[Listing] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        price = row.get(price_key)
        if not isinstance(price, dict) or price.get("currency") != "USD":
            continue
        try:
            value = float(price.get("value"))
        except (TypeError, ValueError):
            continue
        listings.append((
            str(row.get("title") or ""), value, str(row.get("conditionId") or ""),
            str(row.get("itemWebUrl") or ""), str(row.get("itemId") or ""),
        ))
    return listings
