import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import HTTPException

import main
import requests
import json


def provider_response(url, body, status=200):
    response = requests.Response()
    response.url = url
    response.status_code = status
    response._content = body.encode()
    response._content_consumed = True
    return response


class PublicPricingAdapterTests(unittest.TestCase):
    product_url = "https://www.pricecharting.com/game/playstation-2/god-of-war"
    product_html = """
        <h1 id="product_name">God of War <a>Playstation 2</a></h1>
        <td id="used_price"><span class="price">$15.15</span><span class="change">$1.20</span></td>
        <td id="complete_price"><span class="price">$27.22</span></td>
        <td id="new_price"><span class="price">$54.01</span></td>
    """

    def tearDown(self):
        main._pricing_response_cache.clear()
        main._pricing_blocked_until.clear()
        main.admin_tokens.pop("pricing-adapter-test", None)

    def test_exact_product_fetch_reads_public_page_without_search(self):
        main.admin_tokens["pricing-adapter-test"] = float("inf")
        with patch.object(main, "pricing_get", return_value=provider_response(self.product_url, self.product_html)), patch.object(
            main, "find_pricecharting_product_candidates", side_effect=AssertionError("must not search")
        ):
            result = main.fetch_game_price_data(main.PriceChartingPriceDataRequest(
                title="God of War", platform="PlayStation 2", product_url=self.product_url,
            ), authorization="Bearer pricing-adapter-test")
        data = json.loads(result["price_data_json"])
        self.assertEqual(data["average"]["loose"]["value"], 15.15)
        self.assertEqual(data["average"]["cib"]["value"], 27.22)
        self.assertEqual(data["price_basis"], "guide")
        self.assertIsNone(data["average_change_percent"])
        self.assertIsNone(data["sold_range"])

    def test_public_page_title_platform_and_edition_fixtures(self):
        cases = [
            (
                "https://www.pricecharting.com/game/playstation-2/god-of-war-ii",
                "God of War II",
                "PlayStation 2",
                "God of War II",
                "Playstation 2",
            ),
            (
                "https://www.pricecharting.com/game/playstation-3/batman-arkham-city-goty",
                "Batman: Arkham City GOTY Edition",
                "PlayStation 3",
                "Batman Arkham City Game of the Year Edition",
                "Playstation 3",
            ),
        ]
        for url, title, platform, candidate_title, candidate_platform in cases:
            with self.subTest(title=title, platform=platform), patch.object(
                main, "pricing_get", return_value=provider_response(
                    url,
                    f'<h1 id="product_name">{candidate_title} <a>{candidate_platform}</a></h1>'
                    '<td id="used_price"><span class="price">$10.00</span></td>',
                ),
            ):
                result = main.fetch_pricecharting_public_product(url, title, platform)
            self.assertEqual(result["title"], candidate_title)
            self.assertEqual(result["platform"], candidate_platform)
            self.assertEqual(result["loose"], 10.0)

    def test_public_page_rejects_platform_and_edition_mismatches(self):
        url = "https://www.pricecharting.com/game/playstation-2/god-of-war"
        html = """
            <h1 id="product_name">God of War Collector's Edition <a>Playstation 2</a></h1>
            <td id="used_price"><span class="price">$10.00</span></td>
        """
        with patch.object(main, "pricing_get", return_value=provider_response(url, html)):
            self.assertIsNone(main.fetch_pricecharting_public_product(url, "God of War", "PlayStation 2"))
            self.assertIsNone(main.fetch_pricecharting_public_product(url, "God of War Collector's Edition", "PlayStation 3"))

    def test_product_url_and_sequel_validation(self):
        with patch.object(main, "pricing_get", return_value=provider_response(self.product_url, self.product_html)) as get:
            self.assertIsNone(main.fetch_pricecharting_public_product(self.product_url, "God of War II", "PlayStation 2"))
            for url in ["https://example.com/game/a/b", "https://www.pricecharting.com/game/a/../../other"]:
                with self.assertRaises(HTTPException) as caught:
                    main.fetch_pricecharting_public_product(url, "God of War", "PlayStation 2")
                self.assertEqual(caught.exception.status_code, 400)
            self.assertEqual(get.call_count, 1)

    def test_requests_are_cached_and_credentials_are_host_scoped(self):
        response = provider_response(self.product_url, self.product_html)
        with patch.object(main.requests, "get", return_value=response) as get, patch.object(main, "pricing_throttle"), patch.object(main, "DISCOGS_USER_TOKEN", "test-token"):
            main.pricing_get(self.product_url)
            main.pricing_get(self.product_url)
            self.assertEqual(get.call_count, 1)
            self.assertNotIn("Authorization", get.call_args.kwargs["headers"])
            self.assertEqual(get.call_args.kwargs["headers"]["Accept"], "text/html")
            self.assertIn("Authorization", main.pricing_headers(url="https://api.discogs.com/releases/1"))

    def test_provider_refusal_stops_repeated_requests(self):
        for status in [403, 429]:
            main._pricing_blocked_until.clear()
            with patch.object(main.requests, "get", return_value=provider_response(self.product_url, "blocked", status)) as get, patch.object(main, "pricing_throttle"):
                for _ in range(2):
                    with self.assertRaises(HTTPException) as caught:
                        main.pricing_get(self.product_url)
                    self.assertEqual(caught.exception.status_code, 503)
                self.assertEqual(get.call_count, 1)

    def test_oversized_response_is_rejected_not_cached(self):
        response = provider_response(self.product_url, "x" * (2 * 1024 * 1024 + 1))
        with patch.object(main.requests, "get", return_value=response), patch.object(main, "pricing_throttle"):
            with self.assertRaises(HTTPException) as caught:
                main.pricing_get(self.product_url)
        self.assertEqual(caught.exception.status_code, 502)
        self.assertFalse(main._pricing_response_cache)

    def test_discogs_requires_token_before_any_request(self):
        with patch.object(main, "DISCOGS_USER_TOKEN", ""), patch.object(main.requests, "get") as get:
            with self.assertRaises(HTTPException) as caught:
                main.pricing_get("https://api.discogs.com/releases/42")
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIn("DISCOGS_USER_TOKEN", caught.exception.detail)
        get.assert_not_called()

    def test_discogs_estimates_each_edition_from_most_collected_pressing(self):
        search = provider_response("https://api.discogs.com/database/search", json.dumps({"results": [
            {"id": 1, "title": "Daft Punk - Discovery", "community": {"have": 5}},
            {"id": 2, "title": "Daft Punk - Discovery", "community": {"have": 50}},
            {"id": 3, "title": "Daft Punk - Discovery", "formats": [{"name": "Vinyl", "text": "Blue Translucent"}]},
            {"id": 4, "title": "Daft Punk - Discovery", "formats": [{"name": "Vinyl", "descriptions": ["LP", "Repress"]}]},
            {"id": 5, "title": "Daft Punk - Discovery Remixed", "community": {"have": 900}},
        ]}))

        def get(url, params=None):
            if url.endswith("/search"):
                return search
            release_id = int(url.rsplit("/", 1)[-1])
            return provider_response(url, json.dumps({"lowest_price": {"currency": "USD", "value": release_id * 10}}))

        with patch.object(main, "pricing_get", side_effect=get) as calls:
            data = main.fetch_discogs_price_data("Discovery", "Daft Punk")
        self.assertEqual(calls.call_count, 4)
        self.assertEqual(
            {edition: entry["value"] for edition, entry in data["average"].items()},
            {"standard": 20.0, "limited": 30.0, "repress": 40.0},
        )
        self.assertTrue(data["estimate"])
        self.assertEqual(main.score_discogs_release({"title": "Daft Punk - Random Access Memories"}, "Daft Punk", "Discovery"), 0)
        self.assertEqual(main.score_discogs_release({"title": "Other Artist - Discovery"}, "Daft Punk", "Discovery"), 0)

    def test_refetch_keeps_manual_prices_and_remembered_release(self):
        item = main.MediaItem(title="Discovery", artist="Daft Punk", category="Music", genre="", owned_edition="repress")
        chosen = main._format_discogs_single_release_price(25.0, "standard", "https://www.discogs.com/release/7", 7)
        with patch.object(main, "fetch_discogs_release_price_data", return_value=chosen) as get:
            main.apply_price_data_to_item(item, main.fetch_selected_price_data(item, None, 7))
            data = json.loads(item.price_data_json)
            self.assertEqual(data["average"]["repress"]["value"], 25.0)
            item.price_data_json = json.dumps({**data, "manual": {"repress": 40}})
            main.apply_price_data_to_item(item, main.fetch_price_data_for_item(item))
        self.assertEqual([call.args[0] for call in get.call_args_list], [7, 7])
        data = json.loads(item.price_data_json)
        self.assertEqual((data["manual"], data["pinned_release_id"]), ({"repress": 40}, 7))
        item.title = "Homework"
        with patch.object(main, "fetch_discogs_price_data", return_value=None) as estimate:
            main.fetch_price_data_for_item(item)
        estimate.assert_called_once()

    def test_automatic_game_lookup_never_searches_and_challenge_pauses_product_pages(self):
        missing = provider_response("https://www.pricecharting.com/game/playstation-2/god-of-war", "", 404)
        with patch.object(main.requests, "get", return_value=missing) as get, patch.object(main, "pricing_throttle"):
            self.assertIsNone(main.fetch_pricecharting_price_data("God of War", "PS2"))
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.args[0], "https://www.pricecharting.com/game/playstation-2/god-of-war")

        challenge = provider_response("https://www.pricecharting.com/search-products", "Just a moment", 403)
        with patch.object(main.requests, "get", return_value=challenge), patch.object(main, "pricing_throttle"):
            with self.assertRaises(main.PricingProviderUnavailable):
                main.find_pricecharting_product_candidates("God of War", "PlayStation 2")
        self.assertFalse(main.pricing_provider_blocked("Games"))
        with patch.object(main.requests, "get", return_value=challenge), patch.object(main, "pricing_throttle"):
            with self.assertRaises(main.PricingProviderUnavailable) as caught:
                main.pricing_get("https://www.pricecharting.com/game/playstation-2/ico")
        self.assertTrue(caught.exception.challenged)
        self.assertIn("Price & edition", caught.exception.detail)
        self.assertTrue(main.pricing_provider_blocked("Games"))

    def test_admin_chosen_product_url_allows_punctuation_and_title_differences(self):
        url = "https://www.pricecharting.com/game/playstation-2/tony-hawk's-pro-skater-3"
        page = '<h1 id="product_name">Tony Hawk 3 <a>Playstation 2</a></h1><td id="used_price"><span class="price">$9.00</span></td>'
        with patch.object(main, "pricing_get", return_value=provider_response(url, page)):
            title = "Tony Hawk's Pro Skater 3"
            self.assertEqual(main.fetch_pricecharting_public_product(url, title, "PS2", trusted=True)["loose"], 9.0)

    def test_owned_edition_decides_which_price_counts(self):
        raw = json.dumps({"average": {"loose": {"value": 5}, "cib": {"value": 12}, "new": {"value": 40}},
                          "manual": {"new": 55}})
        for title, owned, expected in [("Ico", None, 12), ("Ico [Disc Only]", None, 5), ("Ico", "new", 55)]:
            self.assertEqual(main.collection_value(raw, "Games", title, None, owned), expected)
        limited_only = json.dumps({"average": {"standard": {"value": None}, "limited": {"value": 30}}})
        self.assertEqual(main.collection_value(limited_only, "Music", "Discovery"), 30)
        self.assertEqual(main.collection_value(limited_only, "Music", "Discovery", None, "standard"), 0)

    def test_json_cents_and_html_dollars_have_correct_units(self):
        self.assertEqual(main.parse_pricecharting_price(2722), 27.22)
        self.assertEqual(main.parse_pricecharting_price("2722"), 27.22)
        self.assertEqual(main.parse_pricecharting_price("$27.22"), 27.22)


