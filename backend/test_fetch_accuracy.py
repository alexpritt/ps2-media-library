import unittest
from unittest.mock import patch

from fastapi import HTTPException

from main import (
    choose_deezer_candidate,
    rank_deezer_search_results,
    score_music_match,
)


class DeezerCandidateSelectionTests(unittest.TestCase):
    def test_prefers_exact_artist_and_album_match(self):
        candidates = [
            {"title": "Discovery", "artist": {"name": "Daft Punk"}, "id": 1},
            {"title": "Discovery (Live)", "artist": {"name": "Daft Punk"}, "id": 2},
        ]

        chosen = choose_deezer_candidate(candidates, "Daft Punk", "Discovery")
        self.assertEqual(chosen["id"], 1)

    def test_raises_ambiguity_for_close_non_exact_matches(self):
        candidates = [
            {"title": "Greatest Hits Vol. 1", "artist": {"name": "Queen"}, "id": 1},
            {"title": "Greatest Hits Vol. 2", "artist": {"name": "Queen"}, "id": 2},
        ]

        with self.assertRaises(HTTPException) as context:
            choose_deezer_candidate(candidates, "Queen", "Greatest Hits")

        self.assertEqual(context.exception.status_code, 409)

    def test_rejects_low_confidence_match(self):
        candidates = [
            {"title": "Some Unrelated Album", "artist": {"name": "Some Unrelated Artist"}, "id": 1},
        ]

        with self.assertRaises(HTTPException) as context:
            choose_deezer_candidate(candidates, "Daft Punk", "Discovery")

        self.assertEqual(context.exception.status_code, 404)

    def test_raises_not_found_for_empty_candidate_list(self):
        with self.assertRaises(HTTPException) as context:
            choose_deezer_candidate([], "Daft Punk", "Discovery")

        self.assertEqual(context.exception.status_code, 404)

    def test_score_music_match_rewards_exact_matches_highest(self):
        exact = {"title": "Discovery", "artist": {"name": "Daft Punk"}}
        partial = {"title": "Discovery Deluxe", "artist": {"name": "Daft Punk"}}
        unrelated = {"title": "Random Album", "artist": {"name": "Random Artist"}}

        exact_score = score_music_match(exact, "Daft Punk", "Discovery")
        partial_score = score_music_match(partial, "Daft Punk", "Discovery")
        unrelated_score = score_music_match(unrelated, "Daft Punk", "Discovery")

        self.assertGreater(exact_score, partial_score)
        self.assertGreater(partial_score, unrelated_score)


class DeezerSearchRankingTests(unittest.TestCase):
    def test_rank_deezer_search_results_formats_candidates(self):
        raw_results = [
            {
                "title": "Discovery",
                "artist": {"name": "Daft Punk"},
                "id": 1,
                "cover_medium": "https://example.com/medium.jpg",
            },
            {
                "title": "Homework",
                "artist": {"name": "Daft Punk"},
                "id": 2,
                "cover_medium": "https://example.com/homework.jpg",
            },
        ]

        with patch("main.search_deezer_albums", return_value=raw_results):
            results = rank_deezer_search_results("Discovery", "Daft Punk", limit=5)

        self.assertGreaterEqual(len(results), 1)
        top = results[0]
        self.assertEqual(top["title"], "Discovery")
        self.assertEqual(top["artist"], "Daft Punk")
        self.assertEqual(top["album_id"], 1)
        self.assertEqual(top["cover"], "https://example.com/medium.jpg")


if __name__ == "__main__":
    unittest.main()
