import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlmodel import create_engine

import main


def test_existing_wishlist_database_migrates_metadata_and_detects_conflicts(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old-wishlist.db'}")
    try:
        with engine.begin() as connection:
            connection.execute(main.text("""
                CREATE TABLE wishlistgame (
                    id INTEGER PRIMARY KEY, wishlist_id VARCHAR NOT NULL UNIQUE,
                    title VARCHAR NOT NULL, category VARCHAR NOT NULL, platform VARCHAR,
                    genre VARCHAR, genres VARCHAR, year_released INTEGER, release_date VARCHAR,
                    rating VARCHAR, players INTEGER, cooperative VARCHAR, artist VARCHAR,
                    publisher VARCHAR, cover_image VARCHAR, spine_image VARCHAR, disc_image VARCHAR,
                    tags VARCHAR, notes VARCHAR, star_rating INTEGER, price_data_json VARCHAR,
                    price_last_fetched_at VARCHAR, sort_order INTEGER NOT NULL
                )
            """))
            connection.execute(main.text("""
                INSERT INTO wishlistgame (wishlist_id, title, category, notes, sort_order)
                VALUES ('old-entry', 'Existing Game', 'Games', 'keep me', 0)
            """))
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            main.on_startup()
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            old = client.get("/api/wishlist/games").json()[0]
            assert old["title"] == "Existing Game"
            assert old["notes"] == "keep me"
            assert old["format"] is None
            assert old["region"] is None

            updated = {**old, "format": "Disc", "region": "NTSC-U"}
            change = {"wishlistId": "old-entry", "base": old, "item": updated}
            response = client.post("/api/wishlist/games/changes/apply", json=change, headers=headers)
            assert response.status_code == 200
            assert response.json()["item"]["format"] == "Disc"
            assert response.json()["item"]["region"] == "NTSC-U"
            assert client.post("/api/wishlist/games/changes/apply", json=change, headers=headers).status_code == 200

            stale = {"wishlistId": "old-entry", "base": old, "item": {**old, "notes": "stale edit"}}
            conflict = client.post("/api/wishlist/games/changes/apply", json=stale, headers=headers)
            assert conflict.status_code == 409
            assert conflict.json()["detail"]["current"]["region"] == "NTSC-U"
            main.on_startup()
            stored = client.get("/api/wishlist/games").json()[0]
            assert (stored["format"], stored["region"], stored["notes"]) == ("Disc", "NTSC-U", "keep me")
    finally:
        engine.dispose()


def test_invalid_sync_preserves_all_existing_wishlist_items(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'wishlist.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            for item_id, title in [("first", "First Game"), ("second", "Second Game")]:
                response = client.post(
                    f"/api/wishlist/games/{item_id}", json={"title": title}, headers=headers
                )
                assert response.status_code == 200

            first = {"wishlistId": "first", "title": "Changed Title"}
            response = client.put("/api/wishlist/games/sync", json=[first], headers=headers)
            assert response.status_code == 428
            replacement_headers = {**headers, "X-Confirm-Wishlist-Replacement": "true"}
            for invalid in [{"title": "Missing ID"}, {"wishlistId": "  "}, {"wishlistId": "first"}]:
                response = client.put(
                    "/api/wishlist/games/sync", json=[first, invalid], headers=replacement_headers
                )
                assert response.status_code == 422
                items = client.get("/api/wishlist/games").json()
                assert [(item["wishlistId"], item["title"]) for item in items] == [
                    ("first", "First Game"), ("second", "Second Game")
                ]
    finally:
        engine.dispose()


def test_conditional_changes_merge_different_items_and_report_conflicts(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'changes.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            for item_id in ("first", "second"):
                assert client.post(
                    f"/api/wishlist/games/{item_id}", json={"title": item_id}, headers=headers
                ).status_code == 200
            original = {item["wishlistId"]: item for item in client.get("/api/wishlist/games").json()}

            first_update = {**original["first"], "notes": "server edit"}
            assert client.post("/api/wishlist/games/first", json=first_update, headers=headers).status_code == 200
            second_update = {**original["second"], "notes": "different item"}
            change = {"wishlistId": "second", "base": original["second"], "item": second_update}
            assert client.post("/api/wishlist/games/changes/apply", json=change, headers=headers).status_code == 200
            assert client.post("/api/wishlist/games/changes/apply", json=change, headers=headers).status_code == 200

            conflicting = {"wishlistId": "first", "base": original["first"], "item": {
                **original["first"], "notes": "local edit"
            }}
            response = client.post("/api/wishlist/games/changes/apply", json=conflicting, headers=headers)
            assert response.status_code == 409
            assert response.json()["detail"]["current"]["notes"] == "server edit"
            conflicting["base"] = response.json()["detail"]["current"]
            assert client.post("/api/wishlist/games/changes/apply", json=conflicting, headers=headers).status_code == 200
            stale_delete = {"wishlistId": "second", "base": original["second"], "item": None}
            assert client.post("/api/wishlist/games/changes/apply", json=stale_delete, headers=headers).status_code == 409
            items = {item["wishlistId"]: item for item in client.get("/api/wishlist/games").json()}
            assert items["first"]["notes"] == "local edit"
            assert items["second"]["notes"] == "different item"

            def submit(note):
                return client.post("/api/wishlist/games/changes/apply", headers=headers, json={
                    "wishlistId": "first", "base": items["first"], "item": {**items["first"], "notes": note}
                })

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(submit, ("concurrent one", "concurrent two")))
            assert sorted(response.status_code for response in responses) == [200, 409]
    finally:
        engine.dispose()


def test_synced_wishlists_preserve_concurrent_edits_and_deletions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'synced-wishlist.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            endpoint = "/api/wishlist/synced/music/changes"
            item = {"wishlistId": "album", "wishlistKind": "music", "category": "Music", "title": "Album"}
            create = {"wishlistId": "album", "baseRevision": 0, "item": item}
            assert client.post(endpoint, json=create).status_code == 401
            assert client.post(endpoint, json={
                "wishlistId": "missing", "baseRevision": 3, "item": None,
            }, headers=headers).status_code == 409
            assert client.post(endpoint, json=create, headers=headers).json()["revision"] == 1
            assert client.post(endpoint, json=create, headers=headers).json()["revision"] == 1
            assert client.post(endpoint, json={**create, "baseRevision": 3}, headers=headers).status_code == 409
            console_list = client.get("/api/wishlist/synced/console")
            assert console_list.headers["cache-control"] == "no-store"
            assert console_list.json() == []

            def submit(note):
                return client.post(endpoint, headers=headers, json={
                    "wishlistId": "album", "baseRevision": 1, "item": {**item, "notes": note},
                })

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(submit, ("one", "two")))
            assert sorted(response.status_code for response in responses) == [200, 409]
            winner = client.get("/api/wishlist/synced/music").json()[0]
            assert winner["revision"] == 2
            assert winner["item"]["notes"] in ("one", "two")
            delete = {"wishlistId": "album", "baseRevision": 2, "item": None}
            assert client.post(endpoint, json=delete, headers=headers).json()["revision"] == 3
            assert client.post(endpoint, json=create, headers=headers).status_code == 409
            assert client.get("/api/wishlist/synced/music").json() == [
                {"wishlistId": "album", "revision": 3, "item": None}
            ]
            assert client.post(endpoint, json={**create, "item": {**item, "title": None}}, headers=headers).status_code == 422
            main.on_startup()
            assert client.get("/api/wishlist/synced/music").json()[0]["revision"] == 3
    finally:
        engine.dispose()


class WishlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()
        login = cls.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        cls.headers = {"Authorization": f"Bearer {login.json()['token']}"}

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def test_upsert_get_delete_single_item(self):
        wishlist_id = "wishlist-test-item-1"
        create_res = self.client.post(
            f"/api/wishlist/games/{wishlist_id}",
            json={"title": "Wishlist Test Game", "category": "Games", "platform": "PlayStation 2"},
            headers=self.headers,
        )
        self.assertEqual(create_res.status_code, 200)
        self.assertEqual(create_res.json()["title"], "Wishlist Test Game")

        list_res = self.client.get("/api/wishlist/games")
        ids = [entry["wishlistId"] for entry in list_res.json()]
        self.assertIn(wishlist_id, ids)

        delete_res = self.client.delete(f"/api/wishlist/games/{wishlist_id}", headers=self.headers)
        self.assertEqual(delete_res.status_code, 200)

        list_after = self.client.get("/api/wishlist/games")
        ids_after = [entry["wishlistId"] for entry in list_after.json()]
        self.assertNotIn(wishlist_id, ids_after)

    def test_delete_missing_wishlist_item_returns_404(self):
        res = self.client.delete("/api/wishlist/games/does-not-exist", headers=self.headers)
        self.assertEqual(res.status_code, 404)

    def test_sync_upserts_and_removes_missing(self):
        seed = self.client.post(
            "/api/wishlist/games/sync-seed-item",
            json={"title": "Sync Seed Game", "category": "Games"},
            headers=self.headers,
        )
        self.assertEqual(seed.status_code, 200)

        sync_res = self.client.put(
            "/api/wishlist/games/sync",
            json=[{"wishlistId": "sync-new-item", "title": "Sync New Game", "category": "Games"}],
            headers={**self.headers, "X-Confirm-Wishlist-Replacement": "true"},
        )
        self.assertEqual(sync_res.status_code, 200)
        self.assertEqual(sync_res.json()["synced"], 1)

        ids = [entry["wishlistId"] for entry in self.client.get("/api/wishlist/games").json()]
        self.assertIn("sync-new-item", ids)
        self.assertNotIn("sync-seed-item", ids)

        self.client.delete("/api/wishlist/games/sync-new-item", headers=self.headers)

    def test_wishlist_write_requires_admin(self):
        res = self.client.post(
            "/api/wishlist/games/no-auth-item",
            json={"title": "No Auth Game", "category": "Games"},
        )
        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
