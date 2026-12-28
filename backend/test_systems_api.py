import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

import main


def test_console_transfer_is_durable_and_serializes_concurrent_retries(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'transfer-systems.db'}", connect_args={"check_same_thread": False})
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            payloads = [{
                "wishlistId": "same-wishlist-entry",
                "item": {"id": system_id, "name": system_id, "shortName": "TST"},
            } for system_id in ("transfer-one", "transfer-two")]
            assert client.post("/api/wishlist/transfers/console", json=payloads[0]).status_code == 401
            barrier = Barrier(2)

            def transfer(payload):
                barrier.wait(timeout=10)
                return client.post("/api/wishlist/transfers/console", headers=headers, json=payload)

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(transfer, payloads))
            assert sorted(response.status_code for response in responses) == [200, 409]
            created = next(response.json()["id"] for response in responses if response.status_code == 200)
            systems = {item["id"] for item in client.get("/api/systems").json()}
            assert len(systems.intersection({"transfer-one", "transfer-two"})) == 1
            main.on_startup()
            assert client.delete(f"/api/systems/{created}", headers=headers).status_code == 200
            assert client.post("/api/wishlist/transfers/console", headers=headers, json=payloads[1]).status_code == 409
            assert not {item["id"] for item in client.get("/api/systems").json()}.intersection({"transfer-one", "transfer-two"})
    finally:
        engine.dispose()


def test_console_transfer_rolls_back_system_if_record_fails(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'transfer-rollback.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app, raise_server_exceptions=False) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            assert client.delete("/api/systems/ps2", headers=headers).status_code == 200
            payload = {"wishlistId": "rollback", "item": {"id": "ps2", "name": "Restored PS2", "shortName": "PS2"}}
            with engine.begin() as connection:
                connection.execute(main.text("""
                    CREATE TRIGGER reject_transfer_record BEFORE INSERT ON wishlisttransferrecord
                    BEGIN SELECT RAISE(ABORT, 'test failure'); END
                """))
            assert client.post("/api/wishlist/transfers/console", headers=headers, json=payload).status_code == 500
            main.on_startup()
            assert "ps2" not in {item["id"] for item in client.get("/api/systems").json()}
            with engine.begin() as connection:
                connection.execute(main.text("DROP TRIGGER reject_transfer_record"))
            assert client.post("/api/wishlist/transfers/console", headers=headers, json=payload).status_code == 200
            main.on_startup()
            assert "ps2" in {item["id"] for item in client.get("/api/systems").json()}
    finally:
        engine.dispose()


def test_system_names_are_unique_for_concurrent_creates_and_console_transfers(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'system-names.db'}", connect_args={"check_same_thread": False})
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            barrier = Barrier(2)
            payloads = [
                {"id": "first-name", "name": "Shared System", "shortName": "ONE"},
                {"id": "second-name", "name": "shared system", "shortName": "TWO"},
            ]

            def create(payload):
                barrier.wait(timeout=10)
                return client.post("/api/systems", headers=headers, json=payload)

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(create, payloads))
            assert sorted(response.status_code for response in responses) == [200, 409]
            assert next(response for response in responses if response.status_code == 409).json()["detail"] == "System name already exists"
            transfer = {
                "wishlistId": "unique-transfer",
                "item": {"id": "different-id", "name": "SHARED SYSTEM", "shortName": "DUP"},
            }
            response = client.post("/api/wishlist/transfers/console", headers=headers, json=transfer)
            assert response.status_code == 409
            assert response.json()["detail"] == "System name already exists"
            transfer["item"]["name"] = "Distinct System"
            assert client.post("/api/wishlist/transfers/console", headers=headers, json=transfer).status_code == 200
            systems = client.get("/api/systems").json()
            assert sum(system["name"].casefold() == "shared system" for system in systems) == 1
    finally:
        engine.dispose()


def test_system_rename_and_create_cannot_claim_the_same_name(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'system-rename-race.db'}", connect_args={"check_same_thread": False})
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            assert client.post("/api/systems", headers=headers, json={
                "id": "rename-source", "name": "Rename Source", "shortName": "SRC",
            }).status_code == 200
            barrier = Barrier(2)

            def rename():
                barrier.wait(timeout=10)
                return client.put("/api/systems/rename-source", headers=headers, json={"name": "Contested Name"})

            def create():
                barrier.wait(timeout=10)
                return client.post("/api/systems", headers=headers, json={
                    "id": "new-system", "name": "contested name", "shortName": "NEW",
                })

            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = pool.submit(rename), pool.submit(create)
                assert sorted([first.result().status_code, second.result().status_code]) == [200, 409]
            systems = client.get("/api/systems").json()
            assert sum(system["name"].casefold() == "contested name" for system in systems) == 1
    finally:
        engine.dispose()


