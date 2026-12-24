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


def test_health_publico(auth_env):
    client, auth, api_main, storage = auth_env
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data == {"status": "ok"}
    assert list(data.keys()) == ["status"]


def test_invite_roles_y_formatos(auth_env):
    client, auth, api_main, storage = auth_env
    
    res_sin = client.post("/api/auth/invite", json={"folders": ["*"], "name": "test"})
    assert res_sin.status_code == 401
    
    admin_pin = auth.generate_pin(role="admin", allowed_folders=["*"])
    admin_token = auth.verify_pin(admin_pin, device_name="AdminDevice")
    admin_headers = {"x-device-token": admin_token}
    
    res_std_invite = client.post("/api/auth/invite", json={"folders": ["*"], "name": "standard"}, headers=admin_headers)
    std_invite_data = res_std_invite.json()
    std_pin = std_invite_data["pin"]
    std_token_res = client.post("/api/auth/verify", json={"pin": std_pin, "device_name": "StdDevice"}).json()
    std_token = std_token_res["token"]
    std_headers = {"x-device-token": std_token}
    
    res_std_intent = client.post("/api/auth/invite", json={"folders": ["*"], "name": "malicious"}, headers=std_headers)
    assert res_std_intent.status_code == 403
    
    res_admin = client.post("/api/auth/invite", json={"folders": ["docs"], "name": "invitado-vip", "expires_minutes": 60}, headers=admin_headers)
    assert res_admin.status_code == 200
    data = res_admin.json()
    
    assert "invite_url" in data
    assert "#invite=" in data["invite_url"]
    assert "deep_link" in data
    assert data["deep_link"].startswith("vault-mobile://connect?")
    assert len(data["pin"]) == 6
    assert data["pin"].isdigit()
    assert "vault-ejemplo.ts.net" in data["invite_url"]


def test_exchange_valido_y_consumo(auth_env):
    client, auth, api_main, storage = auth_env
    admin_pin = auth.generate_pin(role="admin", allowed_folders=["*"])
    admin_token = auth.verify_pin(admin_pin, device_name="Admin")
    admin_headers = {"x-device-token": admin_token}
    
    inv = auth.create_invite(allowed_folders=["*"], name="amigo", expires_minutes=60)
    invite_token = inv["invite_token"]
    pin = inv["pin"]
    
    res = client.post("/api/auth/exchange", json={"invite_token": invite_token, "device_name": "Movil"})
    assert res.status_code == 200
    data = res.json()
    assert "token" in data
    assert data["allowed_folders"] == ["*"]
    assert data["name"] == "Movil"
    
    res2 = client.post("/api/auth/exchange", json={"invite_token": invite_token, "device_name": "Movil2"})
    assert res2.status_code == 401
    
    res_verify = client.post("/api/auth/verify", json={"pin": pin, "device_name": "Movil3"})
    assert res_verify.status_code == 401


def test_verify_otra_invitacion_y_exchange(auth_env):
    client, auth, api_main, storage = auth_env
    inv1 = auth.create_invite(allowed_folders=["a"], name="inv1")
    inv2 = auth.create_invite(allowed_folders=["b"], name="inv2")
    
    res_verify = client.post("/api/auth/verify", json={"pin": inv2["pin"], "device_name": "Dispositivo2"})
    assert res_verify.status_code == 200
    
    res_exch1 = client.post("/api/auth/exchange", json={"invite_token": inv1["invite_token"], "device_name": "Dispositivo1"})
    assert res_exch1.status_code == 200
    
    res_exch2 = client.post("/api/auth/exchange", json={"invite_token": inv2["invite_token"], "device_name": "Dispositivo3"})
    assert res_exch2.status_code == 401


def test_invitacion_caducada(auth_env):
    client, auth, api_main, storage = auth_env
    inv = auth.create_invite(allowed_folders=["*"], name="caducada")
    
    for h in auth.pending_invites:
        auth.pending_invites[h]["expires_at"] = 0
        
    res = client.post("/api/auth/exchange", json={"invite_token": inv["invite_token"], "device_name": "Tardio"})
    assert res.status_code == 401


