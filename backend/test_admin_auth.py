import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

import admin_auth
import main


class AdminAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def setUp(self):
        admin_auth._failures.clear()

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

    def test_api_refuses_to_start_without_password(self):
        with patch.object(main, "ADMIN_PASSWORD", ""):
            with self.assertRaisesRegex(RuntimeError, "ADMIN_PASSWORD"):
                main.on_startup()

    def test_sessions_expire(self):
        with patch.object(admin_auth.time, "monotonic", return_value=100):
            token = admin_auth.login("password", "password", "expiry-test")
        with patch.object(admin_auth.time, "monotonic", return_value=100 + admin_auth.SESSION_SECONDS):
            with self.assertRaises(HTTPException) as caught:
                admin_auth.require_admin(f"Bearer {token}")
        self.assertEqual(caught.exception.status_code, 401)
        self.assertNotIn(token, admin_auth.tokens)

    def test_login_limit_expires_and_is_scoped_to_client(self):
        with patch.object(admin_auth.time, "monotonic", return_value=100):
            for _ in range(admin_auth.LOGIN_ATTEMPTS):
                with self.assertRaises(HTTPException) as caught:
                    admin_auth.login("wrong", "password", "blocked-client")
                self.assertEqual(caught.exception.status_code, 401)
            with self.assertRaises(HTTPException) as caught:
                admin_auth.login("password", "password", "blocked-client")
            self.assertEqual(caught.exception.status_code, 429)
            self.assertIn("Retry-After", caught.exception.headers)
            self.assertTrue(admin_auth.login("password", "password", "other-client"))
        with patch.object(admin_auth.time, "monotonic", return_value=100 + admin_auth.LOGIN_WINDOW_SECONDS):
            self.assertTrue(admin_auth.login("password", "password", "blocked-client"))


if __name__ == "__main__":
    unittest.main()
