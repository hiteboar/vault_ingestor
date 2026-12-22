"""
Pruebas de seguridad y autenticación de endpoints cerrados en vault_ingestor.
Todos los tests utilizan directorios temporales, fixtures aisladas y mocks
para garantizar que nunca se accede ni se modifica la galería ni el entorno real.
"""
import json
import re
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from core.dedup import HashIndex

ADMIN_TOKEN = "token-admin-123"
STANDARD_TOKEN = "token-standard-456"
FAMILIA_TOKEN = "familia-token-test"

ADMIN_HEADERS = {"x-device-token": ADMIN_TOKEN}
STANDARD_HEADERS = {"x-device-token": STANDARD_TOKEN}
FAMILIA_HEADERS = {"x-device-token": FAMILIA_TOKEN}


class _AuthDePrueba:

    def get_device_info(self, token):
        if token == ADMIN_TOKEN:
            return {
                "name": "admin",
                "role": "admin",
                "allowed_folders": ["*"],
            }
        if token == STANDARD_TOKEN:
            return {"name": "invitado", "role": "standard", "allowed_folders": ["root"]}
        if token == FAMILIA_TOKEN:
            return {"name": "familia", "role": "standard", "allowed_folders": ["familia"]}
        return None


@pytest.fixture
def api(tmp_path, monkeypatch):
    import api.main as api_main
    storage = tmp_path / "storage"
    uploaded = storage / "uploaded_files"
    uploaded.mkdir(parents=True, exist_ok=True)
    
    meta_log = storage / "metadata.jsonl"
    meta_log.write_text(json.dumps({"id": "1", "context": "root"}) + "\n", encoding="utf-8")
    
    dedup = storage / "dedup"
    dedup.mkdir(parents=True, exist_ok=True)
    
    env_path = tmp_path / ".env"
    env_path.write_text("API_PORT=8000\n", encoding="utf-8")
    
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "META_LOG", meta_log)
    monkeypatch.setattr(api_main, "CACHE_DIR", storage / ".cache" / "thumbnails")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", storage / ".upload_chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", storage / "audit.log")
    monkeypatch.setattr(api_main, "ENV_PATH", env_path)
    monkeypatch.setattr(api_main, "hash_index", HashIndex(dedup / "hash_index.json"))
    monkeypatch.setattr(api_main, "metadata_cache", api_main.MetadataManager())
    
    monkeypatch.setattr(api_main, "auth", _AuthDePrueba())
    
    fichero_foto = uploaded / "foto.jpg"
    fichero_foto.write_bytes(b"\xFF\xD8\xFF\xE0\x00\x10JFIF")
    
    client = TestClient(api_main.app, raise_server_exceptions=False)
    return client, api_main, storage

def test_estado_sistema_seguridad(api):
    cliente, api_main, storage = api
    res_sin = cliente.get("/api/system/status")
    assert res_sin.status_code == 401
    
    res_std = cliente.get("/api/system/status", headers=STANDARD_HEADERS)
    assert res_std.status_code == 200
    assert "storage_path" not in res_std.json()["vault"]
    
    res_adm = cliente.get("/api/system/status", headers=ADMIN_HEADERS)
    assert res_adm.status_code == 200
    assert "storage_path" in res_adm.json()["vault"]

def test_logs_sistema_roles(api):
    cliente, api_main, storage = api
    res_sin = cliente.get("/api/system/logs")
    assert res_sin.status_code == 401
    
    res_std = cliente.get("/api/system/logs", headers=STANDARD_HEADERS)
    assert res_std.status_code == 403
    
    res_adm = cliente.get("/api/system/logs", headers=ADMIN_HEADERS)
    assert res_adm.status_code == 200
    data = res_adm.json()
    assert isinstance(data, list)
    assert len(data) >= 1
    assert data[0]["id"] == "1"

def test_configuracion_acceso_admin(api):
    cliente, api_main, storage = api
    res_sin = cliente.get("/api/config")
    assert res_sin.status_code == 401
    
    res_std = cliente.get("/api/config", headers=STANDARD_HEADERS)
    assert res_std.status_code == 403
    
    res_adm = cliente.get("/api/config", headers=ADMIN_HEADERS)
    assert res_adm.status_code == 200
    cfg = res_adm.json()
    assert "STORAGE_DIR" in cfg
    assert "API_PORT" in cfg
    assert "ALLOW_COMPRESSED_PHOTOS" in cfg
    assert "ENABLE_REMOTE_ACCESS" in cfg

