import unittest
from unittest.mock import patch
from datetime import datetime, timezone

import main
import music_releases
import requests
from fastapi import HTTPException


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise HTTPException(status_code=self.status_code, detail="request failed")


class VinylReleaseTests(unittest.TestCase):
    release_id = "f31f2430-2d53-45f5-9c2c-bd83ea57e48a"
    release = {
        "title": "Discovery", "date": "2021", "country": "US",
        "disambiguation": "limited blue vinyl", "artist-credit": [{"name": "Daft Punk"}],
        "media": [{"format": "Vinyl", "tracks": [{"title": "One More Time"}]}],
    }

    def test_selected_release_uses_only_approved_front_art_and_track_listing(self):
        def get(url, **kwargs):
            if "musicbrainz.org" in url:
                return FakeResponse(self.release)
            self.assertIn(self.release_id, url)
            return FakeResponse({"images": [
                {"front": False, "approved": True, "image": "https://example.com/back.jpg"},
                {"front": True, "approved": False, "image": "https://example.com/unapproved.jpg"},
                {"front": True, "approved": True, "image": "https://example.com/front.jpg", "thumbnails": {"500": "https://example.com/front-500.jpg"}},
            ]})
        result = music_releases.fetch_release(self.release_id, "musicbrainz", get)
        self.assertEqual(result["images"], ["https://example.com/front-500.jpg"])
        self.assertIn("limited blue vinyl", result["notes"])
        self.assertIn("Track listing:\n1. One More Time", result["notes"])
        self.assertIn(self.release_id, result["source_url"])

    def test_discogs_release_notes_are_included_with_source_attribution(self):
        release = {
            "title": "Discovery", "year": 2001, "country": "UK", "notes": "  Original 2001 pressing.  ",
            "artists": [{"name": "Daft Punk"}], "tracklist": [], "labels": [],
            "styles": ["House", "Synth-pop"], "genres": ["Electronic"],
            "formats": [{"name": "Vinyl", "text": "Blue", "descriptions": ["LP", "Limited Edition"]}],
        }
        with patch.object(main, "pricing_get", return_value=FakeResponse(release)) as get:
            result = music_releases.fetch_release("123", "discogs", main.pricing_get)
        get.assert_called_once_with("https://api.discogs.com/releases/123")
        self.assertIn("Release notes (Discogs):\nOriginal 2001 pressing.", result["notes"])
        self.assertEqual(result["genre"], "House, Synth-pop, Electronic")
        self.assertEqual(result["suggested_tags"], ["Blue", "Limited Edition", "Original 2001 pressing"])
        self.assertIn("Limited Edition", result["edition"])

    def test_discogs_search_includes_edition_catalog_and_page(self):
        response = FakeResponse({"results": [{
            "id": 123, "title": "Daft Punk - Discovery", "year": 2001, "country": "UK",
            "format": ["Vinyl", "LP", "Blue"], "label": ["Virgin"], "catno": "V123",
        }]})
        with patch.object(main, "pricing_get", return_value=response) as get:
            result = music_releases.search_releases("Discovery", "Daft Punk", "discogs", get, page=2)
        self.assertEqual(get.call_args.kwargs["params"]["page"], 2)
        self.assertEqual(result[0]["edition"], "Vinyl, LP, Blue")
        self.assertEqual((result[0]["label"], result[0]["catalog_number"]), ("Virgin", "V123"))

    def test_music_fetch_updates_both_genre_fields_without_discarding_populated_genres(self):
        item = main.MediaItem(title="Album", artist="Artist", category="Music", genre="Rock", genres="Rock, Indie Rock")
        with patch.object(main, "fetch_music_album_data", return_value={"genre": "House, Electronic"}):
            main.process_fetch_tool_music_item(item, "details", False)
            self.assertEqual((item.genre, item.genres), ("Rock", "Rock, Indie Rock"))
            main.process_fetch_tool_music_item(item, "details", True)
            self.assertEqual((item.genre, item.genres), ("House", "House, Electronic"))

    def test_missing_release_art_is_explicit_not_base_album_fallback(self):
        response = requests.Response()
        response.status_code = 404
        with patch.object(main, "pricing_get", side_effect=[
            FakeResponse(self.release), requests.HTTPError(response=response),
        ]) as get:
            result = music_releases.fetch_release(self.release_id, "musicbrainz", get)
        self.assertEqual(result["images"], [])
        self.assertIn("specific release", result["status_note"])
        self.assertEqual(get.call_count, 2)

    def test_artwork_outage_preserves_release_details_and_reports_failure(self):
        for error in [HTTPException(status_code=503, detail="rate-limited"), requests.Timeout("timeout")]:
            with self.subTest(error=type(error).__name__), patch.object(
                main, "pricing_get", side_effect=[FakeResponse(self.release), error]
            ) as get:
                result = music_releases.fetch_release(self.release_id, "musicbrainz", get)
            self.assertEqual(result["images"], [])
            self.assertIn("Cover Art Archive is unavailable", result["status_note"])
            self.assertIn("limited blue vinyl", result["notes"])
            self.assertEqual(result["release_date"], "2021")
            self.assertEqual(get.call_count, 2)

    def test_release_search_outages_are_reported_without_empty_success(self):
        main.admin_tokens["release-search-token"] = float("inf")
        try:
            for error in [requests.Timeout("timeout"), HTTPException(status_code=503, detail="provider refused request")]:
                with self.subTest(error=type(error).__name__), patch.object(main, "pricing_get", side_effect=error):
                    with self.assertRaises(HTTPException) as caught:
                        main.search_music_releases(
                            main.MusicReleaseSearchRequest(title="Discovery", artist="Daft Punk"),
                            authorization="Bearer release-search-token",
                        )
                self.assertEqual(caught.exception.status_code, 502 if isinstance(error, requests.Timeout) else 503)
        finally:
            main.admin_tokens.pop("release-search-token", None)

    def test_release_metadata_outages_are_reported_without_partial_success(self):
        main.admin_tokens["release-data-token"] = float("inf")
        try:
            for error in [requests.Timeout("timeout"), HTTPException(status_code=503, detail="provider refused request")]:
                with self.subTest(error=type(error).__name__), patch.object(main, "pricing_get", side_effect=error):
                    with self.assertRaises(HTTPException) as caught:
                        main.get_music_release(
                            main.MusicReleaseRequest(release_id=self.release_id),
                            authorization="Bearer release-data-token",
                        )
                self.assertEqual(caught.exception.status_code, 502 if isinstance(error, requests.Timeout) else 503)
        finally:
            main.admin_tokens.pop("release-data-token", None)

    def test_invalid_release_id_does_not_request_arbitrary_urls(self):
        with patch.object(main, "pricing_get") as get:
            with self.assertRaises(HTTPException) as caught:
                music_releases.fetch_release("../other", "musicbrainz", get)
        self.assertEqual(caught.exception.status_code, 400)
        get.assert_not_called()

    def test_release_search_includes_pressing_disambiguation(self):
        with patch.object(main, "pricing_get", return_value=FakeResponse({"releases": [
            {"id": self.release_id, "title": "Discovery", "date": "2021", "country": "US", "disambiguation": "blue vinyl"},
        ]})) as get:
            result = music_releases.search_releases("Discovery", "Daft Punk", "musicbrainz", get)
        self.assertEqual(result[0]["edition"], "blue vinyl")
        self.assertIn('format:"12\\" Vinyl"', get.call_args.kwargs["params"]["query"])
        self.assertEqual(main.metadata_lookup_title("Discovery [Limited Blue Vinyl]"), "Discovery")

    def test_digital_track_listing_fills_blank_notes_but_preserves_existing_pressing_notes(self):
        with patch.object(main, "fetch_music_album_data", return_value={"notes": "Digital-release track listing (Deezer):\n1. Track", "status_note": "Digital release"}):
            blank = main.MediaItem(title="Album", artist="Artist", category="Music", genre="")
            main.process_fetch_tool_music_item(blank, "details", False)
            self.assertIn("Digital-release", blank.notes)
            owned = main.MediaItem(title="Album", artist="Artist", category="Music", genre="", notes="Selected physical pressing")
            main.process_fetch_tool_music_item(owned, "all", True)
            self.assertEqual(owned.notes, "Selected physical pressing")

    def test_bulk_fetch_refreshes_only_the_selected_physical_release(self):
        notes = f"My copy\n\nRelease: https://musicbrainz.org/release/{self.release_id}"
        item = main.MediaItem(title="Discovery [Blue Vinyl]", artist="Daft Punk", category="Music",
                              genre="Old", notes=notes, cover_image="existing")
        release = {"images": ["https://example.com/selected.jpg"], "genre": "",
                   "release_date": "2021-03-12", "notes": "provider notes", "status_note": "Selected pressing."}
        with patch.object(main, "fetch_release", return_value=release) as get, patch.object(
            main, "fetch_music_album_data", side_effect=AssertionError("digital metadata must not replace pressing")
        ):
            result = main.process_fetch_tool_music_item(item, "all", True)
        get.assert_called_once_with(self.release_id, "musicbrainz", main.pricing_get)
        self.assertEqual(item.cover_image, "https://example.com/selected.jpg")
        self.assertEqual(item.notes, notes)
        self.assertEqual(item.year_released, 2021)
        self.assertEqual(result["status_note"], "Selected pressing.")

    def test_missing_pressing_art_never_replaces_existing_art_with_digital_art(self):
        item = main.MediaItem(title="Discovery", artist="Daft Punk", category="Music", genre="",
                              notes=f"Release: https://musicbrainz.org/release/{self.release_id}",
                              cover_image="existing")
        with patch.object(main, "fetch_release", return_value={"images": [], "status_note": "No front art."}), patch.object(
            main, "fetch_music_album_data", side_effect=AssertionError("digital fallback prohibited")
        ):
            result = main.process_fetch_tool_music_item(item, "art", True)
        self.assertEqual(item.cover_image, "existing")
        self.assertEqual(result["status_note"], "No front art.")

    def test_unselected_limited_edition_does_not_receive_digital_art_or_dates(self):
        item = main.MediaItem(title="Discovery [Limited Blue Vinyl]", artist="Daft Punk", category="Music",
                              genre="", cover_image="existing", release_date="2022-01-01", year_released=2022)
        with patch.object(main, "fetch_music_album_data", return_value={
            "coverImage": "digital-cover", "release_date": "2001-01-01", "year_released": 2001,
            "genre": "Electronic",
        }):
            result = main.process_fetch_tool_music_item(item, "all", True)
        self.assertEqual((item.cover_image, item.release_date, item.year_released), ("existing", "2022-01-01", 2022))
        self.assertEqual(item.genre, "Electronic")
        self.assertIn("no pressing is selected", result["status_note"])

    def test_multiple_selected_pressings_require_review_without_provider_calls(self):
        item = main.MediaItem(title="Discovery", artist="Daft Punk", category="Music", genre="",
                              notes=f"Release: https://musicbrainz.org/release/{self.release_id}\n\nRelease: https://www.discogs.com/release/123")
        with patch.object(main, "fetch_release") as get:
            with self.assertRaises(HTTPException) as caught:
                main.process_fetch_tool_music_item(item, "all", True)
        self.assertEqual(caught.exception.status_code, 409)
        get.assert_not_called()

    def test_price_fetch_uses_exact_discogs_release_otherwise_estimates(self):
        item = main.MediaItem(title="Discovery", artist="Daft Punk", category="Music", genre="",
                              notes="Release: https://www.discogs.com/release/123")
        with patch.object(main, "fetch_discogs_release_price_data", return_value={"kind": "music"}) as get, patch.object(
            main, "fetch_discogs_price_data", side_effect=AssertionError("must not guess")
        ):
            main.fetch_price_data_for_item(item)
            get.assert_called_once_with(123)
        item.notes = f"Release: https://musicbrainz.org/release/{self.release_id}\nBarcode: 7 24384 96061 2"
        with patch.object(main, "fetch_discogs_price_data", return_value={"kind": "music"}) as estimate:
            main.fetch_price_data_for_item(item)
        estimate.assert_called_once_with("Discovery", "Daft Punk", "724384960612")

    def test_preview_returns_selected_release_result_without_persisting(self):
        notes = f"Release: https://musicbrainz.org/release/{self.release_id}"
        main.admin_tokens["preview-token"] = float("inf")
        try:
            with patch.object(main, "fetch_release", return_value={
                "images": [], "release_date": "2021-01-02", "status_note": "No front art."
            }):
                result = main.preview_music_fetch(main.MusicFetchPreviewRequest(
                    title="Discovery", artist="Daft Punk", notes=notes, mode="all", force=True,
                    cover_image="existing",
                ), authorization="Bearer preview-token")
        finally:
            main.admin_tokens.pop("preview-token", None)
        self.assertEqual(result["coverImage"], "existing")
        self.assertEqual(result["notes"], notes)
        self.assertEqual(result["status_note"], "No front art.")

    def test_explicit_digital_lookup_does_not_replace_selected_pressing_art_or_dates(self):
        main.admin_tokens["pressing-token"] = float("inf")
        try:
            with patch.object(main, "fetch_music_album_data", return_value={
                "genre": "Electronic", "coverImage": "digital-cover",
                "release_date": "2001-01-01", "year_released": 2001,
            }):
                result = main.fetch_music_data(main.DeezerMusicDataRequest(
                    title="Discovery", artist="Daft Punk",
                    notes=f"Release: https://musicbrainz.org/release/{self.release_id}",
                ), authorization="Bearer pressing-token")
        finally:
            main.admin_tokens.pop("pressing-token", None)
        self.assertEqual(result["genre"], "Electronic")
        self.assertIsNone(result["coverImage"])
        self.assertIsNone(result["release_date"])
        self.assertIsNone(result["year_released"])
        self.assertIn("selected physical pressing", result["status_note"])


