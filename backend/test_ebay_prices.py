import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from fastapi import HTTPException, Response
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

import ebay_market
import main

ADMIN = "Bearer ebay-test"


@pytest.fixture(autouse=True)
def isolated():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    main.admin_tokens["ebay-test"] = float("inf")
    with patch.object(main, "engine", engine), patch.object(main, "EBAY_CLIENT_ID", "id"), patch.object(
        main, "EBAY_CLIENT_SECRET", "secret"
    ), patch.object(main, "ebay_access_token", return_value="token"), patch.object(
        main, "DISCOGS_USER_TOKEN", ""
    ), patch.object(main, "PRICE_HISTORY_PUBLIC", False):
        yield engine
    main.admin_tokens.pop("ebay-test", None)
    main._pricing_response_cache.clear()
    main._pricing_blocked_until.clear()
    main._discogs_suggestions_off_until = 0.0
    engine.dispose()


def listing(title, value, condition="3000", currency="USD"):
    return {"title": title, "price": {"value": str(value), "currency": currency}, "conditionId": condition}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.content = b"x"

    def json(self):
        return self.payload


GAME_LISTINGS = {"itemSummaries": [
    listing("God of War PS2 disc only", 8),
    listing("God of War PS2 loose", 10),
    listing("God of War PlayStation 2 CIB", 20),
    listing("God of War PS2 factory sealed", 90, "1000"),
    listing("God of War II PS2 loose", 500),
    listing("God of War PS2 manual only", 2),
    listing("God of War PS2 collectors edition CIB", 300),
    listing("God of War PS2 complete", 999, currency="GBP"),
    listing("God of War PS2", 55),
]}


def game(**values):
    return main.MediaItem(title="God of War", category="Games", platform="PlayStation 2", genre="Action", **values)


def test_game_listings_are_grouped_by_stated_edition():
    listings = ebay_market.parse_listings(GAME_LISTINGS, "itemSummaries", "price")
    groups = ebay_market.group_listings("Games", "God of War", "PlayStation 2", listings)
    assert {edition: (row["value"], row["count"]) for edition, row in groups.items()} == {
        "loose": (9, 2), "cib": (20, 1), "new": (90, 1),
    }


def test_platform_names_match_listing_spellings_but_not_later_consoles():
    def matches(listing_title, platform):
        return ebay_market.listing_matches("Games", listing_title, "Halo", platform)

    assert matches("Halo Xbox complete", "Microsoft Xbox")
    assert not matches("Halo Xbox 360 complete", "Xbox")
    assert matches("Halo Wii complete", "Nintendo Wii")
    assert matches("Halo PS1 complete", "PlayStation")
    assert not matches("Halo PlayStation 2 complete", "PlayStation")


def test_game_fetch_uses_ebay_only_and_records_one_point_per_day(isolated):
    with Session(isolated) as session:
        item = game()
        session.add(item)
        session.commit()
        item_id = item.id
    with patch.object(main, "pricing_get", return_value=FakeResponse(GAME_LISTINGS)), patch.object(
        main, "fetch_catalog_price_data", side_effect=AssertionError("must not scrape")
    ):
        for _ in range(2):
            fetched = main.fetch_item_price_data(item_id, payload=None, authorization=ADMIN)

    data = json.loads(fetched.price_data_json)
    assert data["source"] == "ebay" and data["price_basis"] == "asking"
    assert data["average"]["cib"]["value"] == 20
    history = main.read_price_history(f"media:{item_id}", Response(), authorization=ADMIN)
    assert {(point.edition, point.kind, point.value) for point in history} == {
        ("loose", "asking", 9), ("cib", "asking", 20), ("new", "asking", 90),
    }


