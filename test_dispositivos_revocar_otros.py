import json
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from core.auth import AuthManager
from core.dedup import HashIndex


@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    import api.main as api_main
    storage = tmp_path / "storage"
    storage.mkdir(parents=True, exist_ok=True)
    auth_dir = tmp_path / "auth"
    auth_dir.mkdir(parents=True, exist_ok=True)
    env_path = tmp_path / ".env"
    env_path.write_text("API_PORT=8000\n", encoding="utf-8")
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "META_LOG", storage / "metadata.jsonl")
    monkeypatch.setattr(api_main, "CACHE_DIR", storage / ".cache" / "thumbnails")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", storage / ".upload_chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", storage / "audit.log")
    monkeypatch.setattr(api_main, "ENV_PATH", env_path)
    monkeypatch.setattr(api_main, "hash_index", HashIndex(storage / "dedup" / "hash_index.json"))
    monkeypatch.setattr(api_main, "metadata_cache", api_main.MetadataManager())
    real_auth = AuthManager(auth_dir)
    monkeypatch.setattr(api_main, "auth", real_auth)
    monkeypatch.setenv("PUBLIC_URL", "https://vault-ejemplo.ts.net")
    if hasattr(api_main, "_auth_failures"):
        api_main._auth_failures.clear()
    if hasattr(api_main, "_auth_blocked_until"):
        api_main._auth_blocked_until.clear()
    client = TestClient(api_main.app, raise_server_exceptions=False)
    return client, real_auth, api_main, storage


def test_revoke_others_conserva_actual(auth_env):
    client, auth_mgr, _, _ = auth_env
    
    # 1. Admin 1 (Pixel 9 Pro)
    pin1 = auth_mgr.generate_pin(role="admin", allowed_folders=["*"])
    r1 = client.post("/api/auth/verify", json={"pin": pin1, "device_name": "Pixel 9 Pro"})
    assert r1.status_code == 200
    token_admin1 = r1.json()["token"]

    # 2. Admin 2 (Duplicado)
    pin2 = auth_mgr.generate_pin(role="admin", allowed_folders=["*"])
    r2 = client.post("/api/auth/verify", json={"pin": pin2, "device_name": "Duplicado"})
    assert r2.status_code == 200
    token_admin2 = r2.json()["token"]

    # 3. Standard (Invitado)
    inv = auth_mgr.create_invite(allowed_folders=["*"], name="invitado")
    r3 = client.post("/api/auth/exchange", json={"invite_token": inv["invite_token"], "device_name": "Invitado"})
    assert r3.status_code == 200
    token_std = r3.json()["token"]

    # Obtener ID del admin 1
    rm_me = client.get("/api/auth/me", headers={"x-device-token": token_admin1})
    assert rm_me.status_code == 200
    admin1_id = rm_me.json()["id"]

    # Revocar otros usando admin 1
    r_rev = client.post("/api/auth/devices/revoke-others", headers={"x-device-token": token_admin1})
    assert r_rev.status_code == 200
    data_rev = r_rev.json()
    assert data_rev["revoked"] == 2
    assert data_rev["kept_id"] == admin1_id

    # Comprobar dispositivos restantes con admin 1
    r_devs = client.get("/api/auth/devices", headers={"x-device-token": token_admin1})
    assert r_devs.status_code == 200
    devs = r_devs.json()["devices"]
    assert len(devs) == 1
    assert devs[0]["name"] == "Pixel 9 Pro"

    # Tokens revocados deben dar 401
    assert client.get("/api/auth/me", headers={"x-device-token": token_admin2}).status_code == 401
    assert client.get("/api/auth/me", headers={"x-device-token": token_std}).status_code == 401

    # Token admin 1 sigue funcionando
    assert client.get("/api/auth/me", headers={"x-device-token": token_admin1}).status_code == 200


def test_revoke_others_permisos(auth_env):
    client, auth_mgr, _, _ = auth_env

    pin = auth_mgr.generate_pin(role="admin", allowed_folders=["*"])
    r = client.post("/api/auth/verify", json={"pin": pin, "device_name": "Admin Dev"})
    token_admin = r.json()["token"]

    inv = auth_mgr.create_invite(allowed_folders=["*"], name="invitado")
    r_inv = client.post("/api/auth/exchange", json={"invite_token": inv["invite_token"], "device_name": "Std Dev"})
    token_std = r_inv.json()["token"]

    # Sin header -> 401
    assert client.post("/api/auth/devices/revoke-others").status_code == 401

    # Con standard -> 403
    assert client.post("/api/auth/devices/revoke-others", headers={"x-device-token": token_std}).status_code == 403

    # Admin sigue teniendo acceso a dispositivos y no se revocó a nadie
    r_devs = client.get("/api/auth/devices", headers={"x-device-token": token_admin})
    assert r_devs.status_code == 200
    assert len(r_devs.json()["devices"]) == 2


def test_nombre_dispositivo_al_vincular(auth_env):
    client, auth_mgr, _, _ = auth_env

    pin = auth_mgr.generate_pin(role="admin", allowed_folders=["*"])
    r = client.post("/api/auth/verify", json={"pin": pin, "device_name": "Pixel 9 Pro"})
    assert r.status_code == 200
    token = r.json()["token"]

    r_devs = client.get("/api/auth/devices", headers={"x-device-token": token})
    assert r_devs.status_code == 200
    devs = r_devs.json()["devices"]
    assert len(devs) == 1
    assert devs[0]["name"] == "Pixel 9 Pro"
