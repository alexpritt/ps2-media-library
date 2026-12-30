"""Dated price points per item: recorded from fetches, or logged by the admin."""

import json
from collections import Counter
from datetime import date, timedelta
from typing import List, Optional

from sqlmodel import Field, Session, SQLModel, select

from collection import MediaItem
from price_editions import collection_value, parse_price_data

# price_data_json "markets" key -> kind shown in the chart
FETCHED_KINDS = {"active": "asking", "sold": "sold", "suggested": "suggested"}
# Nothing price related is kept longer than this.
RETENTION_DAYS = 365


class PriceHistory(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    subject: str = Field(index=True)  # "media:<id>" or "wishlist:<wishlistId>"
    source: str
    kind: str
    edition: str
    value: float
    count: Optional[int] = None
    recorded_on: str  # YYYY-MM-DD
    origin: str = "auto"
    note: Optional[str] = None


class CollectionValueSnapshot(SQLModel, table=True):
    recorded_on: str = Field(primary_key=True)
    category: str = Field(primary_key=True)
    value: float
    items: int
    priced: int


def retention_cutoff(today: date) -> str:
    return (today - timedelta(days=RETENTION_DAYS)).isoformat()


def record_fetched_prices(session: Session, subject: str, price_data: dict, today: str) -> None:
    """Keep one point per source, kind and edition per day."""
    markets = price_data.get("markets") if isinstance(price_data, dict) else None
    for source, market in (markets or {}).items():
        # A market kept from an earlier fetch is not a new observation.
        if str(market.get("fetched_at", ""))[:10] != today:
            continue
        # A refetch today, say after excluding a listing, replaces what was recorded earlier today.
        current = {
            (kind, edition)
            for key, kind in FETCHED_KINDS.items()
            for edition, entry in (market.get(key) or {}).items()
            if isinstance(entry, dict) and isinstance(entry.get("value"), (int, float))
        }
        for stale in session.exec(select(PriceHistory).where(
            PriceHistory.subject == subject, PriceHistory.source == source,
            PriceHistory.recorded_on == today, PriceHistory.origin == "auto",
        )).all():
            if (stale.kind, stale.edition) not in current:
                session.delete(stale)
        for key, kind in FETCHED_KINDS.items():
            for edition, entry in (market.get(key) or {}).items():
                value = entry.get("value") if isinstance(entry, dict) else None
                if not isinstance(value, (int, float)):
                    continue
                point = session.exec(select(PriceHistory).where(
                    PriceHistory.subject == subject, PriceHistory.source == source,
                    PriceHistory.kind == kind, PriceHistory.edition == edition,
                    PriceHistory.recorded_on == today, PriceHistory.origin == "auto",
                )).first() or PriceHistory(
                    subject=subject, source=source, kind=kind, edition=edition, value=0, recorded_on=today,
                )
                point.value = float(value)
                point.count = entry.get("count")
                session.add(point)


def log_price_points(session: Session, points: List[PriceHistory]) -> List[PriceHistory]:
    """Add logged prices, so pasting the same results twice does not count them twice.

    Two equal sales on one day within a single paste are both kept.
    """
    def key(point: PriceHistory):
        return (point.subject, point.source, point.kind, point.edition, point.value, point.recorded_on, point.note)

    existing = Counter()
    for subject in {point.subject for point in points}:
        existing.update(key(row) for row in session.exec(select(PriceHistory).where(
            PriceHistory.subject == subject, PriceHistory.origin == "logged",
        )).all())
    added = []
    for point in points:
        if existing[key(point)] > 0:
            existing[key(point)] -= 1
            continue
        session.add(point)
        added.append(point)
    return added


def purge_old_price_data(session: Session, today: date) -> int:
    cutoff = retention_cutoff(today)
    removed = 0
    for model in (PriceHistory, CollectionValueSnapshot):
        for row in session.exec(select(model).where(model.recorded_on < cutoff)).all():
            session.delete(row)
            removed += 1
    for item in session.exec(select(MediaItem).where(MediaItem.price_data_json.is_not(None))).all():
        data = parse_price_data(item.price_data_json)
        markets = data.get("markets")
        if not isinstance(markets, dict):
            continue
        kept = {
            source: market for source, market in markets.items()
            if not isinstance(market, dict) or str(market.get("fetched_at") or cutoff)[:10] >= cutoff
        }
        if len(kept) != len(markets):
            data["markets"] = kept
            item.price_data_json = json.dumps(data, separators=(",", ":"))
            session.add(item)
            removed += len(markets) - len(kept)
    return removed


def snapshot_collection_value(session: Session, today: str) -> None:
    for category in ("Games", "Music"):
        rows = session.exec(select(
            MediaItem.price_data_json, MediaItem.title, MediaItem.tags, MediaItem.owned_edition,
        ).where(MediaItem.category == category)).all()
        values = [collection_value(raw, category, title, tags, edition) for raw, title, tags, edition in rows]
        priced = sum(1 for value in values if value > 0)
        snapshot = session.get(CollectionValueSnapshot, (today, category))
        if not snapshot:
            if not priced:
                continue
            snapshot = CollectionValueSnapshot(recorded_on=today, category=category, value=0, items=0, priced=0)
        snapshot.value, snapshot.items, snapshot.priced = round(sum(values), 2), len(values), priced
        session.add(snapshot)


def delete_price_history(session: Session, subject: str) -> None:
    for point in session.exec(select(PriceHistory).where(PriceHistory.subject == subject)).all():
        session.delete(point)


def move_price_history(session: Session, source_subject: str, target_subject: str) -> None:
    for point in session.exec(select(PriceHistory).where(PriceHistory.subject == source_subject)).all():
        point.subject = target_subject
        session.add(point)
