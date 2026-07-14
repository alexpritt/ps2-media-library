import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi import HTTPException

import main


class PriceFetchToolEndpointTests(unittest.TestCase):
    def test_fetch_game_price_data_endpoint_trims_inputs(self):
        main.admin_tokens["unit-test-token"] = True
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
        main.admin_tokens["unit-test-token"] = True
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
        main.admin_tokens["unit-test-token"] = True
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
