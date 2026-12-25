import io
import json
import zipfile
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from core.dedup import HashIndex

class FakeAuth:
    @staticmethod
    def get_device_info(token):
        if token == "admin-token":
            return {"name": "admin", "role": "admin", "allowed_folders": ["*"]}
        elif token == "invitado-token":
            return {"name": "invitado", "role": "standard", "allowed_folders": ["root", "vacaciones"], "user_id": "usr_invitado", "private_folder": "privado_invitado"}
        return None

ADMIN = {"x-device-token": "admin-token"}
INVITADO = {"x-device-token": "invitado-token"}
MALO = {"x-device-token": "malo"}

@pytest.fixture
def client(tmp_path, monkeypatch):
    import api.main as api_main
    storage = tmp_path / "storage"
    uploaded_files = storage / "uploaded_files"
    uploaded_files.mkdir(parents=True, exist_ok=True)
    
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "META_LOG", storage / "metadata.jsonl")
    monkeypatch.setattr(api_main, "CACHE_DIR", storage / ".cache" / "thumbnails")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", storage / ".upload_chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", storage / "audit.log")
    monkeypatch.setattr(api_main, "hash_index", HashIndex(storage / "dedup" / "hash_index.json"))
    monkeypatch.setattr(api_main, "metadata_cache", api_main.MetadataManager())
    monkeypatch.setattr(api_main, "auth", FakeAuth)
    
    return TestClient(api_main.app, raise_server_exceptions=False), api_main, storage

def _sembrar(api, storage, items):
    uploaded_files = storage / "uploaded_files"
    meta_log = storage / "metadata.jsonl"
    paths = {}
    lines = []
    
    for item in items:
        rel = item["rel"]
        file_path = uploaded_files / rel
        file_path.parent.mkdir(parents=True, exist_ok=True)
        
        contenido = item.get("contenido")
        if contenido is not None:
            file_path.write_bytes(contenido)
        else:
            if rel.endswith(".mp4"):
                file_path.write_bytes(b"dummy mp4 content")
            else:
                img = Image.new('RGB', (800, 600), color='red')
                img.save(file_path, format='JPEG')
                
        name = item.get("name", file_path.name)
        item_dict = {
            "id": item["id"],
            "name": name,
            "saved_path": str(file_path.resolve()),
            "timestamp": item["timestamp"],
            "context": item["context"],
            "owner": item.get("owner"),
            "gps": None,
            "gps_scanned": True
        }
        paths[item["id"]] = file_path
        lines.append(json.dumps(item_dict))
        api.metadata_cache.update(item_dict)
        
    meta_log.write_text("\n".join(lines) + ("\n" if lines else ""))
    api.metadata_cache._loaded = True
    api.metadata_cache._meta_offset = meta_log.stat().st_size
    api.metadata_cache._meta_tail = meta_log.read_bytes()[-64:] if meta_log.exists() else b""
    return paths

def _registros(storage):
    meta_log = storage / "metadata.jsonl"
    if not meta_log.exists():
        return []
    return [json.loads(line) for line in meta_log.read_text().splitlines() if line.strip()]

@pytest.fixture
def dataset_base(client):
    c, api, storage = client
    items = [
        {"id": "raiz_id", "rel": "2026/01/raiz.jpg", "context": "root", "timestamp": "2026-01-15T10:00:00"},
        {"id": "playa_id", "rel": "vacaciones/playa.jpg", "context": "vacaciones", "timestamp": "2026-02-15T10:00:00", "owner": "usr_invitado"},
        {"id": "secreto_id", "rel": "privado/secreto.jpg", "context": "privado", "timestamp": "2026-03-15T10:00:00", "owner": "usr_otro"}
    ]
    paths = _sembrar(api, storage, items)
    return client, paths