def test_modificar_configuracion_validaciones(api, monkeypatch):
    cliente, api_main, storage = api
    monkeypatch.setenv("API_PORT", "8000")
    
    res_sin = cliente.post("/api/config", json={"key": "API_PORT", "value": "8123"})
    assert res_sin.status_code == 401
    
    res_std = cliente.post("/api/config", headers=STANDARD_HEADERS, json={"key": "API_PORT", "value": "8123"})
    assert res_std.status_code == 403
    
    res_bad_key = cliente.post("/api/config", headers=ADMIN_HEADERS, json={"key": "TELEGRAM_TOKEN", "value": "abc"})
    assert res_bad_key.status_code == 400
    
    res_bad_port1 = cliente.post("/api/config", headers=ADMIN_HEADERS, json={"key": "API_PORT", "value": "99999"})
    assert res_bad_port1.status_code == 400
    
    res_bad_port2 = cliente.post("/api/config", headers=ADMIN_HEADERS, json={"key": "API_PORT", "value": "abc"})
    assert res_bad_port2.status_code == 400
    
    res_bad_remote = cliente.post("/api/config", headers=ADMIN_HEADERS, json={"key": "ENABLE_REMOTE_ACCESS", "value": "si"})
    assert res_bad_remote.status_code == 400
    
    res_ok = cliente.post("/api/config", headers=ADMIN_HEADERS, json={"key": "API_PORT", "value": "8123"})
    assert res_ok.status_code == 200
    assert "8123" in api_main.ENV_PATH.read_text()

def test_miniatura_media_seguridad(api):
    cliente, api_main, storage = api
    res_sin = cliente.get("/api/media/thumbnail/inexistente")
    assert res_sin.status_code == 401
    
    res_adm = cliente.get("/api/media/thumbnail/inexistente", headers=ADMIN_HEADERS)
    assert res_adm.status_code == 404

def test_fichero_media_seguridad(api):
    cliente, api_main, storage = api
    res_sin = cliente.get("/api/media/file/uploaded_files/foto.jpg")
    assert res_sin.status_code == 401
    
    res_trav = cliente.get("/api/media/file/../fuera.txt", headers=ADMIN_HEADERS)
    assert res_trav.status_code == 404
    
    res_hidden = cliente.get("/api/media/file/.cache/x.jpg", headers=ADMIN_HEADERS)
    assert res_hidden.status_code == 404
    
    res_meta = cliente.get("/api/media/file/metadata.jsonl", headers=ADMIN_HEADERS)
    assert res_meta.status_code == 404
    
    res_ok = cliente.get("/api/media/file/uploaded_files/foto.jpg", headers=ADMIN_HEADERS)
    assert res_ok.status_code == 200
    
    res_query = cliente.get(f"/api/media/file/uploaded_files/foto.jpg?token={ADMIN_TOKEN}")
    assert res_query.status_code == 200
    
    res_estatico = cliente.get("/api/media/api/main.py", headers=ADMIN_HEADERS)
    assert res_estatico.status_code == 404

def test_media_file_allowed_folders(api):
    cliente, api_main, storage = api

    (storage / "uploaded_files/2026/12").mkdir(parents=True, exist_ok=True)
    (storage / "uploaded_files/2026/12/foto.jpg").write_bytes(b"\xff\xd8\xff\xe0")

    (storage / "uploaded_files/privada").mkdir(parents=True, exist_ok=True)
    (storage / "uploaded_files/privada/foto.jpg").write_bytes(b"\xff\xd8\xff\xe0")

    (storage / "uploaded_files/familia").mkdir(parents=True, exist_ok=True)
    (storage / "uploaded_files/familia/foto.jpg").write_bytes(b"\xff\xd8\xff\xe0")

    assert cliente.get("/api/media/file/uploaded_files/foto.jpg", headers=STANDARD_HEADERS).status_code == 200
    assert cliente.get("/api/media/file/uploaded_files/foto.jpg", headers=FAMILIA_HEADERS).status_code == 403
    assert cliente.get("/api/media/file/uploaded_files/2026/12/foto.jpg", headers=STANDARD_HEADERS).status_code == 200
    assert cliente.get("/api/media/file/uploaded_files/privada/foto.jpg", headers=STANDARD_HEADERS).status_code == 403
    assert cliente.get("/api/media/file/uploaded_files/privada/foto.jpg", headers=ADMIN_HEADERS).status_code == 200
    assert cliente.get("/api/media/file/uploaded_files//privada/foto.jpg", headers=STANDARD_HEADERS).status_code == 403
    assert cliente.get("/api/media/file/uploaded_files/2026/../privada/foto.jpg", headers=STANDARD_HEADERS).status_code == 403
    assert cliente.get("/api/media/file/uploaded_files/familia/foto.jpg", headers=FAMILIA_HEADERS).status_code == 200


def test_deploy_to_pi_sin_contraseñas_literales():
    ruta_deploy = Path(__file__).parent / "deploy_to_pi.py"
    codigo = ruta_deploy.read_text(encoding="utf-8")
    assert "VAULT_DEPLOY_HOST" in codigo
    assert "VAULT_DEPLOY_USER" in codigo
    assert "VAULT_DEPLOY_PASSWORD" in codigo
    coincidencias = re.findall(r"password\s*=\s*['\"]", codigo, re.IGNORECASE)
    assert len(coincidencias) == 0
