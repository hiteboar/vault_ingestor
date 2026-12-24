import json
import io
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


def admin_headers(client, auth_mgr):
    pin = auth_mgr.generate_pin(role="admin", allowed_folders=["*"])
    r = client.post("/api/auth/verify", json={"pin": pin})
    token = r.json()["token"]
    return {"x-device-token": token}


def invitar_y_canjear(client, admin_h, nombre, folders, device_name):
    r = client.post("/api/auth/invite", headers=admin_h, json={"name": nombre, "folders": folders})
    assert r.status_code == 200, r.text
    data = r.json()
    invite_token = data["invite_token"]
    
    r2 = client.post("/api/auth/exchange", json={"invite_token": invite_token, "device_name": device_name})
    assert r2.status_code == 200, r2.text
    ex_data = r2.json()
    token = ex_data["token"]
    private_folder = ex_data["private_folder"]
    user_id = ex_data["user_id"]
    return token, private_folder, user_id


def subir(client, token, context, bdata, filename="foto.jpg"):
    files = {"file": (filename, io.BytesIO(bdata), "image/jpeg")}
    data = {"context": context}
    headers = {"x-device-token": token}
    r = client.post("/api/upload", headers=headers, data=data, files=files)
    return r


def test_mvp_familiar_completo(auth_env):
    client, auth_mgr, api_main, storage = auth_env
    adm_h = admin_headers(client, auth_mgr)
    
    # 1. Invitación y canje para Ana y Bea
    token_ana, priv_ana, uid_ana = invitar_y_canjear(client, adm_h, "Ana", ["familia"], "Movil Ana")
    token_bea, priv_bea, uid_bea = invitar_y_canjear(client, adm_h, "Bea", ["familia"], "Movil Bea")
    
    # 2. Subidas normales y dedup
    r_ana = subir(client, token_ana, priv_ana, b"contenido-ana-1", "ana1.jpg")
    assert r_ana.status_code == 200
    id_ana_1 = r_ana.json()["id"]
    
    # Misma foto por Ana y Bea a "familia" -> IDs distintos, duplicate False
    r_familia_ana = subir(client, token_ana, "familia", b"foto-compartida", "fam1.jpg")
    r_familia_bea = subir(client, token_bea, "familia", b"foto-compartida", "fam2.jpg")
    assert r_familia_ana.status_code == 200
    assert r_familia_bea.status_code == 200
    assert r_familia_ana.json()["id"] != r_familia_bea.json()["id"]
    assert r_familia_ana.json()["duplicate"] is False
    assert r_familia_bea.json()["duplicate"] is False
    
    # Resubida exacta de Ana a familia -> duplicate True
    r_resubida = subir(client, token_ana, "familia", b"foto-compartida", "fam3.jpg")
    assert r_resubida.status_code == 200
    assert r_resubida.json()["duplicate"] is True
    
    # Subir a privado de otro -> 403
    r_forbidden_upload = subir(client, token_bea, priv_ana, b"hack", "hack.jpg")
    assert r_forbidden_upload.status_code == 403
    
    # 3. Chunks
    r_init = client.post("/api/upload/chunk/init", headers={"x-device-token": token_ana}, json={
        "filename": "v.mp4", "total_size": 4, "chunk_size": 4, "total_chunks": 1, "context": priv_ana
    })
    assert r_init.status_code == 200
    upload_id = r_init.json()["upload_id"]
    
    # Bea intenta tocar chunks de Ana -> 403
    r_chunk_bea = client.post("/api/upload/chunk", headers={"x-device-token": token_bea}, data={"upload_id": upload_id, "chunk_index": 0}, files={"chunk": ("chunk0", io.BytesIO(b"1234"), "application/octet-stream")})
    assert r_chunk_bea.status_code == 403
    
    # Ana sube su chunk y completa
    r_chunk_ana = client.post("/api/upload/chunk", headers={"x-device-token": token_ana}, data={"upload_id": upload_id, "chunk_index": 0}, files={"chunk": ("chunk0", io.BytesIO(b"1234"), "application/octet-stream")})
    assert r_chunk_ana.status_code == 200
    
    r_comp = client.post("/api/upload/chunk/complete", headers={"x-device-token": token_ana}, json={"upload_id": upload_id})
    assert r_comp.status_code == 200
    
    # Cancelación propia
    r_init2 = client.post("/api/upload/chunk/init", headers={"x-device-token": token_ana}, json={
        "filename": "v2.mp4", "total_size": 4, "chunk_size": 4, "total_chunks": 1, "context": priv_ana
    })
    up_id2 = r_init2.json()["upload_id"]
    r_cancel = client.post("/api/upload/chunk/cancel", headers={"x-device-token": token_ana}, json={"upload_id": up_id2})
    assert r_cancel.status_code == 200
    
    # 4. Lectura cruzada (Bea intenta leer de Ana)
    r_items_bea = client.get("/api/items", headers={"x-device-token": token_bea})
    assert r_items_bea.status_code == 200
    assert not any(item["id"] == id_ana_1 for item in r_items_bea.json())
    
    assert client.get(f"/api/items/{id_ana_1}/info", headers={"x-device-token": token_bea}).status_code == 403
    assert client.get(f"/api/media/thumbnail/{id_ana_1}", headers={"x-device-token": token_bea}).status_code == 403
    
    r_folders_bea = client.get("/api/folders", headers={"x-device-token": token_bea})
    assert r_folders_bea.status_code == 200
    folder_names = r_folders_bea.json()
    assert priv_ana not in folder_names
    
    r_batch_down = client.post("/api/items/batch-download", headers={"x-device-token": token_bea}, json={"ids": [id_ana_1]})
    assert r_batch_down.status_code == 400
    
    assert client.get(f"/api/folders/{priv_ana}/download", headers={"x-device-token": token_bea}).status_code == 403
    
    # 5. Escritura y permisos de modificación
    r_fam_ana = subir(client, token_ana, "familia", b"ana-fam", "ana_fam.jpg")
    id_ana_fam = r_fam_ana.json()["id"]
    r_fam_bea = subir(client, token_bea, "familia", b"bea-fam", "bea_fam.jpg")
    id_bea_fam = r_fam_bea.json()["id"]
    
    # Bea intenta borrar item de Ana -> 403, Ana lo borra -> 200
    assert client.delete(f"/api/items/{id_ana_fam}", headers={"x-device-token": token_bea}).status_code == 403
    assert client.delete(f"/api/items/{id_ana_fam}", headers={"x-device-token": token_ana}).status_code == 200
    
    # Ana intenta cambiar GPS de item de Bea -> 403, Bea lo cambia -> 200
    assert client.put(f"/api/items/{id_bea_fam}/gps", headers={"x-device-token": token_ana}, json={"lat": 1, "lon": 2}).status_code == 403
    assert client.put(f"/api/items/{id_bea_fam}/gps", headers={"x-device-token": token_bea}, json={"lat": 1, "lon": 2}).status_code == 200
    
    # 6. Item histórico sin owner
    hist_id = "hist-item-123"
    hist_file = storage / "uploaded_files" / "familia" / "hist.jpg"
    hist_file.parent.mkdir(parents=True, exist_ok=True)
    hist_file.write_bytes(b"historico")
    
    hist_record = {
        "id": hist_id,
        "name": "hist.jpg",
        "saved_path": str(hist_file),
        "timestamp": "2024-01-01T00:00:00Z",
        "context": "familia",
        "gps": None,
        "gps_scanned": True,
    }
    with open(api_main.META_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(hist_record) + "\n")
    api_main.metadata_cache.update(hist_record)
    
    # Histórico sin owner: Bea no puede borrar ni editar GPS, pero admin sí
    assert client.delete(f"/api/items/{hist_id}", headers={"x-device-token": token_bea}).status_code == 403
    assert client.put(f"/api/items/{hist_id}/gps", headers={"x-device-token": token_bea}, json={"lat": 5, "lon": 6}).status_code == 403
    assert client.delete(f"/api/items/{hist_id}", headers={"x-device-token": adm_h["x-device-token"]}).status_code == 200
    
    # 7. Batch-delete atómico (propio + ajeno -> 403 y no borra ninguno)
    r_item_a = subir(client, token_ana, "familia", b"item-a", "item_a.jpg")
    r_item_b = subir(client, token_bea, "familia", b"item-b", "item_b.jpg")
    id_a = r_item_a.json()["id"]
    id_b = r_item_b.json()["id"]
    
    r_batch_del = client.post("/api/items/batch-delete", headers={"x-device-token": token_ana}, json={"ids": [id_a, id_b]})
    assert r_batch_del.status_code == 403
    
    # Verificar que ninguno fue borrado (admin los ve)
    r_admin_items = client.get("/api/items", headers=adm_h)
    admin_item_ids = [it["id"] for it in r_admin_items.json()]
    assert id_a in admin_item_ids
    assert id_b in admin_item_ids
    
    # 8. Admin ve privadas y revoca dispositivos
    r_devs = client.get("/api/auth/devices", headers=adm_h)
    assert r_devs.status_code == 200
    
    r_rev = client.delete(f"/api/auth/users/{uid_bea}/devices", headers=adm_h)
    assert r_rev.status_code == 200
    
    r_me_bea = client.get("/api/auth/me", headers={"x-device-token": token_bea})
    assert r_me_bea.status_code == 401