def test_items_list(dataset_base):
    (c, api, storage), paths = dataset_base
    
    # Invitado ve root y vacaciones, no privado
    resp = c.get("/api/items", headers=INVITADO)
    assert resp.status_code == 200
    ids = [i["id"] for i in resp.json()]
    assert "raiz_id" in ids
    assert "playa_id" in ids
    assert "secreto_id" not in ids
    
    # Admin ve todo
    resp = c.get("/api/items", headers=ADMIN)
    assert resp.status_code == 200
    ids = [i["id"] for i in resp.json()]
    assert "raiz_id" in ids
    assert "playa_id" in ids
    assert "secreto_id" in ids
    
    # Malo 401
    resp = c.get("/api/items", headers=MALO)
    assert resp.status_code == 401

def test_item_info(dataset_base):
    (c, api, storage), paths = dataset_base
    
    # Invitado ve vacaciones 200
    resp = c.get("/api/items/playa_id/info", headers=INVITADO)
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "playa_id"
    assert "size" in data
    assert "timestamp" in data
    
    # Invitado privado 403
    resp = c.get("/api/items/secreto_id/info", headers=INVITADO)
    assert resp.status_code == 403
    
    # Admin inexistente 404
    resp = c.get("/api/items/no_existe/info", headers=ADMIN)
    assert resp.status_code == 404

def test_item_gps(dataset_base):
    (c, api, storage), paths = dataset_base
    
    # Invitado vacaciones 200 y persiste
    resp = c.put("/api/items/playa_id/gps", json={"lat": 10.0, "lon": 20.0}, headers=INVITADO)
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"
    assert resp.json()["gps"] == {"lat": 10.0, "lon": 20.0}
    
    regs = _registros(storage)
    reg_playa = next(r for r in regs if r["id"] == "playa_id")
    assert reg_playa["gps"] == {"lat": 10.0, "lon": 20.0}
    
    # Invitado privado 403
    resp = c.put("/api/items/secreto_id/gps", json={"lat": 10.0, "lon": 20.0}, headers=INVITADO)
    assert resp.status_code == 403
    
    # Admin inexistente 404
    resp = c.put("/api/items/no_existe/gps", json={"lat": 10.0, "lon": 20.0}, headers=ADMIN)
    assert resp.status_code == 404

def test_thumbnail(client):
    c, api, storage = client
    cache_dir = storage / ".cache" / "thumbnails"
    
    items = [
        {"id": "foto_id", "rel": "root/foto.jpg", "context": "root", "timestamp": "2026-01-15T10:00:00"},
        {"id": "video_id", "rel": "root/video.mp4", "context": "root", "timestamp": "2026-01-15T10:00:00"},
        {"id": "priv_id", "rel": "privado/priv.jpg", "context": "privado", "timestamp": "2026-01-15T10:00:00"}
    ]
    _sembrar(api, storage, items)
    
    # Sembrar miniatura para vídeo explícitamente en CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    img = Image.new('RGB', (100, 100), color='blue')
    img.save(cache_dir / "video_id.webp", format='WEBP')
    
    # Foto JPEG real
    resp = c.get("/api/media/thumbnail/foto_id", headers=ADMIN)
    assert resp.status_code == 200
    assert "image/" in resp.headers["content-type"]
    assert (cache_dir / "foto_id.webp").exists() or (cache_dir / "foto_id.jpg").exists()
    
    # Video con miniatura sembrada
    resp = c.get("/api/media/thumbnail/video_id", headers=ADMIN)
    assert resp.status_code == 200
    assert "image/" in resp.headers["content-type"]
    assert (cache_dir / "video_id.webp").exists()
    
    # Invitado privado 403
    resp = c.get("/api/media/thumbnail/priv_id", headers=INVITADO)
    assert resp.status_code == 403
    
    # MALO 401
    resp = c.get("/api/media/thumbnail/foto_id", headers=MALO)
    assert resp.status_code == 401