def test_system_logo_fetch_does_not_hold_database_write_lock(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'system-logo-lock.db'}", connect_args={"check_same_thread": False})
    started, release = Event(), Event()
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "start_pricing_refresh_scheduler"
        ), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}

            def fetch_logo(_url):
                started.set()
                assert release.wait(timeout=10)
                return "data:image/png;base64,abc"

            with patch.object(main, "fetch_image_data_uri", side_effect=fetch_logo), ThreadPoolExecutor(max_workers=2) as pool:
                updating = pool.submit(client.put, "/api/systems/ps2", headers=headers, json={
                    "logoImageUrl": "https://example.invalid/logo.png",
                })
                try:
                    assert started.wait(timeout=10)
                    creating = pool.submit(client.post, "/api/systems", headers=headers, json={
                        "id": "parallel-system", "name": "Parallel System", "shortName": "PAR",
                    })
                    assert creating.result(timeout=3).status_code == 200
                finally:
                    release.set()
                assert updating.result(timeout=10).status_code == 200
    finally:
        engine.dispose()


def test_legacy_systems_migrate_and_survive_repeated_startup(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old-systems.db'}")
    try:
        with engine.begin() as connection:
            connection.execute(main.text("""
                CREATE TABLE gamesystem (
                    id INTEGER PRIMARY KEY, system_id VARCHAR NOT NULL UNIQUE,
                    name VARCHAR NOT NULL, short_name VARCHAR NOT NULL,
                    logo VARCHAR NOT NULL, logo_image VARCHAR
                )
            """))
            connection.execute(main.text("""
                INSERT INTO gamesystem (system_id, name, short_name, logo)
                VALUES ('ps2', 'Alpha PS2', 'PS2', 'PS2'),
                       ('3ds', 'Zulu 3DS', '3DS', '3DS')
            """))
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            systems = {item["id"]: item for item in client.get("/api/systems").json()}
            assert (systems["ps2"]["name"], systems["ps2"]["displayOrder"]) == ("Alpha PS2", 0)
            assert (systems["3ds"]["name"], systems["3ds"]["displayOrder"]) == ("Zulu 3DS", 1)
            assert (systems["3ds"]["caseType"], systems["3ds"]["appearancePreset"]) == ("cartridge", "3ds")
            assert (systems["ps2"]["caseType"], systems["ps2"]["appearancePreset"]) == ("disc", "ps2")
            main.on_startup()
            systems = {item["id"]: item for item in client.get("/api/systems").json()}
            assert (systems["ps2"]["displayOrder"], systems["3ds"]["displayOrder"]) == (0, 1)
    finally:
        engine.dispose()


def test_restart_preserves_customized_default_systems(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'custom-systems.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            response = client.put("/api/systems/ps2", headers=headers, json={
                "name": "Custom PS2", "caseType": "cartridge", "appearancePreset": "custom-preset",
            })
            assert response.status_code == 200
            assert client.patch("/api/systems/reorder", headers=headers, json={
                "order": ["ps2", "3ds", "nds", "ps3", "ps4", "wii", "xbox", "xbox360"]
            }).status_code == 200
            main.on_startup()
            systems = {item["id"]: item for item in client.get("/api/systems").json()}
            assert (systems["ps2"]["name"], systems["ps2"]["caseType"], systems["ps2"]["appearancePreset"], systems["ps2"]["displayOrder"]) == (
                "Custom PS2", "cartridge", "custom-preset", 0
            )
            assert systems["3ds"]["displayOrder"] == 1
    finally:
        engine.dispose()


