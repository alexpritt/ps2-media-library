import unittest

from fastapi.testclient import TestClient

import main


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
            headers=self.headers,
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