def test_devices_gestion_y_permisos(auth_env):
    client, auth, api_main, storage = auth_env
    admin_pin = auth.generate_pin(role="admin", allowed_folders=["*"])
    admin_token = auth.verify_pin(admin_pin, device_name="Admin")
    admin_headers = {"x-device-token": admin_token}
    
    std_pin = auth.generate_pin(role="standard", allowed_folders=["*"])
    std_token = auth.verify_pin(std_pin, device_name="StandardDev")
    std_headers = {"x-device-token": std_token}
    
    res_list_std = client.get("/api/auth/devices", headers=std_headers)
    assert res_list_std.status_code == 403
    
    res_list_admin = client.get("/api/auth/devices", headers=admin_headers)
    assert res_list_admin.status_code == 200
    payload = res_list_admin.json()
    assert isinstance(payload, dict)
    devices = payload["devices"]
    assert isinstance(devices, list)
    for dev in devices:
        assert "token" not in dev
        assert "name" in dev
        assert "last_seen" in dev
        assert "id" in dev
        
    target_dev = next(d for d in devices if d.get("name") == "StandardDev" or d.get("role") == "standard")
    dev_id = target_dev["id"]
    
    res_me = client.get("/api/auth/me", headers=std_headers)
    assert res_me.status_code == 200
    
    res_del = client.delete(f"/api/auth/devices/{dev_id}", headers=admin_headers)
    assert res_del.status_code in (200, 204)
    
    res_me_after = client.get("/api/auth/me", headers=std_headers)
    assert res_me_after.status_code == 401
    
    res_del_bad = client.delete("/api/auth/devices/no-existe-id", headers=admin_headers)
    assert res_del_bad.status_code == 404


def test_protegido_sin_token_e_invalido(auth_env):
    client, auth, api_main, storage = auth_env
    
    for endpoint in ["/api/folders", "/api/auth/me"]:
        res_none = client.get(endpoint)
        assert res_none.status_code == 401
        
        res_bad = client.get(endpoint, headers={"x-device-token": "token-falso-inventado"})
        assert res_bad.status_code == 401


def test_rate_limit_auth(auth_env, monkeypatch):
    client, auth, api_main, storage = auth_env
    monkeypatch.setenv("VAULT_AUTH_MAX_ATTEMPTS", "3")
    
    wrong_pin = "987654"
    for _ in range(3):
        res = client.post("/api/auth/verify", json={"pin": wrong_pin, "device_name": "BruteForce"})
        assert res.status_code == 401
        
    res_blocked = client.post("/api/auth/verify", json={"pin": wrong_pin, "device_name": "BruteForce"})
    assert res_blocked.status_code == 429
    
    audit_path = storage / "audit.log"
    assert audit_path.exists()
    content = audit_path.read_text(encoding="utf-8")
    assert "auth_rejected" in content
    assert wrong_pin not in content


def test_permanencia_auth_manager(auth_env):
    client, auth, api_main, storage = auth_env
    inv = auth.create_invite(allowed_folders=["*"], name="permanente")
    res = client.post("/api/auth/exchange", json={"invite_token": inv["invite_token"], "device_name": "PermDevice"})
    assert res.status_code == 200
    token = res.json()["token"]
    
    auth_dir = auth.state_dir
    auth_nueva = AuthManager(auth_dir)
    assert auth_nueva.is_token_valid(token) is True
    assert token in auth_nueva.linked_devices
    assert "expires_at" not in auth_nueva.linked_devices[token]


def test_migracion_linked_devices(auth_env):
    client, auth, api_main, storage = auth_env
    auth_dir = auth.state_dir
    devices_file = auth_dir / "linked_devices.json"
    
    legacy_data = {
        "token-antiguo-123": {
            "role": "standard",
            "allowed_folders": ["*"]
        }
    }
    devices_file.write_text(json.dumps(legacy_data), encoding="utf-8")
    
    auth_migrated = AuthManager(auth_dir)
    assert auth_migrated.is_token_valid("token-antiguo-123") is True
    
    devices = auth_migrated.list_devices()
    assert len(devices) == 1
    assert "id" in devices[0]
    assert "name" in devices[0]
