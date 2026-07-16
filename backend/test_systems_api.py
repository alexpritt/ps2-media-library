import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


class SystemsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()
        login = cls.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        cls.headers = {"Authorization": f"Bearer {login.json()['token']}"}

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def test_get_systems_includes_seeded_defaults(self):
        res = self.client.get("/api/systems")
        self.assertEqual(res.status_code, 200)
        ids = {entry["id"] for entry in res.json()}
        self.assertIn("ps2", ids)

    def test_create_system_slug_normalizes_punctuation_heavy_id(self):
        with patch.object(main, "fetch_image_data_uri", return_value=None):
            res = self.client.post(
                "/api/systems",
                json={"id": "My New! System++", "name": "My New System", "shortName": "MNS"},
                headers=self.headers,
            )
        self.assertEqual(res.status_code, 200)
        created_id = res.json()["id"]
        self.assertEqual(created_id, "my-new-system")

        # Route round-trip: update/delete must work with the normalized id.
        update_res = self.client.put(
            f"/api/systems/{created_id}",
            json={"name": "My New System Updated"},
            headers=self.headers,
        )
        self.assertEqual(update_res.status_code, 200)
        self.assertEqual(update_res.json()["name"], "My New System Updated")

        delete_res = self.client.delete(f"/api/systems/{created_id}", headers=self.headers)
        self.assertEqual(delete_res.status_code, 200)

    def test_create_system_missing_fields_rejected(self):
        res = self.client.post(
            "/api/systems",
            json={"id": "", "name": "", "shortName": ""},
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 400)

    def test_create_duplicate_system_id_conflicts(self):
        with patch.object(main, "fetch_image_data_uri", return_value=None):
            first = self.client.post(
                "/api/systems",
                json={"id": "dup-system", "name": "Dup System", "shortName": "DUP"},
                headers=self.headers,
            )
            self.assertEqual(first.status_code, 200)
            second = self.client.post(
                "/api/systems",
                json={"id": "dup-system", "name": "Dup System Again", "shortName": "DUP2"},
                headers=self.headers,
            )
        self.assertEqual(second.status_code, 409)
        self.client.delete("/api/systems/dup-system", headers=self.headers)

    def test_reorder_systems_persists_display_order(self):
        with patch.object(main, "fetch_image_data_uri", return_value=None):
            self.client.post(
                "/api/systems",
                json={"id": "reorder-a", "name": "Reorder A", "shortName": "RA"},
                headers=self.headers,
            )
            self.client.post(
                "/api/systems",
                json={"id": "reorder-b", "name": "Reorder B", "shortName": "RB"},
                headers=self.headers,
            )

        reorder_res = self.client.patch(
            "/api/systems/reorder",
            json={"order": ["reorder-b", "reorder-a"]},
            headers=self.headers,
        )
        self.assertEqual(reorder_res.status_code, 200)

        systems = {entry["id"]: entry for entry in self.client.get("/api/systems").json()}
        self.assertLess(systems["reorder-b"]["displayOrder"], systems["reorder-a"]["displayOrder"])

        self.client.delete("/api/systems/reorder-a", headers=self.headers)
        self.client.delete("/api/systems/reorder-b", headers=self.headers)

    def test_delete_missing_system_returns_404(self):
        res = self.client.delete("/api/systems/does-not-exist", headers=self.headers)
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
