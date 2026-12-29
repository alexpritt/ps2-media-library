import argparse
import json
import math
import time
from html.parser import HTMLParser
from http.client import HTTPException as HTTPClientException
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


MAX_RESPONSE_BYTES = 65536
MAX_CONTRACT_RESPONSE_BYTES = 4 * 1024 * 1024
ATTEMPTS = 3
TIMEOUT_SECONDS = 10
RETRY_DELAY_SECONDS = 5


class HealthCheckError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FrontendShellParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.has_app = False
        self.has_module = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "div" and attributes.get("id") == "app":
            self.has_app = True
        if tag == "script" and attributes.get("type") == "module" and attributes.get("src"):
            self.has_module = True


def read_response(url: str, accept: str, max_bytes: int = MAX_RESPONSE_BYTES) -> tuple[str, bytes]:
    request = Request(url, headers={"Accept": accept})
    try:
        with build_opener(NoRedirect).open(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise HealthCheckError(f"HTTP {response.status}")
            content_type = response.headers.get_content_type()
            body = response.read(max_bytes + 1)
    except HTTPError as exc:
        raise HealthCheckError(f"HTTP {exc.code}") from exc
    except (URLError, OSError, HTTPClientException) as exc:
        raise HealthCheckError(f"request failed ({type(exc).__name__})") from exc

    if len(body) > max_bytes:
        raise HealthCheckError("response exceeded size limit")
    return content_type, body


def read_json(url: str, max_bytes: int = MAX_RESPONSE_BYTES) -> Any:
    content_type, body = read_response(url, "application/json", max_bytes)
    if content_type != "application/json":
        raise HealthCheckError("expected JSON response")
    try:
        return json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HealthCheckError("invalid response encoding or JSON") from exc


def is_finite_number(value: object) -> bool:
    return (
        isinstance(value, int) and not isinstance(value, bool)
    ) or (
        isinstance(value, float) and math.isfinite(value)
    )


def check_api_contract(base_url: str) -> None:
    base_url = base_url.rstrip("/")
    health = read_json(f"{base_url}/api/health")
    if not isinstance(health, dict) or health.get("status") != "ok":
        raise HealthCheckError("API did not report ok")

    spec = read_json(f"{base_url}/openapi.json", MAX_CONTRACT_RESPONSE_BYTES)
    paths = spec.get("paths") if isinstance(spec, dict) else None
    required_paths = (
        "/api/collection/overview",
        "/api/collection/index",
        "/api/collection/page",
    )
    if not isinstance(paths, dict) or any(
        not isinstance(paths.get(path), dict) or not isinstance(paths[path].get("get"), dict)
        for path in required_paths
    ):
        raise HealthCheckError("API collection routes are missing from OpenAPI")

    overview = read_json(f"{base_url}/api/collection/overview")
    if (
        not isinstance(overview, dict)
        or not isinstance(overview.get("totalGames"), int)
        or isinstance(overview.get("totalGames"), bool)
        or overview["totalGames"] < 0
        or not is_finite_number(overview.get("cibTotal"))
        or not isinstance(overview.get("platformCounts"), list)
    ):
        raise HealthCheckError("collection overview response is invalid")
    for platform_count in overview["platformCounts"]:
        if (
            not isinstance(platform_count, dict)
            or (platform_count.get("platform") is not None and not isinstance(platform_count["platform"], str))
            or not isinstance(platform_count.get("count"), int)
            or isinstance(platform_count.get("count"), bool)
            or platform_count["count"] < 0
        ):
            raise HealthCheckError("collection overview response is invalid")

    item_ids = []
    for category in ("Games", "Music"):
        query = urlencode({"category": category})
        items = read_json(
            f"{base_url}/api/collection/index?{query}",
            MAX_CONTRACT_RESPONSE_BYTES,
        )
        if not isinstance(items, list):
            raise HealthCheckError(f"{category} collection index response is invalid")
        for item in items:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), int)
                or isinstance(item.get("id"), bool)
                or item["id"] <= 0
                or not isinstance(item.get("title"), str)
                or item.get("category") != category
                or not is_finite_number(item.get("priceValue"))
            ):
                raise HealthCheckError(f"{category} collection index response is invalid")
            item_ids.append(item["id"])

    if item_ids:
        query = urlencode([("ids", item_id) for item_id in item_ids[:2]])
        page = read_json(f"{base_url}/api/collection/page?{query}", MAX_CONTRACT_RESPONSE_BYTES)
        if (
            not isinstance(page, list)
            or any(not isinstance(item, dict) for item in page)
            or [item["id"] for item in page] != item_ids[:2]
        ):
            raise HealthCheckError("collection page response is invalid")


def check_once(kind: str, url: str) -> None:
    if kind == "api-contract":
        check_api_contract(url)
        return

    content_type, body = read_response(
        url,
        "application/json" if kind == "api" else "text/html",
    )
    if kind == "api":
        if content_type != "application/json":
            raise HealthCheckError("expected JSON response")
        try:
            data = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HealthCheckError("invalid response encoding or JSON") from exc
        if not isinstance(data, dict) or data.get("status") != "ok":
            raise HealthCheckError("API did not report ok")
    else:
        if content_type != "text/html":
            raise HealthCheckError("expected HTML response")
        try:
            parser = FrontendShellParser()
            parser.feed(body.decode("utf-8"))
            parser.close()
        except UnicodeDecodeError as exc:
            raise HealthCheckError("invalid response encoding or JSON") from exc
        if not parser.has_app or not parser.has_module:
            raise HealthCheckError("frontend app shell is missing")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check a public application endpoint.")
    parser.add_argument("kind", choices=("api", "api-contract", "frontend"))
    parser.add_argument("url")
    args = parser.parse_args(argv)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            check_once(args.kind, args.url)
        except HealthCheckError as exc:
            print(f"{args.kind} check {attempt}/{ATTEMPTS} failed: {exc}", flush=True)
            if attempt < ATTEMPTS:
                time.sleep(RETRY_DELAY_SECONDS)
        else:
            print(f"{args.kind} check passed", flush=True)
            return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
