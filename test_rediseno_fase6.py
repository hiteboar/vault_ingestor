import os
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

class FakeAuth:
    def get_device_info(self, token: str):
        if token == "admin-token":
            return {"name": "Admin", "role": "admin", "allowed_folders": ["*"], "user_id": "usr_admin"}
        if token == "invitado-token":
            return {"name": "Invitado", "role": "standard", "allowed_folders": ["root", "vacaciones"], "user_id": "usr_invitado"}
        return None

@pytest.fixture
def client(tmp_path, monkeypatch):
    import api.main as api_main
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)
    uploaded = storage_dir / "uploaded_files"
    uploaded.mkdir(parents=True, exist_ok=True)
    
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage_dir)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage_dir)
    monkeypatch.setattr(api_main, "META_LOG", storage_dir / "metadata.jsonl")
    monkeypatch.setattr(api_main, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", tmp_path / "chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", tmp_path / "audit.log")
    
    monkeypatch.setattr(api_main, "auth", FakeAuth())
    meta_mgr = api_main.MetadataManager()
    monkeypatch.setattr(api_main, "metadata_cache", meta_mgr)
    
    return TestClient(api_main.app, raise_server_exceptions=False), api_main, storage_dir

def siembra_item(api_main, storage_dir, item_id, carpeta, owner, gps=None, timestamp="2026-01-01T10:00:00"):
    rel = f"{carpeta}/{item_id}.jpg"
    real_path = storage_dir / "uploaded_files" / rel
    real_path.parent.mkdir(parents=True, exist_ok=True)
    real_path.write_bytes(b"fake-jpg")
    
    item = {
        "id": item_id,
        "name": f"{item_id}.jpg",
        "saved_path": str(real_path.resolve()),
        "timestamp": timestamp,
        "context": carpeta,
        "owner": owner,
        "gps": gps,
        "gps_scanned": True
    }
    api_main.metadata_cache.update(item)
    meta_path = storage_dir / "metadata.jsonl"
    with open(meta_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(item) + "\n")
    return item

def test_puro_miles(client):
    tc, api_main, storage = client
    for i in range(5000):
        siembra_item(api_main, storage, f"p_{i}", "root", "usr_admin", gps={"lat": 40.4168 + (i * 0.00001), "lon": -3.7038}, timestamp=f"2026-01-01T{i%24:02d}:00:00")
    
    resp = tc.get("/api/map/clusters?zoom=10", headers={"x-device-token": "admin-token"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_items"] == 5000
    assert data["total_clusters"] <= 4
    for cl in data["clusters"]:
        assert "ids" not in cl
        assert "count" in cl
    assert data["clusters"][0]["thumb_id"] is not None

def test_clusters_permisos(client):
    tc, api_main, storage = client
    siembra_item(api_main, storage, "i1", "root", "usr_invitado", gps={"lat": 40.0, "lon": -3.0}, timestamp="2026-01-01T10:00:00")
    siembra_item(api_main, storage, "i2", "vacaciones", "usr_invitado", gps={"lat": 50.0, "lon": -3.0}, timestamp="2026-01-01T10:00:00")
    siembra_item(api_main, storage, "i3", "privado", "usr_admin", gps={"lat": 60.0, "lon": -3.0}, timestamp="2026-01-01T10:00:00")
    
    assert tc.get("/api/map/clusters?zoom=10").status_code == 401
    assert tc.get("/api/map/clusters?zoom=10&bbox=mal", headers={"x-device-token": "admin-token"}).status_code == 400
    
    r_inv = tc.get("/api/map/clusters?zoom=10", headers={"x-device-token": "invitado-token"})
    assert r_inv.status_code == 200
    assert r_inv.json()["total_items"] == 2
    
    r_adm = tc.get("/api/map/clusters?zoom=10", headers={"x-device-token": "admin-token"})
    assert r_adm.status_code == 200
    assert r_adm.json()["total_items"] == 3
    
    r_box = tc.get("/api/map/clusters?zoom=10&bbox=-4,39,-2,41", headers={"x-device-token": "invitado-token"})
    assert r_box.status_code == 200
    assert r_box.json()["total_items"] == 1
    
    r_folder = tc.get("/api/map/clusters?zoom=10&carpeta=vacaciones", headers={"x-device-token": "invitado-token"})
    assert r_folder.json()["total_items"] == 1
    
    r_pers_inv = tc.get("/api/map/clusters?zoom=10&persona=usr_otro", headers={"x-device-token": "invitado-token"})
    assert r_pers_inv.json()["total_items"] == 0
    
    r_pers_adm = tc.get("/api/map/clusters?zoom=10&persona=usr_invitado", headers={"x-device-token": "admin-token"})
    assert r_pers_adm.json()["total_items"] == 2

def test_lugares(client):
    tc, api_main, storage = client
    for i in range(5):
        siembra_item(api_main, storage, f"l_{i}", "root", "usr_admin", gps={"lat": 40.4168, "lon": -3.7038}, timestamp=f"2026-01-0{i+1}T10:00:00")
    
    r = tc.get("/api/map/places?min_items=5", headers={"x-device-token": "admin-token"})
    assert r.status_code == 200
    places = r.json()["places"]
    assert len(places) == 1
    assert places[0]["nombre"] is None
    pid = places[0]["id"]
    
    r_put = tc.put(f"/api/map/places/{pid}", json={"nombre": "Casa"}, headers={"x-device-token": "admin-token"})
    assert r_put.status_code == 200
    assert r_put.json()["nombre"] == "Casa"
    
    r_get = tc.get("/api/map/places?min_items=5", headers={"x-device-token": "admin-token"})
    assert r_get.json()["places"][0]["nombre"] == "Casa"
    
    r_inv = tc.get("/api/map/places?min_items=5", headers={"x-device-token": "invitado-token"})
    assert r_inv.json()["places"][0]["nombre"] is None
    
    assert tc.put("/api/map/places/malo", json={"nombre": "Casa"}, headers={"x-device-token": "admin-token"}).status_code == 400
    assert tc.put(f"/api/map/places/{pid}", json={"nombre": "A" * 81}, headers={"x-device-token": "admin-token"}).status_code == 400
    
    r_del = tc.put(f"/api/map/places/{pid}", json={"nombre": ""}, headers={"x-device-token": "admin-token"})
    assert r_del.status_code == 200
    assert r_del.json()["nombre"] is None

def test_viajes(client):
    tc, api_main, storage = client
    for i in range(3):
        siembra_item(api_main, storage, f"mad_{i}", "root", "usr_admin", gps={"lat": 40.4168, "lon": -3.7038}, timestamp=f"2026-01-01T10:0{i}:00")
    for i in range(3):
        siembra_item(api_main, storage, f"bcn_{i}", "root", "usr_admin", gps={"lat": 41.3851, "lon": 2.1734}, timestamp=f"2026-01-05T10:0{i}:00")
    siembra_item(api_main, storage, "suelta_1", "root", "usr_admin", gps={"lat": 42.0, "lon": 3.0}, timestamp="2026-02-01T10:00:00")
    siembra_item(api_main, storage, "suelta_2", "root", "usr_admin", gps={"lat": 42.001, "lon": 3.001}, timestamp="2026-02-01T12:00:00")
    
    r = tc.get("/api/map/trips", headers={"x-device-token": "admin-token"})
    assert r.status_code == 200
    trips = r.json()["trips"]
    assert len(trips) == 2
    assert trips[0]["desde"].startswith("2026-01-05")
    assert trips[0]["count"] == 3
    assert trips[1]["desde"].startswith("2026-01-01")
    assert trips[1]["count"] == 3

def test_estatico_api_js():
    api_js = Path(__file__).parent / "vault_mobile" / "api.js"
    content = api_js.read_text(encoding="utf-8")
    assert "fetchMapClusters" in content
    assert "fetchMapPlaces" in content
    assert "fetchMapTrips" in content
    assert "renameMapPlace" in content
    assert "/api/map/clusters" in content
    assert "/api/map/places" in content
    assert "/api/map/trips" in content
