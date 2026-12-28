import unittest
import io
import zipfile
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from fastapi import HTTPException

from main import (
    choose_launchbox_candidate,
    normalize_launchbox_detail_url,
    normalize_release_date,
    parse_launchbox_metadata_zip_entries,
    score_launchbox_candidate,
    section_images_from_titles,
    search_launchbox_candidates,
    resolve_launchbox_game_detail,
    download_launchbox_metadata_url,
)


class LaunchboxCandidateSelectionTests(unittest.TestCase):
    def test_matching_rejects_wrong_console_and_wrong_sequel(self):
        for candidates, title in (
            ([{"title": "Persona 4", "platform": "Nintendo Game Boy", "href": "/games/details/1"}], "Persona 4"),
            ([{"title": "Star Wars: Battlefront", "platform": "Sony Playstation 2", "href": "/games/details/1"}], "Star Wars Battlefront 2"),
        ):
            with self.subTest(title=title), self.assertRaises(HTTPException) as context:
                choose_launchbox_candidate(candidates, title, "PlayStation 2")
            self.assertEqual(context.exception.status_code, 404)

    def test_sequel_numbers_match_roman_numerals(self):
        candidate = {"title": "Star Wars: Battlefront II", "platform": "Sony Playstation 2", "href": "/games/details/1"}
        self.assertEqual(choose_launchbox_candidate([candidate], "Star Wars Battlefront 2", "PlayStation 2"), candidate)

    def test_search_uses_current_path_and_encodes_title(self):
        response = Mock(text='<a href="/games/details/1"><h3>Armored Core 3</h3><p>Sony Playstation 2</p></a>')
        with patch("main.requests.get", return_value=response) as get:
            candidates = search_launchbox_candidates("Armored Core 3")
        self.assertEqual(get.call_args.args[0], "https://gamesdb.launchbox-app.com/games/results/Armored%20Core%203")
        self.assertEqual(candidates[0]["title"], "Armored Core 3")

    def test_physical_copy_label_retries_base_title_without_rewriting_it(self):
        candidate = {"title": "Persona 4", "platform": "Sony Playstation 2", "href": "/games/details/1"}
        response = Mock(text="<h1>Persona 4</h1>")
        with patch("main.search_launchbox_candidates", side_effect=[[], [candidate]]) as search, patch(
            "main.requests.get", return_value=response
        ):
            result = resolve_launchbox_game_detail("Persona 4 [Disc Only]", "PlayStation 2")
        self.assertEqual(search.call_args_list[1].args, ("Persona 4",))
        self.assertEqual(result[3], "Persona 4")

    def test_metadata_download_stops_at_limit_and_closes_response(self):
        response = Mock(headers={"content-type": "application/zip"})
        response.iter_content.return_value = [b"1234", b"5678"]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch("main.requests.get", return_value=response), patch("main.LAUNCHBOX_METADATA_MAX_BYTES", 5):
            with self.assertRaises(ValueError):
                download_launchbox_metadata_url("https://example.test/metadata.zip", 30)
        response.__exit__.assert_called_once()

    def test_metadata_xml_rejects_oversized_expansion_before_parsing(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Games.xml", "<LaunchBox>" + " " * 1000 + "</LaunchBox>")
        with patch("main.LAUNCHBOX_METADATA_MAX_BYTES", 100):
            with self.assertRaises(ValueError):
                parse_launchbox_metadata_zip_entries(buffer.getvalue())

    def test_streaming_metadata_keeps_nested_fields_and_discards_other_records(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Games.xml", """<LaunchBox>
                <Game><Title>First</Title><Details><Publisher>Publisher</Publisher></Details></Game>
                <GameImage><FileName>unused.jpg</FileName></GameImage>
                <Game><Title>Second</Title><Platform>PlayStation 2</Platform></Game>
            </LaunchBox>""")
        entries = parse_launchbox_metadata_zip_entries(buffer.getvalue())
        self.assertEqual([item["title"] for item in entries], ["First", "Second"])
        self.assertEqual(entries[0]["publishers"], ["Publisher"])

    def test_prefers_exact_title_and_platform(self):
        candidates = [
            {"title": "God of War", "platform": "PlayStation 2", "href": "/games/details/1"},
            {"title": "God of War", "platform": "PlayStation 4", "href": "/games/details/2"},
            {"title": "God of War II", "platform": "PlayStation 2", "href": "/games/details/3"},
        ]

        chosen = choose_launchbox_candidate(candidates, "God of War", "PlayStation 2")
        self.assertEqual(chosen["href"], "/games/details/1")

    def test_raises_ambiguity_for_close_non_exact_matches(self):
        candidates = [
            {"title": "Crash Bandicoot 2", "platform": "PlayStation 2", "href": "/games/details/a"},
            {"title": "Crash Bandicoot 3", "platform": "PlayStation 2", "href": "/games/details/b"},
        ]

        with self.assertRaises(HTTPException) as context:
            choose_launchbox_candidate(candidates, "Crash Bandicoot", "PlayStation 2")

        self.assertEqual(context.exception.status_code, 409)

    def test_rejects_low_confidence_match(self):
        candidates = [
            {"title": "FIFA 09", "platform": "PlayStation 2", "href": "/games/details/9"},
            {"title": "Madden NFL 10", "platform": "PlayStation 2", "href": "/games/details/10"},
        ]

        with self.assertRaises(HTTPException) as context:
            choose_launchbox_candidate(candidates, "Silent Hill 2", "PlayStation 2")

        self.assertEqual(context.exception.status_code, 404)

    def test_missing_art_section_returns_empty_list(self):
        html = """
        <html>
            <body>
                <article>
                    <h2>Overview</h2>
                    <p>No box art sections on this page.</p>
                </article>
            </body>
        </html>
        """
        soup = BeautifulSoup(html, "html.parser")
        images = section_images_from_titles(soup, ["Box - Front", "Disc"])
        self.assertEqual(images, [])

    def test_normalize_launchbox_detail_url_accepts_valid_link(self):
        normalized = normalize_launchbox_detail_url(
            "https://gamesdb.launchbox-app.com/games/details/1234-gran-turismo-4"
        )
        self.assertEqual(
            normalized,
            "https://gamesdb.launchbox-app.com/games/details/1234-gran-turismo-4",
        )

    def test_normalize_launchbox_detail_url_rejects_non_launchbox_host(self):
        with self.assertRaises(HTTPException) as context:
            normalize_launchbox_detail_url("https://example.com/games/details/1234-gran-turismo-4")
        self.assertEqual(context.exception.status_code, 400)

    def test_normalize_launchbox_detail_url_rejects_non_detail_page(self):
        with self.assertRaises(HTTPException) as context:
            normalize_launchbox_detail_url("https://gamesdb.launchbox-app.com/games/results?search=gran+turismo")
        self.assertEqual(context.exception.status_code, 400)

    def test_score_launchbox_candidate_ranks_closer_matches_higher(self):
        exact_match = {"title": "Gran Turismo 4", "platform": "PlayStation 2", "href": "/games/details/1"}
        loose_match = {"title": "Gran Turismo 4 Prologue", "platform": "PlayStation 2", "href": "/games/details/2"}
        unrelated = {"title": "Madden NFL 10", "platform": "PlayStation 2", "href": "/games/details/3"}

        candidates = [loose_match, unrelated, exact_match]
        ranked = sorted(
            candidates,
            key=lambda candidate: score_launchbox_candidate(candidate, "Gran Turismo 4", "PlayStation 2"),
            reverse=True,
        )

        self.assertEqual(ranked[0]["href"], "/games/details/1")
        self.assertGreater(
            score_launchbox_candidate(exact_match, "Gran Turismo 4", "PlayStation 2"),
            score_launchbox_candidate(unrelated, "Gran Turismo 4", "PlayStation 2"),
        )

    def test_parse_launchbox_metadata_zip_entries_extracts_basic_fields(self):
        xml_payload = """
        <LaunchBox>
            <Game>
                <Title>Gran Turismo 4</Title>
                <Platform>PlayStation 2</Platform>
                <ReleaseDate>December 28, 2004</ReleaseDate>
                <Genre>Racing, Simulation</Genre>
                <Publisher>Sony Computer Entertainment</Publisher>
                <ESRB>T</ESRB>
            </Game>
        </LaunchBox>
        """.strip()

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Games.xml", xml_payload)

        parsed = parse_launchbox_metadata_zip_entries(buffer.getvalue())
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["title"], "Gran Turismo 4")
        self.assertEqual(parsed[0]["platform"], "PlayStation 2")
        self.assertEqual(parsed[0]["release_date"], "2004-12-28")
        self.assertIn("Racing", parsed[0]["gameGenres"])
        self.assertIn("Sony Computer Entertainment", parsed[0]["publishers"])

    def test_normalize_release_date_preserves_available_month_and_day(self):
        for value, expected in (
            ("Dec 28, 2004", "2004-12-28"),
            ("2004/12/28", "2004-12-28"),
            ("2004-12-28T00:00:00Z", "2004-12-28"),
            ("2004-12", "2004-12-01"),
            ("2004", "2004-01-01"),
        ):
            with self.subTest(value=value):
                self.assertEqual(normalize_release_date(value), expected)


if __name__ == "__main__":
    unittest.main()