def test_delete_item(dataset_base):
    (c, api, storage), paths = dataset_base
    cache_dir = storage / ".cache" / "thumbnails"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "playa_id.webp").write_bytes(b"thumb")
    (cache_dir / "playa_id.jpg").write_bytes(b"thumb")
    
    # Invitado 403 en ajeno e histórico sin owner; lo propio sí puede (tarea 83)
    resp = c.delete("/api/items/secreto_id", headers=INVITADO)
    assert resp.status_code == 403
    assert paths["secreto_id"].exists()
    resp = c.delete("/api/items/raiz_id", headers=INVITADO)
    assert resp.status_code == 403
    assert paths["raiz_id"].exists()
    
    # Admin 200 y desaparece archivo, miniaturas y registros
    resp = c.delete("/api/items/playa_id", headers=ADMIN)
    assert resp.status_code == 200
    assert not paths["playa_id"].exists()
    assert not (cache_dir / "playa_id.webp").exists()
    assert not (cache_dir / "playa_id.jpg").exists()
    
    ids_registros = [r["id"] for r in _registros(storage)]
    assert "playa_id" not in ids_registros
    assert api.metadata_cache.get_item("playa_id") is None
    
    # Admin inexistente 404
    resp = c.delete("/api/items/no_existe", headers=ADMIN)
    assert resp.status_code == 404

def test_batch_delete(dataset_base):
    (c, api, storage), paths = dataset_base
    cache_dir = storage / ".cache" / "thumbnails"
    cache_dir.mkdir(parents=True, exist_ok=True)
    
    # Invitado 403
    resp = c.post("/api/items/batch-delete", json={"ids": ["raiz_id"]}, headers=INVITADO)
    assert resp.status_code == 403
    
    # Admin ids vacíos 200
    resp = c.post("/api/items/batch-delete", json={"ids": []}, headers=ADMIN)
    assert resp.status_code == 200
    
    # Admin 2 ids 200
    resp = c.post("/api/items/batch-delete", json={"ids": ["raiz_id", "playa_id"]}, headers=ADMIN)
    assert resp.status_code == 200
    assert "Successfully deleted 2" in resp.text or resp.json().get("deleted", 0) == 2
    
    assert not paths["raiz_id"].exists()
    assert not paths["playa_id"].exists()
    assert paths["secreto_id"].exists()
    
    ids_regs = [r["id"] for r in _registros(storage)]
    assert "raiz_id" not in ids_regs
    assert "playa_id" not in ids_regs
    assert "secreto_id" in ids_regs

def test_batch_download(client):
    c, api, storage = client
    items = [
        {"id": "item1", "rel": "root/raiz_a.jpg", "name": "foto.jpg", "context": "root", "timestamp": "2026-01-15T10:00:00", "contenido": b"contenido_a"},
        {"id": "item2", "rel": "vacaciones/playa_b.jpg", "name": "foto.jpg", "context": "vacaciones", "timestamp": "2026-01-15T10:00:00", "contenido": b"contenido_b"},
        {"id": "item3", "rel": "privado/secreto.jpg", "name": "priv.jpg", "context": "privado", "timestamp": "2026-01-15T10:00:00", "contenido": b"contenido_c"}
    ]
    _sembrar(api, storage, items)
    
    # Admin dos items con mismo name="foto.jpg"
    resp = c.post("/api/items/batch-download", json={"ids": ["item1", "item2"]}, headers=ADMIN)
    assert resp.status_code == 200
    assert "application/zip" in resp.headers["content-type"]
    
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = zf.namelist()
        assert "foto.jpg" in names
        assert "foto_1.jpg" in names
        content_a = zf.read("foto.jpg")
        content_b = zf.read("foto_1.jpg")
        assert {content_a, content_b} == {b"contenido_a", b"contenido_b"}
        
    # Invitado ids [vacaciones, privado] -> ZIP solo con el de vacaciones
    resp = c.post("/api/items/batch-download", json={"ids": ["item2", "item3"]}, headers=INVITADO)
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert len(zf.namelist()) == 1
        assert zf.read(zf.namelist()[0]) == b"contenido_b"
        
    # Invitado solo privado -> 400
    resp = c.post("/api/items/batch-download", json={"ids": ["item3"]}, headers=INVITADO)
    assert resp.status_code == 400
    
    # MALO 401
    resp = c.post("/api/items/batch-download", json={"ids": ["item1"]}, headers=MALO)
    assert resp.status_code == 401
