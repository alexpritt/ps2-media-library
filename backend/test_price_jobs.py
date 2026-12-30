import json
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import main


def test_scheduled_refresh_limits_attempts_and_rotates_past_failures(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'refresh.db'}")
    main.SQLModel.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            session.add_all([
                main.MediaItem(title=f"Game {i}", category="Games", platform="PS2", genre="")
                for i in range(4)
            ])
            session.commit()
        attempted = []

        def fail(item, force):
            attempted.append(item.id)
            if item.id == 2:
                item.price_last_fetched_at = main.utc_now().isoformat()
                return True
            raise RuntimeError("no price")

        with patch.object(main, "engine", engine), patch.object(main, "_pricing_refresh_cursor", None), patch.object(
            main, "_pricing_blocked_until", {}
        ), patch.object(main, "PRICE_AUTO_REFRESH_GAMES", True), patch.object(
            main, "fetch_and_store_price_data_for_item", side_effect=fail
        ):
            assert main.refresh_due_price_data(limit=2) == 1
            assert main.refresh_due_price_data(limit=2) == 0
        assert attempted == [1, 2, 3, 4]
    finally:
        engine.dispose()


def test_scheduled_refresh_skips_blocked_provider_but_continues_other_categories(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'blocked-refresh.db'}")
    main.SQLModel.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            session.add_all([
                main.MediaItem(title="Game 1", category="Games", platform="PS2", genre=""),
                main.MediaItem(title="Game 2", category="Games", platform="PS2", genre=""),
                main.MediaItem(title="Album", category="Music", artist="Artist", genre=""),
            ])
            session.commit()
        attempted = []

        def fetch(item, force):
            attempted.append(item.id)
            if item.category == "Games":
                main._pricing_blocked_until["www.pricecharting.com"] = 400
                raise main.PricingProviderUnavailable(status_code=503, detail="refused")
            return True

        with patch.object(main, "engine", engine), patch.object(main, "_pricing_refresh_cursor", None), patch.object(
            main, "_pricing_blocked_until", {}
        ), patch.object(main.time, "monotonic", return_value=100), patch.object(
            main, "PRICE_AUTO_REFRESH_GAMES", True
        ), patch.object(
            main, "fetch_and_store_price_data_for_item", side_effect=fetch
        ):
            assert main.refresh_due_price_data(limit=3) == 1
        assert attempted == [1, 3]
    finally:
        engine.dispose()


def test_price_jobs_defer_blocked_provider_and_resume_after_cooldown(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'deferred-jobs.db'}")
    main.SQLModel.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            session.add_all([
                main.MediaItem(id=1, title="Game", category="Games", platform="PS2", genre=""),
                main.MediaItem(id=2, title="Album", category="Music", artist="Artist", genre=""),
                main.PriceJob(item_id=1),
                main.PriceJob(item_id=2),
            ])
            session.commit()
        attempted = []
        refusal = main.requests.Response()
        refusal.status_code = 429
        refusal._content_consumed = True

        def fetch(item, force):
            attempted.append(item.id)
            if item.id == 1 and len(attempted) == 1:
                main.pricing_get("https://www.pricecharting.com/game/ps2/example")
            item.price_data_json = "{}"
            return True

        with patch.object(main, "engine", engine), patch.object(main, "_pricing_blocked_until", {}), patch.object(
            main.time, "monotonic", return_value=100
        ) as clock, patch.object(main, "_pricing_response_cache", main.OrderedDict()), patch.object(
            main, "pricing_throttle"
        ), patch.object(main.requests, "get", return_value=refusal) as get, patch.object(
            main, "fetch_and_store_price_data_for_item", side_effect=fetch
        ):
            assert main.process_next_price_job()
            with Session(engine) as session:
                job = session.get(main.PriceJob, 1)
                assert job.status == "queued"
                assert "cooldown" in job.message
            assert main.process_next_price_job()
            assert not main.process_next_price_job()
            clock.return_value = 401
            assert main.process_next_price_job()
            with Session(engine) as session:
                assert session.get(main.PriceJob, 1).status == "done"
                assert session.get(main.PriceJob, 2).status == "done"
            get.assert_called_once()
        assert attempted == [1, 2, 1]
    finally:
        engine.dispose()


def test_price_worker_is_recorded_only_after_start_succeeds():
    worker = Mock()
    worker.start.side_effect = RuntimeError("thread unavailable")
    with patch.object(main, "ENABLE_PRICE_AUTO_REFRESH", True), patch.object(
        main, "_price_job_worker", None
    ), patch.object(main, "recover_price_jobs") as recover, patch.object(
        main.threading, "Thread", return_value=worker
    ):
        with pytest.raises(RuntimeError, match="thread unavailable"):
            main.start_price_job_worker()
        assert main._price_job_worker is None
        worker.start.side_effect = None
        main.start_price_job_worker()
        main.start_price_job_worker()
        assert main._price_job_worker is worker
        assert worker.start.call_count == 2
        assert recover.call_count == 2


def test_price_worker_loop_reports_errors_before_recovery(caplog):
    with patch.object(main, "process_next_price_job", side_effect=RuntimeError("database unavailable")), patch.object(
        main.time, "sleep", side_effect=StopIteration
    ):
        with pytest.raises(StopIteration):
            main.price_job_loop()
    events = [
        record for record in caplog.records
        if record.name == "ps2-media-library" and record.getMessage() == '{"event": "price_job.worker_error"}'
    ]
    assert len(events) == 1
    assert events[0].exc_info is not None


