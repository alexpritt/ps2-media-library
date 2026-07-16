import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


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
