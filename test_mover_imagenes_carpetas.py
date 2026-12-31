import io, json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from core.auth import AuthManager
from core.dedup import HashIndex
@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    import api.main as api_main
    storage = tmp_path / "storage"; storage.mkdir(parents=True, exist_ok=True)
    auth_dir = tmp_path / "auth"; auth_dir.mkdir(parents=True, exist_ok=True)
    env_path = tmp_path / ".env"; env_path.write_text("API_PORT=8000\n", encoding="utf-8")
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "META_LOG", storage / "metadata.jsonl")
    monkeypatch.setattr(api_main, "CACHE_DIR", storage / ".cache" / "thumbnails")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", storage / ".upload_chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", storage / "audit.log")
    monkeypatch.setattr(api_main, "ENV_PATH", env_path)
    monkeypatch.setattr(api_main, "hash_index", HashIndex(storage / "dedup" / "hash_index.json"))
    monkeypatch.setattr(api_main, "metadata_cache", api_main.MetadataManager())
    real_auth = AuthManager(auth_dir); monkeypatch.setattr(api_main, "auth", real_auth)
    client = TestClient(api_main.app, raise_server_exceptions=False)
    return client, real_auth, api_main, storage
def admin_headers(client, auth_mgr):
    pin = auth_mgr.generate_pin(role="admin", allowed_folders=["*"])
    r = client.post("/api/auth/verify", json={"pin": pin}); assert r.status_code == 200, r.text
    return {"x-device-token": r.json()["token"]}
def invitar_y_canjear(client, adm_h, nombre, folders):
    r = client.post("/api/auth/invite", headers=adm_h, json={"name": nombre, "folders": folders}); assert r.status_code == 200, r.text
    r2 = client.post("/api/auth/exchange", json={"invite_token": r.json()["invite_token"], "device_name": nombre}); assert r2.status_code == 200, r2.text
    d = r2.json(); return d["token"], d["private_folder"], d["user_id"]
def subir_raw(client, token, context, data, nombre):
    return client.post("/api/upload", headers={"x-device-token": token}, files={"file": (nombre, io.BytesIO(data), "image/jpeg")}, data={"context": context})
def subir(client, token, context, data, nombre):
    r = subir_raw(client, token, context, data, nombre); assert r.status_code == 200, r.text; return r.json()["id"]
def mover(client, token, ids, folder):
    return client.post("/api/items/move", headers={"x-device-token": token}, json={"ids": ids, "folder": folder})
def contextos(client, adm_h):
    r = client.get("/api/items", headers=adm_h); assert r.status_code == 200, r.text; return {i["id"]: i for i in r.json()}
def setup(client, adm_h):
    r = client.post("/api/folders", headers=adm_h, json={"name": "familia"}); assert r.status_code == 200, r.text
    ta, pa, _ = invitar_y_canjear(client, adm_h, "Ana", ["familia"]); tb, pb, _ = invitar_y_canjear(client, adm_h, "Bea", ["familia"]); return (ta, pa), (tb, pb)


def test_mover_cruzado(auth_env):
    client, auth_mgr, api_main, storage = auth_env
    adm_h = admin_headers(client, auth_mgr)
    (ta, pa), (tb, pb) = setup(client, adm_h)

    id1 = subir(client, ta, pa, b"ana-uno", "ana1.jpg")
    r_move = mover(client, ta, [id1], "familia")
    assert r_move.status_code == 200, r_move.text
    assert r_move.json()["count"] == 1

    items = contextos(client, adm_h)
    assert items[id1]["context"] == "familia"
    saved = Path(items[id1]["saved_path"])
    assert saved.exists()
    assert saved.parent.name == "familia"
    assert not (storage / "uploaded_files" / pa / "ana1.jpg").exists()

    r_dup = subir_raw(client, ta, "familia", b"ana-uno", "ana1.jpg")
    assert r_dup.status_code == 200, r_dup.text
    assert r_dup.json().get("duplicate") is True

    id_bea = subir(client, tb, "familia", b"bea-uno", "bea1.jpg")
    r_bea_move = mover(client, ta, [id_bea], pa)
    assert r_bea_move.status_code == 403, r_bea_move.text
    assert contextos(client, adm_h)[id_bea]["context"] == "familia"

    r_pb = mover(client, ta, [id1], pb)
    assert r_pb.status_code == 403, r_pb.text

    r_traversal = mover(client, ta, [id1], "../fuera")
    assert r_traversal.status_code == 400, r_traversal.text

    r_missing = mover(client, adm_h["x-device-token"], [id1], "noexiste")
    assert r_missing.status_code == 404, r_missing.text
def test_mover_multiple_y_admin(auth_env):
    client, auth_mgr, _, _ = auth_env
    adm_h = admin_headers(client, auth_mgr)
    (ta, pa), (tb, _) = setup(client, adm_h)

    id_propia = subir(client, ta, pa, b"ana-multi", "multi1.jpg")
    id_bea = subir(client, tb, "familia", b"bea-multi", "multi_bea.jpg")

    r = mover(client, ta, [id_propia, id_bea], "familia")
    assert r.status_code == 403, r.text
    assert contextos(client, {"x-device-token": ta})[id_propia]["context"] == pa  # 149 admin no ve privada

    id2 = subir(client, ta, pa, b"ana-multi2", "multi2.jpg")
    r = mover(client, ta, [id_propia, id2], "familia")
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 2
    items = contextos(client, adm_h)
    assert items[id_propia]["context"] == "familia"
    assert items[id2]["context"] == "familia"

    r = mover(client, adm_h["x-device-token"], [id_bea], "root")
    assert r.status_code == 200, r.text
    items = contextos(client, adm_h)
    assert items[id_bea]["context"] == "root"
    assert Path(items[id_bea]["saved_path"]).exists()


def test_mover_colision_misma_y_ui(auth_env):
    client, auth_mgr, _, _ = auth_env
    adm_h = admin_headers(client, auth_mgr)
    (ta, pa), (tb, _) = setup(client, adm_h)

    id_bea = subir(client, tb, "familia", b"foto-bea", "foto.jpg")
    id_ana = subir(client, ta, pa, b"foto-ana", "foto.jpg")

    r = mover(client, ta, [id_ana], "familia")
    assert r.status_code == 200, r.text
    items = contextos(client, adm_h)
    p_ana = Path(items[id_ana]["saved_path"])
    p_bea = Path(items[id_bea]["saved_path"])
    assert items[id_ana]["saved_path"] != items[id_bea]["saved_path"]
    assert p_ana.exists()
    assert p_bea.exists()
    assert p_ana.parent.name == "familia"
    assert p_bea.parent.name == "familia"
    assert p_ana.name.endswith("foto.jpg")

    antes = items[id_ana]["saved_path"]
    r = mover(client, ta, [id_ana], "familia")
    assert r.status_code == 200, r.text
    assert contextos(client, adm_h)[id_ana]["saved_path"] == antes

    base = Path(__file__).parent
    assert "moveItems" in (base / "vault_mobile" / "api.js").read_text(encoding="utf-8")
    app = (base / "vault_mobile" / "App.js").read_text(encoding="utf-8")
    assert "Mover a carpeta" in app
    assert "Mover seleccionados" in app