class PriceFetchToolEndpointTests(unittest.TestCase):
    def test_fetch_game_price_data_endpoint_trims_inputs(self):
        main.admin_tokens["unit-test-token"] = float("inf")
        auth_header = "Bearer " + "unit-test-token"
        try:
            with patch.object(
                main,
                "fetch_pricecharting_price_data",
                return_value={"kind": "game", "average": {"cib": {"value": 42.0, "url": "https://example.com/game"}}},
            ) as fetch_mock, patch.object(
                main,
                "utc_now",
                return_value=datetime(2026, 7, 1, 5, 0, 0, tzinfo=timezone.utc),
            ):
                data = main.fetch_game_price_data(
                    main.PriceChartingPriceDataRequest(title="  God of War  ", platform="  PlayStation 2  "),
                    authorization=auth_header,
                )
        finally:
            main.admin_tokens.pop("unit-test-token", None)

        fetch_mock.assert_called_once_with("God of War", "PlayStation 2")
        self.assertEqual(
            data,
            {
                "title": "God of War",
                "platform": "PlayStation 2",
                "price_data_json": '{"kind":"game","average":{"cib":{"value":42.0,"url":"https://example.com/game"}}}',
                "price_last_fetched_at": "2026-07-01T05:00:00Z",
            },
        )

    def test_fetch_music_price_data_endpoint_trims_inputs(self):
        main.admin_tokens["unit-test-token"] = float("inf")
        auth_header = "Bearer " + "unit-test-token"
        try:
            with patch.object(
                main,
                "fetch_discogs_price_data",
                return_value={"kind": "music", "average": {"standard": {"value": 18.0, "url": "https://example.com/album"}}},
            ) as fetch_mock, patch.object(
                main,
                "utc_now",
                return_value=datetime(2026, 7, 1, 5, 1, 2, tzinfo=timezone.utc),
            ):
                data = main.fetch_music_price_data(
                    main.DiscogsPriceDataRequest(title="  Discovery  ", artist="  Daft Punk  "),
                    authorization=auth_header,
                )
        finally:
            main.admin_tokens.pop("unit-test-token", None)

        fetch_mock.assert_called_once_with("Discovery", "Daft Punk")
        self.assertEqual(
            data,
            {
                "title": "Discovery",
                "artist": "Daft Punk",
                "price_data_json": '{"kind":"music","average":{"standard":{"value":18.0,"url":"https://example.com/album"}}}',
                "price_last_fetched_at": "2026-07-01T05:01:02Z",
            },
        )

    def test_fetch_game_price_data_endpoint_requires_platform(self):
        main.admin_tokens["unit-test-token"] = float("inf")
        auth_header = "Bearer " + "unit-test-token"
        try:
            with self.assertRaises(HTTPException) as context:
                main.fetch_game_price_data(
                    main.PriceChartingPriceDataRequest(title="Title", platform=" "),
                    authorization=auth_header,
                )
        finally:
            main.admin_tokens.pop("unit-test-token", None)

        self.assertEqual(context.exception.status_code, 400)


