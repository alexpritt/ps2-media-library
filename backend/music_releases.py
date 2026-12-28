import re
from typing import Callable, Literal
from uuid import UUID

import requests
from fastapi import HTTPException

Source = Literal["musicbrainz", "discogs"]
Get = Callable[..., requests.Response]


def search_releases(title: str, artist: str, source: Source, get: Get) -> list[dict]:
    if source == "discogs":
        payload = get("https://api.discogs.com/database/search", params={
            "release_title": title, "artist": artist, "type": "release", "format": "Vinyl", "per_page": 20,
        }).json()
        return [{
            "release_id": str(item["id"]), "title": item.get("title", title),
            "artist": artist, "date": str(item.get("year") or ""),
            "country": item.get("country", ""), "edition": ", ".join(item.get("format", [])),
            "source": source,
        } for item in payload.get("results", []) if item.get("id")]
    escaped = lambda value: re.sub(r'(["\\])', r"\\\1", value)
    payload = get("https://musicbrainz.org/ws/2/release", params={
        "query": f'release:"{escaped(title)}" AND artist:"{escaped(artist)}" AND format:vinyl',
        "fmt": "json", "limit": 20,
    }).json()
    return [{
        "release_id": item["id"], "title": item.get("title", title),
        "artist": artist, "date": item.get("date", ""), "country": item.get("country", ""),
        "edition": item.get("disambiguation", "") or item.get("barcode", ""),
        "source": source,
    } for item in payload.get("releases", []) if item.get("id")]


def fetch_release(release_id: str, source: Source, get: Get) -> dict:
    artwork_unavailable = False
    release_notes = ""
    if source == "musicbrainz":
        try:
            release_id = str(UUID(release_id))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Select a valid MusicBrainz release ID.") from exc
        release = get(f"https://musicbrainz.org/ws/2/release/{release_id}", params={
            "fmt": "json", "inc": "artist-credits+recordings+labels",
        }).json()
        artist = "".join(
            entry.get("name", "") + entry.get("joinphrase", "")
            for entry in release.get("artist-credit", []) if isinstance(entry, dict)
        )
        tracks = [track.get("title", "") for medium in release.get("media", []) for track in medium.get("tracks", [])]
        labels = [entry.get("label", {}).get("name", "") for entry in release.get("label-info", [])]
        date = release.get("date") or None
        genre = ""
        images = []
        try:
            artwork = get(f"https://coverartarchive.org/release/{release_id}").json()
            images = [
                image.get("thumbnails", {}).get("500") or image.get("image")
                for image in artwork.get("images", []) if image.get("front") and image.get("approved")
            ]
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 404:
                artwork_unavailable = True
        except requests.RequestException:
            artwork_unavailable = True
        except HTTPException as exc:
            if exc.status_code < 500:
                raise
            artwork_unavailable = True
        url = f"https://musicbrainz.org/release/{release_id}"
        edition = release.get("disambiguation", "")
        country = release.get("country", "")
    else:
        if not release_id.isdigit() or int(release_id) <= 0:
            raise HTTPException(status_code=400, detail="Select a valid Discogs release ID.")
        release = get(f"https://api.discogs.com/releases/{release_id}").json()
        artist = ", ".join(entry.get("name", "") for entry in release.get("artists", []))
        tracks = [track.get("title", "") for track in release.get("tracklist", [])]
        labels = [entry.get("name", "") for entry in release.get("labels", [])]
        release_notes = release.get("notes", "").strip() if isinstance(release.get("notes"), str) else ""
        date = release.get("released") or (str(release["year"]) if release.get("year") else None)
        genre = ", ".join(release.get("genres", []))
        images = [image.get("uri") for image in release.get("images", []) if image.get("type") == "primary"]
        url = f"https://www.discogs.com/release/{release_id}"
        edition = ", ".join(
            detail for fmt in release.get("formats", [])
            for detail in [fmt.get("name", ""), fmt.get("text", ""), *fmt.get("descriptions", [])] if detail
        )
        country = release.get("country", "")
    formats = [medium.get("format", "") for medium in release.get("media", [])] if source == "musicbrainz" else [fmt.get("name", "") for fmt in release.get("formats", [])]
    details = [f"Release: {url}", edition, country]
    if date:
        details.append(f"Release date: {date}")
    if labels:
        details.append("Labels: " + ", ".join(label for label in labels if label))
    if release.get("barcode"):
        details.append(f"Barcode: {release['barcode']}")
    if release_notes:
        details.append(f"Release notes (Discogs):\n{release_notes}")
    if tracks:
        details.append("Track listing:\n" + "\n".join(f"{index + 1}. {title}" for index, title in enumerate(tracks) if title))
    return {
        "title": release.get("title", ""), "artist": artist, "genre": genre,
        "release_date": date, "publisher": ", ".join(label for label in labels if label),
        "format": ", ".join(fmt for fmt in formats if fmt) or None, "region": country or None, "notes": "\n\n".join(value for value in details if value),
        "images": [url.replace("http://", "https://", 1) for url in images if isinstance(url, str)],
        "source": source, "source_url": url, "release_id": release_id,
        "status_note": (
            "Cover Art Archive is unavailable; release details were loaded without artwork. Try again later or upload your own photograph."
            if artwork_unavailable else
            "" if images else
            "This specific release has no approved front-cover image. Upload your own photograph or select another verified release."
        ),
    }
