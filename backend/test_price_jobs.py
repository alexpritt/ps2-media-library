from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import main


def test_price_jobs_persist_retry_and_do_not_overwrite_newer_edits(tmp_path):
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
    finally:
        engine.dispose()