class PriceChartingEditionScoringTests(unittest.TestCase):
    """Verify that edition-mismatch penalties keep base-game queries from
    matching collector's/special-edition PriceCharting listings."""

    def _score(self, candidate_title: str, target_title: str, platform: str = "PlayStation 2") -> int:
        return main.score_pricecharting_candidate(candidate_title, platform, target_title, platform)

    # --- base-game query should prefer the base listing ---

    def test_base_query_prefers_base_over_collectors_edition(self):
        base_score = self._score("God of War", "God of War")
        ce_score = self._score("God of War Collector's Edition", "God of War")
        self.assertGreater(base_score, ce_score)

    def test_base_query_prefers_base_over_special_edition(self):
        base_score = self._score("Silent Hill 2", "Silent Hill 2")
        se_score = self._score("Silent Hill 2 Special Edition", "Silent Hill 2")
        self.assertGreater(base_score, se_score)

    def test_base_query_prefers_base_over_goty(self):
        base_score = self._score("Batman Arkham City", "Batman Arkham City")
        goty_score = self._score("Batman Arkham City Game of the Year Edition", "Batman Arkham City")
        self.assertGreater(base_score, goty_score)

    def test_base_query_prefers_base_over_steelcase(self):
        # "Steelcase" is the term used in the user's library (e.g. "Battlefield 4 [Steelcase]").
        # PriceCharting may list the same product as "Steelbook".  Both terms are in
        # PRICECHARTING_EDITION_TERMS so edition-mismatch penalties fire correctly.
        base_score = self._score("Call of Duty Black Ops", "Call of Duty Black Ops")
        steel_score = self._score("Call of Duty Black Ops Steelcase", "Call of Duty Black Ops")
        self.assertGreater(base_score, steel_score)

    # --- edition-aware query should prefer the matching edition listing ---

    def test_collectors_edition_query_prefers_ce_over_base(self):
        ce_score = self._score(
            "The Witcher 3 Wild Hunt Collector's Edition",
            "The Witcher 3: Wild Hunt [Collector's Edition]",
        )
        base_score = self._score(
            "The Witcher 3 Wild Hunt",
            "The Witcher 3: Wild Hunt [Collector's Edition]",
        )
        self.assertGreater(ce_score, base_score)

    def test_goty_query_prefers_goty_over_base(self):
        goty_score = self._score(
            "Batman Arkham City GOTY Edition",
            "Batman: Arkham City GOTY Edition",
            platform="PlayStation 3",
        )
        base_score = self._score(
            "Batman Arkham City",
            "Batman: Arkham City GOTY Edition",
            platform="PlayStation 3",
        )
        self.assertGreater(goty_score, base_score)

    # --- steelcase/steelbook: query containing edition term should not be penalised ---

    def test_steelcase_query_matches_steelcase_candidate(self):
        # "Steelcase" is the user's library term; keep it in PRICECHARTING_EDITION_TERMS
        # so the edition-mismatch guard fires for base-game queries but not for
        # steelcase-specific ones.
        steel_score = self._score(
            "Call of Duty Black Ops Steelcase",
            "Call of Duty: Black Ops Steelcase",
            platform="Xbox 360",
        )
        base_score = self._score(
            "Call of Duty Black Ops",
            "Call of Duty: Black Ops Steelcase",
            platform="Xbox 360",
        )
        self.assertGreater(steel_score, base_score)


if __name__ == "__main__":
    unittest.main()
