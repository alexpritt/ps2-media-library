import unittest

from fastapi.testclient import TestClient

import main


class AdminAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def test_login_success_returns_token(self):
        res = self.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        self.assertEqual(res.status_code, 200)
        token = res.json().get("token")
        self.assertTrue(token)

    def test_login_failure_wrong_password(self):
        res = self.client.post("/api/admin/login", json={"password": "definitely-wrong"})
        self.assertEqual(res.status_code, 401)

    def test_protected_endpoint_rejects_missing_token(self):
        res = self.client.post(
            "/api/media",
            json={"title": "Unauthorized Item", "category": "Games", "genre": "Action"},
        )
        self.assertEqual(res.status_code, 401)

    def test_protected_endpoint_rejects_invalid_token(self):
        res = self.client.post(
            "/api/media",
            json={"title": "Unauthorized Item", "category": "Games", "genre": "Action"},
            headers={"Authorization": "Bearer not-a-real-token"},
        )
        self.assertEqual(res.status_code, 401)

    def test_logout_invalidates_token(self):
        login_res = self.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        token = login_res.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        logout_res = self.client.post("/api/admin/logout", headers=headers)
        self.assertEqual(logout_res.status_code, 200)

        # Token should no longer work for a protected call.
        res = self.client.post(
            "/api/media",
            json={"title": "Post Logout Item", "category": "Games", "genre": "Action"},
            headers=headers,
        )
        self.assertEqual(res.status_code, 401)


if __name__ == "__main__":
    unittest.main()