def test_price_job_status_requires_admin_and_reports_worker_and_jobs(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'job-status.db'}", connect_args={"check_same_thread": False})
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), patch.object(main, "start_price_job_worker"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            with Session(engine) as session:
                session.add_all([
                    main.PriceJob(item_id=1, status="queued"),
                    main.PriceJob(item_id=2, status="failed", message="Provider unavailable."),
                    main.PriceJob(item_id=3, status="done"),
                ])
                session.commit()
            assert client.get("/api/admin/price-job-status").status_code == 401
            with patch.object(main, "ENABLE_PRICE_AUTO_REFRESH", False):
                result = client.get("/api/admin/price-job-status", headers=headers)
                assert result.status_code == 200
                assert result.headers["cache-control"] == "no-store"
                assert result.json() == {"worker": "disabled", "jobs": [
                    {"item_id": 1, "status": "queued", "message": None},
                    {"item_id": 2, "status": "failed", "message": "Provider unavailable."},
                ]}
            with patch.object(main, "ENABLE_PRICE_AUTO_REFRESH", True):
                with patch.object(main, "_price_job_worker", None):
                    assert client.get("/api/admin/price-job-status", headers=headers).json()["worker"] == "stopped"
                with patch.object(main, "_price_job_worker", Mock(is_alive=Mock(return_value=False))):
                    assert client.get("/api/admin/price-job-status", headers=headers).json()["worker"] == "stopped"
                with patch.object(main, "_price_job_worker", Mock(is_alive=Mock(return_value=True))):
                    assert client.get("/api/admin/price-job-status", headers=headers).json()["worker"] == "running"
    finally:
        engine.dispose()


def test_price_jobs_persist_retry_and_do_not_overwrite_newer_edits(tmp_path, caplog):
    engine = create_engine(f"sqlite:///{tmp_path / 'jobs.db'}", connect_args={"check_same_thread": False})
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            assert client.get("/api/health").json() == {"status": "ok"}
            response = client.post("/api/media", headers=headers, json={
                "title": "Job Game", "category": "Games", "platform": "PlayStation 2", "genre": "Action"
            })
            assert response.status_code == 200
            item_id = response.json()["id"]
            assert client.get("/api/admin/price-jobs").status_code == 401
            assert client.get("/api/admin/price-jobs", headers=headers).json()[0]["status"] == "queued"

            with patch.object(main, "fetch_and_store_price_data_for_item", return_value=False):
                assert main.process_next_price_job()
            assert client.get("/api/admin/price-jobs", headers=headers).json()[0]["status"] == "failed"
            assert client.post(f"/api/admin/price-jobs/{item_id}/retry", headers=headers).status_code == 200

            with patch.object(main, "fetch_and_store_price_data_for_item", side_effect=RuntimeError("provider detail")):
                assert main.process_next_price_job()
            assert client.get("/api/admin/price-jobs", headers=headers).json()[0]["status"] == "failed"
            assert client.post(f"/api/admin/price-jobs/{item_id}/retry", headers=headers).status_code == 200

            def edit_while_fetching(candidate, force):
                with Session(engine) as session:
                    item = session.get(main.MediaItem, item_id)
                    item.notes = "newer user edit"
                    item.price_data_json = '{"manual":true}'
                    session.add(item)
                    session.commit()
                candidate.price_data_json = '{"fetched":true}'
                return True

            with patch.object(main, "fetch_and_store_price_data_for_item", side_effect=edit_while_fetching):
                assert main.process_next_price_job()
            assert client.get("/api/admin/price-jobs", headers=headers).json()[0]["status"] == "superseded"
            assert client.get(f"/api/media/{item_id}").json()["price_data_json"] == '{"manual":true}'

            assert client.post(f"/api/admin/price-jobs/{item_id}/retry", headers=headers).status_code == 200
            with Session(engine) as session:
                job = session.get(main.PriceJob, item_id)
                job.status = "running"
                session.add(job)
                session.commit()
            main.recover_price_jobs()
            assert client.get("/api/admin/price-jobs", headers=headers).json()[0]["status"] == "queued"
            def succeed(candidate, force):
                candidate.price_data_json = '{"fetched":true}'
                return True

            with patch.object(main, "fetch_and_store_price_data_for_item", side_effect=succeed):
                assert main.process_next_price_job()
            assert client.get(f"/api/media/{item_id}").json()["price_data_json"] == '{"fetched":true}'
            assert client.get("/api/admin/price-jobs", headers=headers).json() == []
            assert client.delete(f"/api/media/{item_id}", headers=headers).status_code == 200
            assert client.get("/api/admin/price-jobs", headers=headers).json() == []
            events = [
                json.loads(record.getMessage())
                for record in caplog.records
                if record.name == "ps2-media-library" and record.getMessage().startswith('{"event":')
            ]
            assert events == [
                {"event": "price_job.failed", "item_id": item_id, "reason": "no_price"},
                {"event": "price_job.failed", "item_id": item_id, "reason": "provider_error"},
                {"event": "price_job.superseded", "item_id": item_id},
                {"event": "price_jobs.recovered", "count": 1},
            ]
    finally:
        engine.dispose()
