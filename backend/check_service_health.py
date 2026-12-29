import argparse
import json
import time
from html.parser import HTMLParser
from http.client import HTTPException as HTTPClientException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


MAX_RESPONSE_BYTES = 65536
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


def check_once(kind: str, url: str) -> None:
    request = Request(url, headers={"Accept": "application/json" if kind == "api" else "text/html"})
    try:
        with build_opener(NoRedirect).open(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status != 200:
                raise HealthCheckError(f"HTTP {response.status}")
            content_type = response.headers.get_content_type()
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise HealthCheckError(f"HTTP {exc.code}") from exc
    except (URLError, OSError, HTTPClientException) as exc:
        raise HealthCheckError(f"request failed ({type(exc).__name__})") from exc

    if len(body) > MAX_RESPONSE_BYTES:
        raise HealthCheckError("response exceeded size limit")
    try:
        if kind == "api":
            if content_type != "application/json":
                raise HealthCheckError("expected JSON response")
            data = json.loads(body)
            if not isinstance(data, dict) or data.get("status") != "ok":
                raise HealthCheckError("API did not report ok")
        else:
            if content_type != "text/html":
                raise HealthCheckError("expected HTML response")
            parser = FrontendShellParser()
            parser.feed(body.decode("utf-8"))
            parser.close()
            if not parser.has_app or not parser.has_module:
                raise HealthCheckError("frontend app shell is missing")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HealthCheckError("invalid response encoding or JSON") from exc


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check a public application endpoint.")
    parser.add_argument("kind", choices=("api", "frontend"))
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