def test_deleted_default_system_stays_deleted_until_recreated(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'deleted-systems.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            assert client.delete("/api/systems/ps2", headers=headers).status_code == 200
            main.on_startup()
            main.on_startup()
            ids = {item["id"] for item in client.get("/api/systems").json()}
            assert "ps2" not in ids
            assert "ps3" in ids

            recreated = client.post("/api/systems", headers=headers, json={
                "id": "ps2", "name": "Restored PS2", "shortName": "PS2",
                "caseType": "cartridge", "appearancePreset": "custom",
            })
            assert recreated.status_code == 200
            main.on_startup()
            systems = {item["id"]: item for item in client.get("/api/systems").json()}
            assert (systems["ps2"]["name"], systems["ps2"]["caseType"], systems["ps2"]["appearancePreset"]) == (
                "Restored PS2", "cartridge", "custom"
            )
            assert client.delete("/api/systems/ps2", headers=headers).status_code == 200
            main.on_startup()
            assert "ps2" not in {item["id"] for item in client.get("/api/systems").json()}
    finally:
        engine.dispose()


def test_all_default_systems_can_remain_deleted(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'empty-systems.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            systems = client.get("/api/systems").json()
            assert systems
            for system in systems:
                assert client.delete(f"/api/systems/{system['id']}", headers=headers).status_code == 200
            main.on_startup()
            assert client.get("/api/systems").json() == []
    finally:
        engine.dispose()


def test_renaming_system_moves_games_and_conflicts_with_stale_wishlist_changes(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'renamed-systems.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app, raise_server_exceptions=False) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            system = client.post("/api/systems", headers=headers, json={
                "id": "test-platform", "name": "Old Platform", "shortName": "OLD",
            })
            assert system.status_code == 200
            items = [
                {"title": "Owned Game", "category": "Games", "platform": "Old Platform", "genre": "Action"},
                {"title": "Other Game", "category": "Games", "platform": "Other Platform", "genre": "Action"},
                {"title": "Album", "category": "Music", "platform": "Old Platform", "genre": "Rock"},
            ]
            created = []
            with patch.object(main, "fetch_and_store_price_data_for_item", return_value=False):
                for item in items:
                    response = client.post("/api/media", json=item, headers=headers)
                    assert response.status_code == 200
                    created.append(response.json())
            wishlist = client.post("/api/wishlist/games/rename-test", headers=headers, json={
                "title": "Wanted Game", "category": "Games", "platform": "Old Platform", "genre": "Action",
            }).json()

            with engine.begin() as connection:
                connection.execute(main.text("""
                    CREATE TRIGGER reject_wishlist_rename BEFORE UPDATE OF platform ON wishlistgame
                    BEGIN SELECT RAISE(ABORT, 'test failure'); END
                """))
            failed = client.put("/api/systems/test-platform", headers=headers, json={"name": "New Platform"})
            assert failed.status_code == 500
            assert client.get(f"/api/media/{created[0]['id']}").json()["platform"] == "Old Platform"
            assert client.get("/api/wishlist/games").json()[0]["platform"] == "Old Platform"
            assert next(s for s in client.get("/api/systems").json() if s["id"] == "test-platform")["name"] == "Old Platform"
            with engine.begin() as connection:
                connection.execute(main.text("DROP TRIGGER reject_wishlist_rename"))

            response = client.put("/api/systems/test-platform", headers=headers, json={"name": "New Platform"})
            assert response.status_code == 200
            assert client.get(f"/api/media/{created[0]['id']}").json()["platform"] == "New Platform"
            assert client.get(f"/api/media/{created[1]['id']}").json()["platform"] == "Other Platform"
            assert client.get(f"/api/media/{created[2]['id']}").json()["platform"] == "Old Platform"
            assert client.get("/api/wishlist/games").json()[0]["platform"] == "New Platform"
            stale = {"wishlistId": "rename-test", "base": wishlist, "item": {**wishlist, "notes": "local edit"}}
            conflict = client.post("/api/wishlist/games/changes/apply", headers=headers, json=stale)
            assert conflict.status_code == 409
            assert conflict.json()["detail"]["current"]["platform"] == "New Platform"
            main.on_startup()
            assert client.get(f"/api/media/{created[0]['id']}").json()["platform"] == "New Platform"
    finally:
        engine.dispose()


def test_ambiguous_system_rename_does_not_move_games(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ambiguous-systems.db'}")
    try:
        with patch.object(main, "engine", engine), patch.object(
            main, "fetch_image_data_uri", return_value=None
        ), patch.object(main, "start_pricing_refresh_scheduler"), TestClient(main.app) as client:
            login = client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            for system_id, name in (("one", "Old Platform"), ("two", "Other Platform")):
                assert client.post("/api/systems", headers=headers, json={
                    "id": system_id, "name": name, "shortName": "SYS",
                }).status_code == 200
            with patch.object(main, "fetch_and_store_price_data_for_item", return_value=False):
                item = client.post("/api/media", headers=headers, json={
                    "title": "Game", "category": "Games", "platform": "Old Platform", "genre": "Action",
                }).json()
            response = client.put("/api/systems/one", headers=headers, json={"name": "other platform"})
            assert response.status_code == 409
            assert client.get(f"/api/media/{item['id']}").json()["platform"] == "Old Platform"
            assert next(s for s in client.get("/api/systems").json() if s["id"] == "one")["name"] == "Old Platform"
            with Session(engine) as session:
                session.add(main.GameSystem(system_id="three", name="old platform", short_name="SYS", logo="SYS"))
                session.commit()
            assert client.put("/api/systems/one", headers=headers, json={"name": "New Platform"}).status_code == 409
            assert client.get(f"/api/media/{item['id']}").json()["platform"] == "Old Platform"
    finally:
        engine.dispose()


class SystemsApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client_cm = TestClient(main.app)
        cls.client = cls.client_cm.__enter__()
        login = cls.client.post("/api/admin/login", json={"password": main.ADMIN_PASSWORD})
        cls.headers = {"Authorization": f"Bearer {login.json()['token']}"}

    @classmethod
    def tearDownClass(cls):
        cls.client_cm.__exit__(None, None, None)

    def test_get_systems_includes_seeded_defaults(self):
        res = self.client.get("/api/systems")
        self.assertEqual(res.status_code, 200)
        ids = {entry["id"] for entry in res.json()}
        self.assertIn("ps2", ids)

    def test_create_system_slug_normalizes_punctuation_heavy_id(self):
        with patch.object(main, "fetch_image_data_uri", return_value=None):
            res = self.client.post(
                "/api/systems",
                json={"id": "My New! System++", "name": "My New System", "shortName": "MNS"},
                headers=self.headers,
            )
        self.assertEqual(res.status_code, 200)
        created_id = res.json()["id"]
        self.assertEqual(created_id, "my-new-system")

        # Route round-trip: update/delete must work with the normalized id.
        update_res = self.client.put(
            f"/api/systems/{created_id}",
            json={"name": "My New System Updated"},
            headers=self.headers,
        )
        self.assertEqual(update_res.status_code, 200)
        self.assertEqual(update_res.json()["name"], "My New System Updated")

        delete_res = self.client.delete(f"/api/systems/{created_id}", headers=self.headers)
        self.assertEqual(delete_res.status_code, 200)

    def test_create_system_missing_fields_rejected(self):
        res = self.client.post(
            "/api/systems",
            json={"id": "", "name": "", "shortName": ""},
            headers=self.headers,
        )
        self.assertEqual(res.status_code, 400)

    def test_create_duplicate_system_id_conflicts(self):
        with patch.object(main, "fetch_image_data_uri", return_value=None):
            first = self.client.post(
                "/api/systems",
                json={"id": "dup-system", "name": "Dup System", "shortName": "DUP"},
                headers=self.headers,
            )
            self.assertEqual(first.status_code, 200)
            second = self.client.post(
                "/api/systems",
                json={"id": "dup-system", "name": "Dup System Again", "shortName": "DUP2"},
                headers=self.headers,
            )
        self.assertEqual(second.status_code, 409)
        self.client.delete("/api/systems/dup-system", headers=self.headers)

    def test_reorder_systems_persists_display_order(self):
        with patch.object(main, "fetch_image_data_uri", return_value=None):
            self.client.post(
                "/api/systems",
                json={"id": "reorder-a", "name": "Reorder A", "shortName": "RA"},
                headers=self.headers,
            )
            self.client.post(
                "/api/systems",
                json={"id": "reorder-b", "name": "Reorder B", "shortName": "RB"},
                headers=self.headers,
            )

        reorder_res = self.client.patch(
            "/api/systems/reorder",
            json={"order": ["reorder-b", "reorder-a"]},
            headers=self.headers,
        )
        self.assertEqual(reorder_res.status_code, 200)

        systems = {entry["id"]: entry for entry in self.client.get("/api/systems").json()}
        self.assertLess(systems["reorder-b"]["displayOrder"], systems["reorder-a"]["displayOrder"])

        self.client.delete("/api/systems/reorder-a", headers=self.headers)
        self.client.delete("/api/systems/reorder-b", headers=self.headers)

    def test_delete_missing_system_returns_404(self):
        res = self.client.delete("/api/systems/does-not-exist", headers=self.headers)
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
