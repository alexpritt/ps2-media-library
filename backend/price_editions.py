"""Which price applies to the owned copy of an item.

frontend/src/collection.ts mirrors these rules; the collection page verifies that both agree.
"""

import json
import math
import re
from typing import Optional

EDITIONS = {"Games": ("loose", "cib", "new"), "Music": ("standard", "limited", "repress")}


def parse_price_data(raw_price: Optional[str]) -> dict:
    def reject_constant(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    if not raw_price:
        return {}
    try:
        data = json.loads(raw_price, parse_constant=reject_constant)
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def item_barcode(data: dict) -> str:
    """The saved UPC/EAN as digits, or "" when there is none."""
    digits = re.sub(r"[ -]", "", str(data.get("barcode") or ""))
    return digits if re.fullmatch(r"\d{8,14}", digits) else ""


def excluded_listings(data: dict) -> list:
    excluded = data.get("ebay_excluded")
    return [str(item_id) for item_id in excluded[:200]] if isinstance(excluded, list) else []


def _number(value) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def edition_value(data: dict, edition: str) -> Optional[float]:
    """A manually entered price wins over the fetched one."""
    manual = data.get("manual")
    value = _number(manual.get(edition)) if isinstance(manual, dict) else None
    if value is not None and value >= 0:
        return value
    average = data.get("average")
    entry = average.get(edition) if isinstance(average, dict) else None
    return _number(entry.get("value")) if isinstance(entry, dict) else None


def effective_edition(
    category: str, title: str, tags: Optional[str], owned_edition: Optional[str], data: dict
) -> Optional[str]:
    editions = EDITIONS.get(category)
    if not editions:
        return None
    if owned_edition in editions:
        return owned_edition
    text = f"{title or ''} {tags or ''}".lower()
    tag_list = {tag.strip() for tag in (tags or "").lower().split(",")}
    if category == "Games":
        if re.search(r"\bdisc[ -]only\b|\[loose\]", text) or "loose" in tag_list:
            return "loose"
        if re.search(r"\[sealed\]|\bfactory sealed\b", text) or "sealed" in tag_list:
            return "new"
        return "cib"
    if re.search(r"\blimited\b|\brsd\b|record store day", text):
        return "limited"
    if re.search(r"\brepress\b|\breissue\b", text):
        return "repress"
    if data.get("matched_edition") in editions:
        return data["matched_edition"]
    priced = [edition for edition in editions if edition_value(data, edition) is not None]
    return priced[0] if len(priced) == 1 else "standard"


def collection_value(
    raw_price: Optional[str], category: str, title: str = "", tags: Optional[str] = None,
    owned_edition: Optional[str] = None,
) -> float:
    data = parse_price_data(raw_price)
    edition = effective_edition(category, title, tags, owned_edition, data)
    value = edition_value(data, edition) if edition else None
    return value if value is not None else 0.0
