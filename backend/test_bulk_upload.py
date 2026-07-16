import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

import main


class BulkUploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()
        login = cls.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        cls.headers = {"Authorization": f"Bearer {login.json()['token']}"}

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def test_bulk_games_requires_platform(self):
        res = self.client.post(
            "/api/bulk/games",
            json={"items": ["God of War"], "platform": ""},
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 400)

    def test_bulk_games_success_row_returns_no_server_error(self):
        fake_game_data = {
            "title": "God of War",
            "gameGenres": ["Action"],
            "publishers": ["Sony"],
            "release_date": None,
            "year_released": 2005,
            "players": "1",
            "cooperative": "No",
            "notes": "test notes",
            "coverImage": None,
            "spineImage": None,
            "discImage": None,
            "launchbox_unavailable_resources": ["disc", "spine"],
            "launchbox_status": "Disc and spine art unavailable from LaunchBox.",
        }
        with patch.object(main, "fetch_game_data_with_fallback", return_value=fake_game_data):
            res = self.client.post(
                "/api/bulk/games",
                json={"items": ["God of War"], "platform": "PlayStation 2"},
                headers=self.headers,
            )

        self.assertEqual(res.status_code, 200)
        results = res.json()["results"]
        self.assertEqual(len(results), 1)
        row = results[0]
        self.assertEqual(row["status"], "success")
        self.assertIn("id", row)
        self.assertEqual(row["unavailable_resources"], ["disc", "spine"])
        self.assertEqual(row["status_note"], "Disc and spine art unavailable from LaunchBox.")

        # Clean up created item.
        self.client.delete(f"/api/media/{row['id']}", headers=self.headers)

    def test_bulk_games_row_error_does_not_abort_batch(self):
        def fake_fetch(title, platform):
            if title == "Broken Title":
                raise HTTPException(status_code=404, detail="Not found")
            return {
                "title": title,
                "gameGenres": ["Action"],
                "publishers": [],
                "release_date": None,
                "year_released": 2005,
                "players": None,
                "cooperative": "No",
                "notes": None,
                "coverImage": None,
                "spineImage": None,
                "discImage": None,
                "launchbox_unavailable_resources": [],
                "launchbox_status": "",
            }

        with patch.object(main, "fetch_game_data_with_fallback", side_effect=fake_fetch):
            res = self.client.post(
                "/api/bulk/games",
                json={"items": ["Broken Title", "Good Title"], "platform": "PlayStation 2"},
                headers=self.headers,
            )

        self.assertEqual(res.status_code, 200)
        results = res.json()["results"]
        self.assertEqual(results[0]["status"], "error")
        self.assertEqual(results[1]["status"], "success")
        self.client.delete(f"/api/media/{results[1]['id']}", headers=self.headers)

    def test_bulk_music_invalid_line_format(self):
        res = self.client.post(
            "/api/bulk/music",
            json={"items": ["No Dash Separator Here"]},
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 200)
        row = res.json()["results"][0]
        self.assertEqual(row["status"], "error")

    def test_bulk_music_success_row(self):
        fake_music_data = {"title": "Discovery", "artist": "Daft Punk", "coverImage": None}
        with patch.object(main, "fetch_music_album_data", return_value=fake_music_data):
            res = self.client.post(
                "/api/bulk/music",
                json={"items": ["Discovery - Daft Punk"]},
                headers=self.headers,
            )
        self.assertEqual(res.status_code, 200)
        row = res.json()["results"][0]
        self.assertEqual(row["status"], "success")
        self.client.delete(f"/api/media/{row['id']}", headers=self.headers)


if __name__ == "__main__":
    unittest.main()
