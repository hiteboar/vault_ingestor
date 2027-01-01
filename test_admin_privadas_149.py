import pytest
from fastapi.testclient import TestClient
from core.dedup import HashIndex
class FakeAuth:
    def __init__(self):
        self.devices={
         "admin-token":{"id":"d0","name":"Admin","role":"admin","allowed_folders":["*"],"user_id":"admin","private_folder":"privado_admin"},
         "ana-token":{"id":"d1","name":"Ana","role":"standard","allowed_folders":["privado_ana"],"user_id":"usr_ana","private_folder":"privado_ana"},
         "luis-token":{"id":"d2","name":"Luis","role":"standard","allowed_folders":["privado_luis"],"user_id":"usr_luis","private_folder":"privado_luis"}}
    def get_device_info(self,token):
        d=self.devices.get(token)
        return {**d,"allowed_folders":list(d["allowed_folders"])} if d else None
    def grant_folder_to_user(self,user_id,folder):
        for d in self.devices.values():
            if d["user_id"]==user_id and folder not in d["allowed_folders"] and "*" not in d["allowed_folders"]: d["allowed_folders"].append(folder)
    def revoke_folder_from_user(self,user_id,folder):
        for d in self.devices.values():
            if d["user_id"]==user_id and folder in d["allowed_folders"]: d["allowed_folders"].remove(folder)
    def list_users(self):
        return [{"user_id":d["user_id"],"name":d["name"],"role":d["role"]} for d in self.devices.values()]
    def create_invite(self,name=None,allowed_folders=None,role="standard",expires_minutes=60,user_id=None):
        return {"pin":"123456","allowed_folders":allowed_folders or [],"expires_in":3600,"name":name,"invite_token":"tok","user_id":user_id or "usr_nuevo","private_folder":"privado_nuevo"}
    def get_admins_count(self): return 1
ADMIN={"x-device-token":"admin-token"}; ANA={"x-device-token":"ana-token"}; LUIS={"x-device-token":"luis-token"}
@pytest.fixture
def client(tmp_path,monkeypatch):
    import api.main as api_main
    storage=tmp_path/"storage"; (storage/"uploaded_files").mkdir(parents=True)
    monkeypatch.setattr(api_main,"STORAGE_DIR",storage); monkeypatch.setattr(api_main,"SAFE_STORAGE_DIR",storage)
    monkeypatch.setattr(api_main,"META_LOG",storage/"metadata.jsonl"); monkeypatch.setattr(api_main,"CACHE_DIR",storage/".cache"/"thumbnails")
    monkeypatch.setattr(api_main,"CHUNKS_DIR",storage/".upload_chunks"); monkeypatch.setattr(api_main,"AUDIT_LOG",storage/"audit.log")
    monkeypatch.setattr(api_main,"hash_index",HashIndex(storage/"dedup"/"hash_index.json"))
    monkeypatch.setattr(api_main,"metadata_cache",api_main.MetadataManager()); monkeypatch.setattr(api_main,"auth",FakeAuth())
    c = TestClient(api_main.app,raise_server_exceptions=False)
    c.storage = storage
    c.api_main = api_main
    return c

def test_admin_privadas_149(client):
    base = client.storage / "uploaded_files"
    
    # Crear carpetas físicas
    for folder_name in ["privado_ana", "privado_admin", "Compartida", "Viaje Ana"]:
        (base / folder_name).mkdir(parents=True, exist_ok=True)
        (base / folder_name / "foto.jpg").write_bytes(b"dummy image data")
        
    # Crear archivo en root (base/2026/01)
    root_dir = base / "2026" / "01"
    root_dir.mkdir(parents=True, exist_ok=True)
    (root_dir / "root_foto.jpg").write_bytes(b"dummy root data")

    # Configurar _save_folder_owners
    client.api_main._save_folder_owners({
        "Viaje Ana": {"owner_user_id": "usr_ana", "shared_with": []},
        "Compartida": {"owner_user_id": "usr_ana", "shared_with": ["admin"]}
    })

    # Poblar metadata_cache._cache
    client.api_main.metadata_cache._cache = {
        "item_ana": {
            "id": "item_ana",
            "context": "privado_ana",
            "saved_path": str(base / "privado_ana" / "foto.jpg"),
            "owner": "usr_ana",
            "timestamp": "2026-01-01T00:00:00",
            "gps": None,
            "gps_scanned": True,
            "name": "foto.jpg"
        },
        "item_comp": {
            "id": "item_comp",
            "context": "Compartida",
            "saved_path": str(base / "Compartida" / "foto.jpg"),
            "owner": "usr_ana",
            "timestamp": "2026-01-01T00:00:00",
            "gps": None,
            "gps_scanned": True,
            "name": "foto.jpg"
        },
        "item_root": {
            "id": "item_root",
            "context": "root",
            "saved_path": str(root_dir / "root_foto.jpg"),
            "owner": "admin",
            "timestamp": "2026-01-01T00:00:00",
            "gps": None,
            "gps_scanned": True,
            "name": "root_foto.jpg"
        }
    }

    # 1. Admin folders: sin privado_ana/Viaje Ana, con Compartida/root/privado_admin
    resp = client.get("/api/folders", headers=ADMIN)
    assert resp.status_code == 200
    folders = resp.json()
    assert isinstance(folders, list)
    assert "privado_ana" not in folders
    assert "Viaje Ana" not in folders
    assert "Compartida" in folders
    assert "root" in folders
    assert "privado_admin" in folders

    # 2. Meta sin privado_ana/Viaje Ana para admin
    resp = client.get("/api/folders/meta", headers=ADMIN)
    assert resp.status_code == 200
    meta = resp.json()
    assert isinstance(meta, dict)
    assert "privado_ana" not in meta
    assert "Viaje Ana" not in meta

    # 3. Items: contextos sin privado_ana para admin
    resp = client.get("/api/items", headers=ADMIN)
    assert resp.status_code == 200
    items_data = resp.json()
    assert isinstance(items_data, list)
    assert "privado_ana" not in [item.get("context") for item in items_data if isinstance(item, dict)]

    # 4. Info de item privado: 403
    resp = client.get("/api/items/item_ana/info", headers=ADMIN)
    assert resp.status_code == 403

    # 5. Media de privado_ana: 403
    resp = client.get("/api/media/file/uploaded_files/privado_ana/foto.jpg", headers=ADMIN)
    assert resp.status_code == 403

    # 6. Descarga de Viaje Ana: 403
    resp = client.get("/api/folders/Viaje Ana/download", headers=ADMIN)
    assert resp.status_code == 403

    # 7. ANA ve privado_ana
    resp = client.get("/api/folders", headers=ANA)
    assert resp.status_code == 200
    assert "privado_ana" in resp.json()

    # 8. ANA asegura Viaje Ana, la comparte con admin y admin ya la ve
    resp = client.post("/api/folders", json={"name": "Viaje Ana"}, headers=ANA)
    assert resp.status_code == 200
    resp = client.post("/api/folders/Viaje Ana/share", json={"user_id": "admin", "share": True}, headers=ANA)
    assert resp.status_code == 200

    resp = client.get("/api/folders", headers=ADMIN)
    assert resp.status_code == 200
    assert "Viaje Ana" in resp.json()

    # 9. Admin users: 200
    resp = client.get("/api/auth/users", headers=ADMIN)
    assert resp.status_code == 200
