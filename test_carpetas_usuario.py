import pytest
from fastapi.testclient import TestClient
from core.dedup import HashIndex
class FakeAuth:
    def __init__(self):
        self.devices={
         "admin-token":{"id":"d0","name":"Admin","role":"admin","allowed_folders":["*"],"user_id":"admin","private_folder":None},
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
    return TestClient(api_main.app,raise_server_exceptions=False)
def test_carpetas_usuario(client):
    r=client.post("/api/folders",json={"name":"Viaje Ana"},headers=ANA)
    assert r.status_code == 200
    data = r.json()
    assert data["owner_user_id"] == "usr_ana"

    r_ana = client.get("/api/folders", headers=ANA)
    r_luis = client.get("/api/folders", headers=LUIS)
    r_admin = client.get("/api/folders", headers=ADMIN)
    assert r_ana.status_code == 200
    assert r_luis.status_code == 200
    assert r_admin.status_code == 200
    assert "Viaje Ana" in r_ana.json()
    assert "Viaje Ana" not in r_luis.json()
    assert "Viaje Ana" not in r_admin.json()  # 149: privada no compartida

    r_dup = client.post("/api/folders", json={"name":"Viaje Ana"}, headers=LUIS)
    assert r_dup.status_code == 409

    r_share_fail = client.post("/api/folders/Viaje Ana/share", json={"user_id": "usr_ana", "share": True}, headers=LUIS)
    assert r_share_fail.status_code == 403

    r_share = client.post("/api/folders/Viaje Ana/share", json={"user_id": "usr_luis", "share": True}, headers=ANA)
    assert r_share.status_code == 200
    r_luis_after = client.get("/api/folders", headers=LUIS)
    assert "Viaje Ana" in r_luis_after.json()

    r_unshare = client.post("/api/folders/Viaje Ana/share", json={"user_id": "usr_luis", "share": False}, headers=ANA)
    assert r_unshare.status_code == 200
    r_luis_final = client.get("/api/folders", headers=LUIS)
    assert "Viaje Ana" not in r_luis_final.json()

    r_inv_ana = client.post("/api/auth/invite", json={"folders": []}, headers=ANA)
    assert r_inv_ana.status_code == 403
    r_inv_admin = client.post("/api/auth/invite", json={"folders": []}, headers=ADMIN)
    assert r_inv_admin.status_code == 200

    r_users = client.get("/api/auth/users", headers=ANA)
    assert r_users.status_code == 200
    users_list = r_users.json()["users"]
    assert any(u.get("user_id") == "usr_luis" for u in users_list)