class DeezerMusicDataTests(unittest.TestCase):
    def test_physical_edition_search_uses_base_album_and_preserves_ambiguity(self):
        title = "White Pony 20th Anniversary Deluxe Edition Box Set"
        candidates = [{"id": 1, "title": "White Pony", "artist": {"name": "Deftones"}}]
        with patch.object(main.requests, "get", return_value=FakeResponse({"data": candidates})) as get:
            found = main.search_deezer_albums(title, "Deftones")
        self.assertIn("Deftones%20White%20Pony&", get.call_args.args[0])
        self.assertEqual(main.choose_deezer_candidate(found, "Deftones", title)["id"], 1)
        with self.assertRaises(HTTPException) as context:
            main.choose_deezer_candidate(found + [{**candidates[0], "id": 2}], "Deftones", title)
        self.assertEqual(context.exception.status_code, 409)
        self.assertIn("Select a release", context.exception.detail)

    def test_deezer_api_error_is_not_reported_as_an_empty_search(self):
        with patch.object(main.requests, "get", return_value=FakeResponse({"error": {"message": "Quota exceeded"}})):
            with self.assertRaises(HTTPException) as context:
                main.search_deezer_albums("Nurture", "Porter Robinson")
        self.assertEqual(context.exception.status_code, 502)
        self.assertIn("Quota exceeded", context.exception.detail)

    def test_album_detail_transport_failure_is_not_silent_success(self):
        with patch.object(main.requests, "get", side_effect=requests.Timeout("timed out")):
            with self.assertRaises(HTTPException) as context:
                main.fetch_music_album_data("Nurture", "Porter Robinson", deezer_album_id=42)
        self.assertEqual(context.exception.status_code, 502)

    def test_album_fetch_preserves_physical_copy_label(self):
        title = "White Pony 20th Anniversary Deluxe Edition Box Set"
        with patch.object(main, "search_deezer_albums", return_value=[
            {"id": 1, "title": "White Pony", "artist": {"name": "Deftones"}}
        ]), patch.object(main.requests, "get", return_value=FakeResponse({"title": "White Pony"})):
            self.assertEqual(main.fetch_music_album_data(title, "Deftones")["title"], title)

    def test_fetch_music_album_data_includes_detail_fields(self):
        def fake_get(url, timeout=20, headers=None):
            if "search/album" in url:
                return FakeResponse(
                    {
                        "data": [
                            {
                                "id": 42,
                                "title": "Discovery",
                                "artist": {"name": "Daft Punk"},
                                "cover_medium": "https://images.example/discovery.jpg",
                            },
                            {
                                "id": 7,
                                "title": "Homework",
                                "artist": {"name": "Daft Punk"},
                                "cover_medium": "https://images.example/homework.jpg",
                            },
                        ]
                    }
                )
            if url.endswith("/album/42"):
                return FakeResponse(
                    {
                        "title": "Discovery",
                        "artist": {"name": "Daft Punk"},
                        "release_date": "2001-03-12",
                        "genres": {"data": [{"name": "Electronic"}]},
                        "cover_xl": "https://images.example/discovery-xl.jpg",
                    }
                )
            raise AssertionError(f"Unexpected URL {url}")

        with patch.object(main.requests, "get", side_effect=fake_get), patch.object(
            main, "fetch_image_data_uri", return_value="data:image/jpeg;base64,abc"
        ):
            data = main.fetch_music_album_data("Discovery", "Daft Punk")

        self.assertEqual(data["title"], "Discovery")
        self.assertEqual(data["artist"], "Daft Punk")
        self.assertEqual(data["genre"], "Electronic")
        self.assertEqual(data["release_date"], "2001-03-12")
        self.assertEqual(data["year_released"], 2001)
        self.assertEqual(data["coverImage"], "data:image/jpeg;base64,abc")

    def test_fetch_music_data_endpoint_trims_inputs(self):
        main.admin_tokens["unit-test-token"] = float("inf")
        auth_header = "Bearer " + "unit-test-token"
        try:
            with patch.object(
                main,
                "fetch_music_album_data",
                return_value={"title": "Discovery", "artist": "Daft Punk", "coverImage": "data:image/jpeg;base64,abc"},
            ) as fetch_mock:
                data = main.fetch_music_data(
                    main.DeezerMusicDataRequest(title="  Discovery  ", artist="  Daft Punk  "),
                    authorization=auth_header,
                )
        finally:
            main.admin_tokens.pop("unit-test-token", None)

        fetch_mock.assert_called_once_with("Discovery", "Daft Punk", deezer_album_id=None)
        self.assertEqual(data["title"], "Discovery")

    def test_fetch_wishlist_price_data_returns_price_fields_for_music_item(self):
        main.admin_tokens["unit-test-token"] = float("inf")
        auth_header = "Bearer " + "unit-test-token"
        try:
            with patch.object(
                main,
                "fetch_price_data_for_item",
                return_value={"kind": "music", "averageStandard": {"value": 42.0, "url": "https://example.test"}},
            ) as fetch_mock, patch.object(
                main,
                "utc_now",
                return_value=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
            ):
                data = main.fetch_wishlist_item_price_data(
                    main.WishlistPriceFetchRequest(title="  Discovery  ", category="Music", artist="  Daft Punk  "),
                    authorization=auth_header,
                )
        finally:
            main.admin_tokens.pop("unit-test-token", None)

        fetch_mock.assert_called_once()
        self.assertEqual(data.title, "Discovery")
        self.assertEqual(data.artist, "Daft Punk")
        self.assertIn('"kind":"music"', data.price_data_json or "")
        self.assertEqual(data.price_last_fetched_at, "2026-01-02T03:04:05Z")


if __name__ == "__main__":
    unittest.main()
