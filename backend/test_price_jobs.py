import json
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import main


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
