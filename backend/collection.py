"""Collection models and read queries shared by the API."""

import base64
import json
import math
import re
from typing import Iterator, List, Literal, Optional
from urllib.parse import unquote_to_bytes

from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import case, func
from sqlalchemy.engine import Engine
from sqlmodel import Field, Session, SQLModel, select


class MediaItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    category: str
    platform: Optional[str] = None
    genre: str
    genres: Optional[str] = None
    release_date: Optional[str] = None
    year_released: Optional[int] = None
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
    gameplay_rating: Optional[int] = None
    plot_rating: Optional[int] = None
    price_data_json: Optional[str] = None
    price_last_fetched_at: Optional[str] = None


class MediaPage(SQLModel):
    items: List[MediaItem]
    nextAfter: Optional[int]
    throughId: Optional[int]


class CollectionIndexItem(SQLModel):
    id: int
    title: str
    category: str
    platform: Optional[str]
    genre: str
    genres: Optional[str]
    year_released: Optional[int]
    release_date: Optional[str]
    rating: Optional[str]
    players: Optional[int]
    cooperative: Optional[str]
    artist: Optional[str]
    publisher: Optional[str]
    tags: Optional[str]
    notes: Optional[str]
    star_rating: Optional[int]
    priceValue: float


ARTWORK_FIELDS = ("cover_image", "spine_image", "disc_image")
INDEX_FIELDS = tuple(name for name in CollectionIndexItem.__fields__ if name != "priceValue")