def test_discogs_failure_keeps_ebay_and_ebay_failure_keeps_dated_figures():
    item = main.MediaItem(title="Blue", category="Music", artist="Joni Mitchell", genre="Folk")
    listings = {"itemSummaries": [listing("Joni Mitchell Blue vinyl LP", 30)]}
    with patch.object(main, "DISCOGS_USER_TOKEN", "t"), patch.object(
        main, "fetch_catalog_price_data", side_effect=HTTPException(502, "down")
    ), patch.object(main, "pricing_get", return_value=FakeResponse(listings)):
        data = main.fetch_price_data_for_item(item)
    assert data["average"]["standard"]["value"] == 30
    main.apply_price_data_to_item(item, data)

    discogs = {"source": "discogs", "kind": "music", "average": {"standard": {"value": 41, "url": "u"}}}
    with patch.object(main, "DISCOGS_USER_TOKEN", "t"), patch.object(
        main, "fetch_catalog_price_data", return_value=discogs
    ), patch.object(main, "fetch_discogs_suggestions", return_value={}), patch.object(
        main, "pricing_get", side_effect=HTTPException(502, "down")
    ):
        main.apply_price_data_to_item(item, main.fetch_price_data_for_item(item))
    stored = json.loads(item.price_data_json)
    assert stored["average"]["standard"]["value"] == 41
    assert stored["markets"]["ebay"]["active"]["standard"]["value"] == 30


def test_refused_discogs_suggestions_do_not_block_discogs_lookups():
    url = "https://api.discogs.com/marketplace/price_suggestions/1"
    assert main.pricing_block_key(url) != main.pricing_block_key("https://api.discogs.com/releases/1")


def test_logged_prices_need_admin_and_valid_values(isolated):
    today = main.utc_now().date()

    def entry(**overrides):
        return main.PriceHistoryEntry(**{
            "subject": "wishlist:abc", "source": "other", "kind": "sold", "edition": "cib",
            "value": 12.5, "recorded_on": today.isoformat(), **overrides,
        })

    with pytest.raises(HTTPException) as refused:
        main.log_price(entry(), authorization=None)
    assert refused.value.status_code == 401
    for bad in (
        entry(value=0), entry(edition="mint"), entry(subject="media:999"),
        entry(recorded_on=(today + timedelta(days=5)).isoformat()), entry(recorded_on="soon"),
    ):
        with pytest.raises(HTTPException):
            main.log_price(bad, authorization=ADMIN)

    point = main.log_price(entry(), authorization=ADMIN)
    with pytest.raises(HTTPException):
        main.read_price_history("wishlist:abc", Response(), authorization=None)
    with patch.object(main, "PRICE_HISTORY_PUBLIC", True):
        assert len(main.read_price_history("wishlist:abc", Response(), authorization=None)) == 1
    main.remove_price_point(point.id, authorization=ADMIN)
    assert main.read_price_history("wishlist:abc", Response(), authorization=ADMIN) == []


def test_wishlist_edition_persists_and_history_leaves_with_the_item(isolated):
    item = {"wishlistId": "abc", "title": "God of War", "category": "Games", "owned_edition": "cib"}
    main.upsert_wishlist_game("abc", dict(item), authorization=ADMIN)
    # An older browser saving without the field must not clear it.
    saved = main.upsert_wishlist_game(
        "abc", {key: value for key, value in item.items() if key != "owned_edition"}, authorization=ADMIN
    )
    assert saved["owned_edition"] == "cib"
    main.log_price(main.PriceHistoryEntry(
        subject="wishlist:abc", source="ebay", kind="sold", edition="cib", value=9,
        recorded_on=main.utc_now().date().isoformat(),
    ), authorization=ADMIN)
    main.delete_wishlist_game("abc", authorization=ADMIN)
    with Session(isolated) as session:
        assert session.exec(select(main.PriceHistory)).all() == []


def test_barcode_is_searched_first_with_a_keyword_fallback():
    item = game(price_data_json=json.dumps({"barcode": "7-11719-70072-1"}))
    queries = []

    def search(url, params=None, **kwargs):
        queries.append(params)
        return FakeResponse({"itemSummaries": []} if "gtin" in params else GAME_LISTINGS)

    with patch.object(main, "pricing_get", side_effect=search):
        main.apply_price_data_to_item(item, main.fetch_price_data_for_item(item))
    assert queries[0]["gtin"] == "711719700721" and "q" not in queries[0]
    assert "q" in queries[1] and "gtin" not in queries[1]
    data = json.loads(item.price_data_json)
    assert data["barcode"] == "7-11719-70072-1" and data["average"]["cib"]["value"] == 20


