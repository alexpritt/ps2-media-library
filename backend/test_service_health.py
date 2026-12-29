import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import URLError

import pytest
from fastapi.testclient import TestClient

import check_service_health as monitor
import main


@pytest.fixture
def health_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            responses = {
                "/api": (200, "application/json", b'{"status":"ok"}'),
                "/api/health": (200, "application/json", b'{"status":"ok"}'),
                "/openapi.json": (
                    200,
                    "application/json",
                    b'{"paths":{"/api/collection/overview":{"get":{}},"/api/collection/index":{"get":{}},"/api/collection/page":{"get":{}}}}',
                ),
                "/api/collection/overview": (
                    200,
                    "application/json",
                    b'{"totalGames":1,"cibTotal":1.5,"platformCounts":[{"platform":"PlayStation 2","count":1}]}',
                ),
                "/api/collection/index?category=Games": (
                    200,
                    "application/json",
                    b'[{"id":1,"title":"Test Game","category":"Games","priceValue":1.5}]',
                ),
                "/api/collection/index?category=Music": (
                    200,
                    "application/json",
                    b'[{"id":2,"title":"Test Album","category":"Music","priceValue":2}]',
                ),
                "/api/collection/page?ids=1&ids=2": (
                    200,
                    "application/json",
                    b'[{"id":1},{"id":2}]',
                ),
                "/frontend": (200, "text/html", b'<div id="app"></div><script type="module" src="/app.js"></script>'),
                "/wrong-status": (200, "application/json", b'{"status":"degraded"}'),
                "/bad-json": (200, "application/json", b"{"),
                "/bad-encoding": (200, "text/html", b"\xff"),
                "/wrong-type": (200, "text/html", b'{"status":"ok"}'),
                "/missing-script": (200, "text/html", b'<div id="app"></div>'),
                "/too-large": (200, "text/html", b"x" * (monitor.MAX_RESPONSE_BYTES + 1)),
                "/unavailable": (503, "application/json", b"unavailable"),
                "/redirect": (302, "text/plain", b"redirect"),
            }
            status, content_type, body = responses[self.path]
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if self.path == "/redirect":
                self.send_header("Location", "/api")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize(("kind", "path"), [("api", "/api"), ("frontend", "/frontend")])
def test_healthy_endpoints(kind, path, health_server):
    monitor.check_once(kind, health_server + path)


def test_api_contract_checks_collection_routes_and_responses(health_server):
    monitor.check_once("api-contract", health_server)


def test_api_contract_rejects_missing_collection_routes(health_server):
    incomplete_spec = {"paths": {"/api/collection/overview": {"get": {}}}}
    with patch.object(monitor, "read_json", side_effect=[{"status": "ok"}, incomplete_spec]):
        with pytest.raises(monitor.HealthCheckError, match="collection routes are missing"):
            monitor.check_api_contract(health_server)


def test_api_contract_rejects_invalid_collection_index(health_server):
    collection_paths = {
        "/api/collection/overview": {"get": {}},
        "/api/collection/index": {"get": {}},
        "/api/collection/page": {"get": {}},
    }
    overview = {"totalGames": 0, "cibTotal": 0, "platformCounts": []}
    invalid_game_index = [{"id": 1, "title": "Test Game", "category": "Games", "priceValue": "invalid"}]
    with patch.object(
        monitor,
        "read_json",
        side_effect=[
            {"status": "ok"},
            {"paths": collection_paths},
            overview,
            invalid_game_index,
        ],
    ):
        with pytest.raises(monitor.HealthCheckError, match="Games collection index response is invalid"):
            monitor.check_api_contract(health_server)


@pytest.mark.parametrize(("kind", "path", "message"), [
    ("api", "/wrong-status", "did not report ok"),
    ("api", "/bad-json", "invalid response"),
    ("api", "/wrong-type", "expected JSON"),
    ("frontend", "/bad-encoding", "invalid response"),
    ("frontend", "/missing-script", "app shell is missing"),
    ("frontend", "/too-large", "exceeded size limit"),
    ("api", "/unavailable", "HTTP 503"),
    ("api", "/redirect", "HTTP 302"),
])
def test_unhealthy_responses_are_rejected(kind, path, message, health_server):
    with pytest.raises(monitor.HealthCheckError, match=message):
        monitor.check_once(kind, health_server + path)


def test_retries_then_succeeds_or_returns_failure(capsys):
    error = monitor.HealthCheckError("unavailable")
    with patch.object(monitor, "check_once", side_effect=[error, error, None]) as check, patch.object(
        monitor.time, "sleep"
    ) as sleep:
        assert monitor.main(["api", "http://example.invalid"]) == 0
        assert check.call_count == 3
        assert sleep.call_count == 2
        assert "check passed" in capsys.readouterr().out
    with patch.object(monitor, "check_once", side_effect=error) as check, patch.object(
        monitor.time, "sleep"
    ) as sleep:
        assert monitor.main(["api", "http://example.invalid"]) == 1
        assert check.call_count == 3
        assert sleep.call_count == 2
        assert "3/3 failed" in capsys.readouterr().out


def test_network_failure_is_reported_without_response_contents():
    with patch.object(monitor, "build_opener") as opener:
        opener.return_value.open.side_effect = URLError("internal detail")
        with pytest.raises(monitor.HealthCheckError, match=r"request failed \(URLError\)") as exc:
            monitor.check_once("api", "http://example.invalid")
    assert "internal detail" not in str(exc.value)


@pytest.mark.parametrize("path", ["/api", "/api/route-that-does-not-exist"])
def test_unknown_api_routes_return_404_instead_of_frontend_build_error(path):
    with TestClient(main.app) as client:
        response = client.get(path)
    assert response.status_code == 404
    assert response.json() == {"detail": "API endpoint not found."}


@pytest.mark.parametrize(("kind", "path"), [("api", "/api"), ("frontend", "/frontend")])
def test_monitor_cli_succeeds_against_local_endpoints(kind, path, health_server):
    result = subprocess.run(
        [sys.executable, monitor.__file__, kind, health_server + path],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == f"{kind} check passed"


def test_api_contract_monitor_cli_succeeds_against_local_endpoints(health_server):
    result = subprocess.run(
        [sys.executable, monitor.__file__, "api-contract", health_server],
        capture_output=True, text=True, timeout=10, check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == "api-contract check passed"