def parse_collection_price(raw_price: Optional[str], category: str) -> float:
    def reject_constant(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    if not raw_price:
        return 0.0
    try:
        data = json.loads(raw_price, parse_constant=reject_constant)
        average = data.get("average") if isinstance(data, dict) else None
        price = average.get("standard" if category == "Music" else "cib") if isinstance(average, dict) else None
        value = price.get("value") if isinstance(price, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = float(value)
            if math.isfinite(number):
                return number
    except (ValueError, TypeError, OverflowError):
        pass
    return 0.0


def referenced_media_query():
    columns = []
    for name in MediaItem.__fields__:
        column = getattr(MediaItem, name)
        if name in ARTWORK_FIELDS:
            embedded = func.substr(column, 1, 11) == "data:image/"
            columns.extend([
                case((embedded, None), else_=column).label(name),
                case((embedded, True), else_=False).label(f"_{name}_embedded"),
            ])
        else:
            columns.append(column)
    return select(*columns)


def serialize_referenced_media(item) -> dict:
    data = dict(item._mapping)
    for field in ARTWORK_FIELDS:
        if data.pop(f"_{field}_embedded"):
            data[field] = f"/api/media/{data['id']}/artwork/{field}"
    return data


def collection_overview(engine: Engine, response: Response) -> dict:
    counts = {}
    total = 0.0
    with Session(engine) as session:
        rows = session.exec(
            select(MediaItem.platform, MediaItem.price_data_json)
            .where(MediaItem.category == "Games")
            .order_by(MediaItem.id)
            .execution_options(yield_per=100)
        )
        for platform, raw_price in rows:
            counts[platform] = counts.get(platform, 0) + 1
            total += parse_collection_price(raw_price, "Games")
    if not math.isfinite(total):
        raise HTTPException(status_code=500, detail="Collection total is not finite")
    response.headers["Cache-Control"] = "no-store"
    return {
        "totalGames": sum(counts.values()),
        "cibTotal": total,
        "platformCounts": [{"platform": platform, "count": count} for platform, count in counts.items()],
    }


def collection_index(engine: Engine, category: str, platform: Optional[str]) -> StreamingResponse:
    columns = [getattr(MediaItem, name) for name in INDEX_FIELDS]
    query = select(*columns, MediaItem.price_data_json).where(MediaItem.category == category)
    if platform:
        query = query.where(MediaItem.platform == platform)
    query = query.order_by(MediaItem.id).execution_options(yield_per=100)

    def stream_items() -> Iterator[bytes]:
        with Session(engine) as session:
            rows = session.exec(query)
            yield b"["
            first = True
            for row in rows:
                data = dict(row._mapping)
                data["priceValue"] = parse_collection_price(data.pop("price_data_json"), category)
                if not first:
                    yield b","
                yield json.dumps(data).encode("utf-8")
                first = False
            yield b"]"

    return StreamingResponse(
        stream_items(), media_type="application/json", headers={"Cache-Control": "no-store"}
    )


def collection_page(engine: Engine, ids: List[int]) -> JSONResponse:
    if not ids or len(ids) > 100 or len(set(ids)) != len(ids) or any(
        item_id < 1 or item_id > 9007199254740991 for item_id in ids
    ):
        raise HTTPException(status_code=422, detail="Provide 1 to 100 unique valid item IDs")
    with Session(engine) as session:
        rows = session.exec(referenced_media_query().where(MediaItem.id.in_(ids))).all()
    items = {item["id"]: item for item in map(serialize_referenced_media, rows)}
    if len(items) != len(ids):
        raise HTTPException(
            status_code=404, detail="One or more collection items no longer exist",
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse([items[item_id] for item_id in ids], headers={"Cache-Control": "no-store"})


def read_media(
    engine: Engine,
    category: Optional[str],
    platform: Optional[str],
    genre: Optional[str],
    year_min: Optional[int],
    year_max: Optional[int],
    players: Optional[int],
    search: Optional[str],
    prefer: Optional[str],
    after_id: Optional[int],
    through_id: Optional[int],
    page_size: int,
) -> Response:
    with Session(engine) as session:
        preferences = {entry.strip() for entry in (prefer or "").split(",")}
        references = "artwork=references" in preferences
        paged = "collection=paged" in preferences
        if not paged and (after_id is not None or through_id is not None):
            raise HTTPException(status_code=422, detail="A paged collection request is required")
        if paged and ((after_id is None) != (through_id is None) or (
            after_id is not None and through_id is not None and after_id > through_id
        )):
            raise HTTPException(status_code=422, detail="Invalid collection cursor")
        if references:
            query = referenced_media_query()
        else:
            query = select(MediaItem)
        if category:
            query = query.where(MediaItem.category == category)
        if platform:
            query = query.where(MediaItem.platform == platform)
        if genre:
            query = query.where(MediaItem.genre == genre)
        if year_min is not None:
            query = query.where(MediaItem.year_released >= year_min)
        if year_max is not None:
            query = query.where(MediaItem.year_released <= year_max)
        if players is not None:
            query = query.where(MediaItem.players == players)
        if search:
            like_term = f"%{search}%"
            query = query.where(
                (MediaItem.title.ilike(like_term))
                | (MediaItem.artist.ilike(like_term))
                | (MediaItem.publisher.ilike(like_term))
                | (MediaItem.genre.ilike(like_term))
                | (MediaItem.genres.ilike(like_term))
                | (MediaItem.cooperative.ilike(like_term))
                | (MediaItem.tags.ilike(like_term))
                | (MediaItem.notes.ilike(like_term))
            )

        def serialize_item(item) -> dict:
            if not references:
                return item.dict()
            return serialize_referenced_media(item)

        if paged:
            bound = through_id
            if bound is None:
                bound = session.execute(query.with_only_columns(func.max(MediaItem.id))).scalar_one()
            if bound is None:
                return JSONResponse({"items": [], "nextAfter": None, "throughId": None}, headers={"Vary": "Prefer"})
            query = query.where(MediaItem.id <= bound)
            if after_id is not None:
                query = query.where(MediaItem.id > after_id)
            rows = session.exec(query.order_by(MediaItem.id).limit(page_size + 1)).all()
            items = [serialize_item(item) for item in rows[:page_size]]
            next_after = items[-1]["id"] if len(rows) > page_size else None
            return JSONResponse(
                {"items": items, "nextAfter": next_after, "throughId": bound}, headers={"Vary": "Prefer"}
            )

        def stream_items() -> Iterator[bytes]:
            with Session(engine) as stream_session:
                items = stream_session.exec(query.execution_options(yield_per=1))
                yield b"["
                first = True
                for item in items:
                    if not first:
                        yield b","
                    yield json.dumps(serialize_item(item)).encode("utf-8")
                    first = False
                yield b"]"

        return StreamingResponse(stream_items(), media_type="application/json", headers={"Vary": "Prefer"})


def read_media_artwork(
    engine: Engine, item_id: int, field: Literal["cover_image", "spine_image", "disc_image"]
) -> Response:
    column = getattr(MediaItem, field)
    with Session(engine) as session:
        artwork = session.exec(select(column).where(MediaItem.id == item_id)).first()
    if not artwork or not artwork.startswith("data:image/"):
        raise HTTPException(status_code=404, detail="Embedded artwork not found")
    header, separator, encoded = artwork.partition(",")
    parts = header[5:].split(";")
    media_type = parts[0].lower()
    if not separator or not re.fullmatch(r"image/[a-z0-9.+-]+", media_type):
        raise HTTPException(status_code=422, detail="Invalid embedded artwork")
    try:
        content = unquote_to_bytes(encoded)
        if "base64" in [part.lower() for part in parts[1:]]:
            content = re.sub(rb"[\t\n\f\r ]", b"", content)
            if len(content) % 4 == 0:
                content = content.removesuffix(b"==").removesuffix(b"=")
            if len(content) % 4 == 1 or not re.fullmatch(rb"[A-Za-z0-9+/]*", content):
                raise ValueError("Invalid base64 artwork")
            content = base64.b64decode(content + b"=" * (-len(content) % 4), validate=True)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="Invalid embedded artwork") from exc
    return Response(content, media_type=media_type, headers={
        "Cache-Control": "no-store",
        "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
        "X-Content-Type-Options": "nosniff",
    })
