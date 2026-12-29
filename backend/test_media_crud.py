import unittest
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine, select

import main


def test_startup_preserves_collection_without_creating_sample_games(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'startup.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"):
            main.on_startup()
            with Session(engine) as session:
                assert session.exec(select(main.MediaItem)).all() == []
                session.add(main.MediaItem(title="Owned Game", category="Games", platform="PlayStation 2", genre="Action"))
                session.commit()

            main.on_startup()
            with Session(engine) as session:
                items = session.exec(select(main.MediaItem)).all()
                assert [(item.title, item.platform) for item in items] == [("Owned Game", "PlayStation 2")]
    finally:
        engine.dispose()


def test_paged_collection_filters_and_bounds_concurrent_inserts(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pages.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            with Session(engine) as session:
                session.add_all([
                    main.MediaItem(title=f"Page {index}", category="Games", genre="Action",
                                   cover_image="data:image/png;base64,eA==")
                    for index in range(5)
                ])
                session.add(main.MediaItem(title="Other", category="Music", genre="Rock"))
                session.commit()
            headers = {"Prefer": "collection=paged, artwork=references"}
            first_response = client.get("/api/media", headers=headers, params={
                "category": "Games", "page_size": 2,
            })
            assert first_response.headers["vary"] == "Prefer"
            first = first_response.json()
            assert [item["title"] for item in first["items"]] == ["Page 0", "Page 1"]
            assert first["nextAfter"] == first["items"][-1]["id"]
            assert first["items"][0]["cover_image"].endswith("/artwork/cover_image")
            with Session(engine) as session:
                session.add(main.MediaItem(title="Later", category="Games", genre="Action"))
                session.commit()
            titles = [item["title"] for item in first["items"]]
            cursor = first["nextAfter"]
            while cursor is not None:
                response = client.get("/api/media", headers=headers, params={
                    "category": "Games", "page_size": 2, "after_id": cursor,
                    "through_id": first["throughId"],
                })
                assert response.status_code == 200
                page = response.json()
                assert page["throughId"] == first["throughId"]
                titles.extend(item["title"] for item in page["items"])
                cursor = page["nextAfter"]
            assert titles == [f"Page {index}" for index in range(5)]
            assert client.get("/api/media", headers=headers, params={"after_id": 1}).status_code == 422
            assert client.get("/api/media", headers=headers, params={"page_size": 501}).status_code == 422
            empty = client.get("/api/media", headers=headers, params={"search": "not found"})
            assert empty.headers["vary"] == "Prefer"
            assert empty.json() == {
                "items": [], "nextAfter": None, "throughId": None,
            }
    finally:
        engine.dispose()


def test_collection_overview_counts_games_and_matches_price_rules_without_metadata(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'overview.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            with Session(engine) as session:
                prices = [
                    ('{"average":{"cib":{"value":15.5}}}', "PlayStation 2"),
                    ('{"average":{"cib":{"value":-2}}}', "PlayStation 2"),
                    ('{"average":{"cib":{"value":true}}}', None),
                    ('{"average":{"cib":{"value":"12"}}}', None),
                    ('{"average":{"cib":{"value":1e999}}}', "Other"),
                    ('{"average":{"cib":{"value":5}},"invalid":NaN}', "Other"),
                    ("{broken", "Other"),
                ]
                session.add_all([
                    main.MediaItem(
                        title=f"Game {index}", category="Games", platform=platform, genre="Action",
                        price_data_json=price, notes="n" * 10000, cover_image="data:image/png;base64," + "A" * 10000,
                    )
                    for index, (price, platform) in enumerate(prices)
                ])
                session.add(main.MediaItem(
                    title="Album", category="Music", genre="Rock",
                    price_data_json='{"average":{"cib":{"value":100}}}',
                ))
                session.commit()
            response = client.get("/api/collection/overview")
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert len(response.content) < 400
            assert response.json() == {
                "totalGames": 7,
                "cibTotal": 13.5,
                "platformCounts": [
                    {"platform": "PlayStation 2", "count": 2},
                    {"platform": None, "count": 2},
                    {"platform": "Other", "count": 3},
                ],
            }
    finally:
        engine.dispose()


@pytest.mark.parametrize(("raw_price", "category", "expected"), [
    (None, "Games", 0),
    ("{broken", "Games", 0),
    ('{"average":{"cib":{"value":15.5}}}', "Games", 15.5),
    ('{"average":{"standard":{"value":-4.25}}}', "Music", -4.25),
    ('{"average":{"cib":{"value":true}}}', "Games", 0),
    ('{"average":{"cib":{"value":"12"}}}', "Games", 0),
    ('{"average":{"cib":{"value":1e999}}}', "Games", 0),
    ('{"average":{"cib":{"value":5}},"other":NaN}', "Games", 0),
    ('{"average":{"cib":{"value":9007199254740993}}}', "Games", 9007199254740992.0),
])
def test_collection_price_index_uses_browser_number_rules(raw_price, category, expected):
    assert main.collection.parse_collection_price(raw_price, category) == expected


def test_collection_index_and_requested_page_preserve_search_data_without_bulk_details(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'collection-index.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            with Session(engine) as session:
                session.add_all([
                    main.MediaItem(
                        id=1, title="First Game", category="Games", platform="PlayStation 2", genre="Action",
                        genres="Action, Adventure", publisher="Publisher", artist="Artist", rating="T",
                        cooperative="Yes", release_date="2005-04-03", year_released=2005, players=2,
                        star_rating=4, notes="searchable note", tags="favorite", format="Disc",
                        cover_image="data:image/png;base64," + "A" * 10000,
                        price_data_json=json.dumps({"average": {"cib": {"value": 15.5}}, "extra": "p" * 10000}),
                    ),
                    main.MediaItem(
                        id=2, title="Second Game", category="Games", platform="PlayStation 2", genre="Action",
                        spine_image="https://example.com/spine.png",
                        price_data_json='{"average":{"cib":{"value":"12"}}}',
                    ),
                    main.MediaItem(
                        id=3, title="Other Platform", category="Games", platform="Other", genre="Action",
                        price_data_json='{"average":{"cib":{"value":true}}}',
                    ),
                    main.MediaItem(
                        id=4, title="Album", category="Music", genre="Rock",
                        price_data_json='{"average":{"standard":{"value":-2},"cib":{"value":100}}}',
                    ),
                ])
                session.commit()

            index = client.get("/api/collection/index", params={"category": "Games", "platform": "PlayStation 2"})
            assert index.status_code == 200
            assert index.headers["cache-control"] == "no-store"
            assert len(index.content) < 2000
            first, second = index.json()
            assert first == {
                "id": 1, "title": "First Game", "category": "Games", "platform": "PlayStation 2",
                "genre": "Action", "genres": "Action, Adventure", "publisher": "Publisher", "artist": "Artist",
                "rating": "T", "cooperative": "Yes", "release_date": "2005-04-03", "year_released": 2005,
                "players": 2, "star_rating": 4, "notes": "searchable note", "tags": "favorite", "priceValue": 15.5,
            }
            assert second["id"] == 2 and second["priceValue"] == 0
            assert client.get("/api/collection/index", params={"category": "Music"}).json()[0]["priceValue"] == -2
            assert client.get("/api/collection/index", params={"category": "Games", "platform": "missing"}).json() == []
            assert client.get("/api/collection/index", params={"category": "invalid"}).status_code == 422

            page = client.get("/api/collection/page", params=[("ids", 2), ("ids", 1)])
            assert page.status_code == 200
            assert page.headers["cache-control"] == "no-store"
            items = page.json()
            assert [item["id"] for item in items] == [2, 1]
            assert items[0]["spine_image"] == "https://example.com/spine.png"
            assert items[1]["cover_image"] == "/api/media/1/artwork/cover_image"
            assert items[1]["format"] == "Disc"
            assert len(items[1]["price_data_json"]) > 10000
            assert "A" * 10000 not in page.text

            for params in (
                [],
                [("ids", "bad")],
                [("ids", 0)],
                [("ids", 1), ("ids", 1)],
                [("ids", 9007199254740992)],
                [("ids", item_id) for item_id in range(1, 102)],
            ):
                assert client.get("/api/collection/page", params=params).status_code == 422
            with Session(engine) as session:
                session.delete(session.get(main.MediaItem, 2))
                session.commit()
            missing = client.get("/api/collection/page", params=[("ids", 1), ("ids", 2)])
            assert missing.status_code == 404
            assert missing.headers["cache-control"] == "no-store"
    finally:
        engine.dispose()


def test_share_links_survive_concurrent_creation_but_not_id_reuse(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'share.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            payload = {"title": "Original", "category": "Games", "genre": "Action", "price_data_json": "{}"}
            item = client.post("/api/media", json=payload, headers=headers).json()
            item_id = item["id"]
            barrier = Barrier(4)

            def share():
                barrier.wait(timeout=10)
                return client.post(f"/api/media/{item_id}/share-link")

            with ThreadPoolExecutor(max_workers=4) as pool:
                responses = list(pool.map(lambda _: share(), range(4)))
            assert all(response.status_code == 200 for response in responses)
            tokens = {response.json()["token"] for response in responses}
            assert len(tokens) == 1
            token = tokens.pop()
            shared = client.get(f"/api/shared-media/{token}")
            assert shared.json()["title"] == "Original"
            assert shared.headers["cache-control"] == "no-store"
            assert client.get("/api/shared-media/not-a-token").status_code == 404
            assert client.post("/api/media/999999999/share-link").status_code == 404

            assert client.put(
                f"/api/media/{item_id}", json={**payload, "id": item_id + 1}, headers=headers
            ).status_code == 422
            with patch.object(main.Session, "commit", side_effect=RuntimeError("simulated failure")):
                with pytest.raises(RuntimeError, match="simulated failure"):
                    client.delete(f"/api/media/{item_id}", headers=headers)
            assert client.get(f"/api/shared-media/{token}").json()["title"] == "Original"

            assert client.delete(f"/api/media/{item_id}", headers=headers).status_code == 200
            replacement = client.post(
                "/api/media", json={**payload, "id": item_id, "title": "Replacement"}, headers=headers
            )
            assert replacement.status_code == 200
            assert replacement.json()["id"] == item_id
            missing = client.get(f"/api/shared-media/{token}")
            assert missing.status_code == 404
            assert missing.headers["cache-control"] == "no-store"
            new_token = client.post(f"/api/media/{item_id}/share-link").json()["token"]
            assert new_token != token
            assert client.get(f"/api/shared-media/{new_token}").json()["title"] == "Replacement"
    finally:
        engine.dispose()


def test_share_creation_racing_with_deletion_leaves_no_link(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'share-race.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            item = client.post("/api/media", headers=headers, json={
                "title": "Race", "category": "Games", "genre": "Action", "price_data_json": "{}",
            }).json()
            barrier = Barrier(2)

            def share():
                barrier.wait(timeout=10)
                return client.post(f"/api/media/{item['id']}/share-link")

            def delete():
                barrier.wait(timeout=10)
                return client.delete(f"/api/media/{item['id']}", headers=headers)

            with ThreadPoolExecutor(max_workers=2) as pool:
                sharing = pool.submit(share)
                deleting = pool.submit(delete)
                share_response, delete_response = sharing.result(), deleting.result()
            assert delete_response.status_code == 200
            assert share_response.status_code in (200, 404)
            if share_response.status_code == 200:
                assert client.get(f"/api/shared-media/{share_response.json()['token']}").status_code == 404
            with Session(engine) as session:
                assert session.exec(select(main.MediaShareLink)).all() == []
    finally:
        engine.dispose()


class MediaCrudTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()
        login = cls.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        cls.headers = {"Authorization": f"Bearer {login.json()['token']}"}

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def _create_item(self, **overrides):
        payload = {
            "title": "CRUD Test Game",
            "category": "Games",
            "platform": "PlayStation 2",
            "genre": "Action",
        }
        payload.update(overrides)
        with patch.object(main, "fetch_and_store_price_data_for_item", return_value=False):
            res = self.client.post("/api/media", json=payload, headers=self.headers)
        return res

    def test_create_read_update_delete_round_trip(self):
        create_res = self._create_item(title="CRUD Round Trip Game")
        self.assertEqual(create_res.status_code, 200)
        item = create_res.json()
        item_id = item["id"]
        self.assertEqual(item["title"], "CRUD Round Trip Game")

        get_res = self.client.get(f"/api/media/{item_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["title"], "CRUD Round Trip Game")

        updated_payload = dict(item)
        updated_payload["title"] = "CRUD Round Trip Game (Updated)"
        updated_payload["notes"] = "updated via test"
        update_res = self.client.put(
            f"/api/media/{item_id}", json=updated_payload, headers=self.headers
        )
        self.assertEqual(update_res.status_code, 200)
        self.assertEqual(update_res.json()["title"], "CRUD Round Trip Game (Updated)")
        self.assertEqual(update_res.json()["notes"], "updated via test")

        delete_res = self.client.delete(f"/api/media/{item_id}", headers=self.headers)
        self.assertEqual(delete_res.status_code, 200)

        missing_res = self.client.get(f"/api/media/{item_id}")
        self.assertEqual(missing_res.status_code, 404)

    def test_title_only_game_fetch_does_not_update_matching_collection_item(self):
        created = self._create_item(title=f"Fetch Preview {uuid4()}", notes="Personal notes").json()
        item_id = created["id"]
        fetched = {
            "title": created["title"], "platform": created["platform"],
            "notes": "Provider notes", "coverImage": "new cover", "data_source": "launchbox",
        }
        try:
            with patch.object(main, "fetch_game_data_with_fallback", return_value=fetched):
                response = self.client.post(
                    "/api/launchbox/game-data",
                    json={"title": created["title"], "platform": created["platform"]},
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["notes"], "Provider notes")
                self.assertEqual(self.client.get(f"/api/media/{item_id}").json(), created)

                response = self.client.post(
                    "/api/launchbox/game-data",
                    json={"title": created["title"], "platform": created["platform"], "item_id": item_id},
                    headers=self.headers,
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.client.get(f"/api/media/{item_id}").json()["notes"], "Provider notes")
        finally:
            self.client.delete(f"/api/media/{item_id}", headers=self.headers)

    def test_collection_stream_preserves_filters_and_large_artwork(self):
        title = f"Stream {uuid4()}"
        image = "data:image/jpeg;base64," + "A" * 100000
        created = self._create_item(title=title, cover_image=image).json()
        try:
            response = self.client.get("/api/media", params={"search": title, "category": "Games"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["content-type"], "application/json")
            self.assertEqual(response.headers["vary"], "Prefer")
            self.assertEqual(response.json(), [created])
            self.assertEqual(self.client.get("/api/media", params={"search": title, "category": "Music"}).json(), [])
        finally:
            self.client.delete(f"/api/media/{created['id']}", headers=self.headers)

    def test_collection_artwork_references_keep_embedded_images_out_of_metadata(self):
        image_bytes = b"\x89PNG\r\n\x1a\n" + b"x" * 100000
        image = "data:image/png;base64," + base64.b64encode(image_bytes).decode("ascii")
        title = f"Lightweight {uuid4()}"
        created = self._create_item(
            title=title, cover_image=image, spine_image="https://example.com/spine.png",
            disc_image="data:image/svg+xml;utf8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%2F%3E",
        ).json()
        item_id = created["id"]
        try:
            response = self.client.get(
                "/api/media", params={"search": title},
                headers={"Prefer": "artwork=references"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertLess(len(response.content), 2000)
            item = response.json()[0]
            self.assertEqual(item["cover_image"], f"/api/media/{item_id}/artwork/cover_image")
            self.assertEqual(item["spine_image"], "https://example.com/spine.png")
            self.assertEqual(item["disc_image"], f"/api/media/{item_id}/artwork/disc_image")
            self.assertEqual(self.client.get(f"/api/media/{item_id}").json(), created)
            artwork = self.client.get(item["cover_image"])
            self.assertEqual(artwork.content, image_bytes)
            self.assertEqual(artwork.headers["content-type"], "image/png")
            self.assertEqual(artwork.headers["cache-control"], "no-store")
            self.assertIn("sandbox", artwork.headers["content-security-policy"])
            svg = self.client.get(item["disc_image"])
            self.assertEqual(svg.content, b'<svg xmlns="http://www.w3.org/2000/svg"/>')
            self.assertEqual(self.client.get(f"/api/media/{item_id}/artwork/spine_image").status_code, 404)
            self.assertEqual(self.client.get(f"/api/media/{item_id}/artwork/not_a_field").status_code, 422)
        finally:
            self.client.delete(f"/api/media/{item_id}", headers=self.headers)

    def test_artwork_decodes_browser_compatible_base64_data_urls(self):
        created = self._create_item(
            cover_image="data:image/png;base64,%2Bw%0A",
            disc_image="data:image/png;base64,%%%",
        ).json()
        try:
            base = f"/api/media/{created['id']}/artwork"
            response = self.client.get(f"{base}/cover_image")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, b"\xfb")
            self.assertEqual(self.client.get(f"{base}/disc_image").status_code, 422)
        finally:
            self.client.delete(f"/api/media/{created['id']}", headers=self.headers)

    def test_create_preserves_supplied_pricing_and_queues_when_missing(self):
        price = '{"average":{"cib":{"value":39.5}}}'
        payload = {
            "title": "Pricing Transfer Test",
            "category": "Games",
            "platform": "PlayStation 2",
            "genre": "Action",
            "price_data_json": price,
            "price_last_fetched_at": "2025-01-02T03:04:05Z",
        }
        with patch.object(main, "fetch_and_store_price_data_for_item", return_value=False) as fetch:
            response = self.client.post("/api/media", json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["price_data_json"], price)
            self.assertEqual(response.json()["price_last_fetched_at"], payload["price_last_fetched_at"])
            fetch.assert_not_called()
            self.client.delete(f"/api/media/{response.json()['id']}", headers=self.headers)

            payload["price_data_json"] = None
            response = self.client.post("/api/media", json=payload, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            fetch.assert_not_called()
            with Session(main.engine) as session:
                job = session.get(main.PriceJob, response.json()["id"])
                self.assertEqual(job.status, "queued")
            self.client.delete(f"/api/media/{response.json()['id']}", headers=self.headers)

    def test_wishlist_transfer_retries_do_not_create_duplicates(self):
        key = str(uuid4())
        payload = {
            "wishlistId": key,
            "wishlistKind": "music",
            "item": {"title": "Transfer Retry Album", "category": "Music", "genre": "Rock", "price_data_json": "{}"},
        }
        first = self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers)
        self.assertEqual(first.status_code, 200)
        item_id = first.json()["id"]
        try:
            payload["item"]["title"] = "Edited After Transfer"
            second = self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers)
            self.assertEqual(second.status_code, 409)
            self.assertEqual(len(self.client.get("/api/media", params={"search": "Transfer Retry Album"}).json()), 1)
            self.assertEqual(self.client.delete(f"/api/media/{item_id}", headers=self.headers).status_code, 200)
            self.assertEqual(self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers).status_code, 409)
        finally:
            self.client.delete(f"/api/media/{item_id}", headers=self.headers)

    def test_concurrent_wishlist_transfers_create_only_one_item(self):
        key = str(uuid4())
        payload = {
            "wishlistId": key, "wishlistKind": "games",
            "item": {"title": f"Concurrent Transfer {key}", "category": "Games", "genre": "Action", "price_data_json": "{}"},
        }
        barrier = Barrier(2)

        def transfer():
            barrier.wait(timeout=10)
            return self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers)

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: transfer(), range(2)))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        items = self.client.get("/api/media", params={"search": key}).json()
        self.assertEqual(len(items), 1)
        self.client.delete(f"/api/media/{items[0]['id']}", headers=self.headers)

    def test_wishlist_transfer_failure_rolls_back_item_and_marker(self):
        key = str(uuid4())
        payload = {
            "wishlistId": key, "wishlistKind": "music",
            "item": {"title": f"Rollback Transfer {key}", "category": "Music", "genre": "Rock", "price_data_json": "{}"},
        }
        with patch.object(main.Session, "commit", side_effect=RuntimeError("simulated failure")):
            with self.assertRaisesRegex(RuntimeError, "simulated failure"):
                self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers)
        self.assertEqual(self.client.get("/api/media", params={"search": key}).json(), [])
        retry = self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers)
        self.assertEqual(retry.status_code, 200)
        self.client.delete(f"/api/media/{retry.json()['id']}", headers=self.headers)

    def test_wishlist_transfer_requires_matching_kind_and_admin(self):
        payload = {
            "wishlistId": str(uuid4()), "wishlistKind": "games",
            "item": {"title": "Invalid Transfer", "category": "Music", "genre": "Rock"},
        }
        self.assertEqual(self.client.post("/api/wishlist/transfers/media", json=payload).status_code, 401)
        self.assertEqual(self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers).status_code, 422)
        payload["wishlistKind"] = "music"
        payload["item"]["id"] = 123
        self.assertEqual(self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers).status_code, 422)
        payload["item"].pop("id")
        payload["item"].pop("title")
        self.assertEqual(self.client.post("/api/wishlist/transfers/media", json=payload, headers=self.headers).status_code, 422)

    def test_update_missing_item_returns_404(self):
        res = self.client.put(
            "/api/media/999999999",
            json={"title": "Ghost", "category": "Games", "genre": "Action"},
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 404)

    def test_delete_missing_item_returns_404(self):
        res = self.client.delete("/api/media/999999999", headers=self.headers)
        self.assertEqual(res.status_code, 404)

    def test_list_media_includes_created_item(self):
        create_res = self._create_item(title="CRUD List Visibility Game")
        item_id = create_res.json()["id"]

        list_res = self.client.get("/api/media", params={"search": "CRUD List Visibility"})
        self.assertEqual(list_res.status_code, 200)
        titles = [entry["title"] for entry in list_res.json()]
        self.assertIn("CRUD List Visibility Game", titles)

        self.client.delete(f"/api/media/{item_id}", headers=self.headers)


if __name__ == "__main__":
    unittest.main()