def test_excluded_listings_leave_the_figures_and_todays_history(isolated):
    rows = {"itemSummaries": [
        {**listing("God of War PS2 loose", 10), "itemId": "a"},
        {**listing("God of War PS2 CIB", 20), "itemId": "b"},
    ]}
    with Session(isolated) as session:
        item = game()
        session.add(item)
        session.commit()
        item_id = item.id
    with patch.object(main, "pricing_get", return_value=FakeResponse(rows)):
        main.fetch_item_price_data(item_id, payload=None, authorization=ADMIN)
        with Session(isolated) as session:
            item = session.get(main.MediaItem, item_id)
            item.price_data_json = json.dumps({**json.loads(item.price_data_json), "ebay_excluded": ["a", "b"]})
            session.add(item)
            session.commit()
        fetched = main.fetch_item_price_data(item_id, payload=None, authorization=ADMIN)
        shown = main.ebay_listings(main.EbayListingsRequest(
            title="God of War", category="Games", platform="PlayStation 2", price_data_json=fetched.price_data_json,
        ), Response(), authorization=ADMIN)

    assert json.loads(fetched.price_data_json)["average"]["cib"]["value"] is None
    assert [row["excluded"] for row in shown["active"]] == [True, True]
    assert main.read_price_history(f"media:{item_id}", Response(), authorization=ADMIN) == []


def test_pasting_the_same_sales_twice_adds_them_once(isolated):
    today = main.utc_now().date().isoformat()
    batch = main.PriceHistoryBatch(subject="wishlist:abc", source="ebay", kind="sold", edition="cib", points=[
        main.LoggedPrice(value=12, recorded_on=today), main.LoggedPrice(value=12, recorded_on=today),
    ])
    assert main.log_prices(batch, authorization=ADMIN) == {"added": 2, "skipped": 0}
    assert main.log_prices(batch, authorization=ADMIN) == {"added": 0, "skipped": 2}


def test_price_records_older_than_a_year_are_removed(isolated):
    today = main.utc_now().date()
    old = (today - timedelta(days=366)).isoformat()
    kept = (today - timedelta(days=300)).isoformat()
    with Session(isolated) as session:
        session.add(game(price_data_json=json.dumps({
            "manual": {"cib": 25},
            "markets": {"ebay": {"fetched_at": f"{old}T00:00:00Z"}, "discogs": {"fetched_at": f"{kept}T00:00:00Z"}},
        })))
        for recorded_on in (old, kept):
            session.add(main.PriceHistory(
                subject="media:1", source="ebay", kind="sold", edition="cib", value=1, recorded_on=recorded_on,
            ))
        session.commit()

    main.run_price_maintenance()

    with Session(isolated) as session:
        data = json.loads(session.exec(select(main.MediaItem)).one().price_data_json)
        assert list(data["markets"]) == ["discogs"] and data["manual"] == {"cib": 25}
        assert [point.recorded_on for point in session.exec(select(main.PriceHistory)).all()] == [kept]
        snapshot = session.exec(select(main.CollectionValueSnapshot)).one()
        assert (snapshot.category, snapshot.value, snapshot.items) == ("Games", 25, 1)
    with pytest.raises(HTTPException):
        main.log_price(main.PriceHistoryEntry(
            subject="wishlist:abc", source="other", kind="sold", edition="cib", value=1, recorded_on=old,
        ), authorization=ADMIN)


def test_export_needs_admin_and_defuses_spreadsheet_formulas(isolated):
    with Session(isolated) as session:
        session.add(main.MediaItem(title="=SUM(A1)", category="Games", platform="PS2", genre="x"))
        session.add(main.PriceHistory(
            subject="media:1", source="ebay", kind="sold", edition="cib", value=3,
            recorded_on=main.utc_now().date().isoformat(),
        ))
        session.commit()
    with pytest.raises(HTTPException):
        main.export_price_history(authorization=None)
    body = main.export_price_history(authorization=ADMIN).body.decode("utf-8-sig")
    assert "'=SUM(A1),Games,PS2,collection,ebay,sold,cib,3.00" in body
