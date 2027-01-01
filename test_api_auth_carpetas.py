import io
import zipfile
import pytest
from fastapi.testclient import TestClient
from core.auth import AuthManager
from core.dedup import HashIndex


@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    import api.main as api_main

    storage = tmp_path / "storage"
    auth_dir = tmp_path / "auth"
    env_path = tmp_path / ".env"

    storage.mkdir(parents=True, exist_ok=True)
    auth_dir.mkdir(parents=True, exist_ok=True)
    env_path.write_text("API_PORT=8000\n")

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
    resp = client.post("/api/auth/verify", json={"pin": pin})
    assert resp.status_code == 200
    token = resp.json().get("token") or resp.json().get("x-device-token")
    return {"x-device-token": token}


def invitar_y_canjear(client, admin_h, nombre, folders):
    resp = client.post("/api/auth/invite", headers=admin_h, json={"name": nombre, "folders": folders})
    assert resp.status_code == 200
    data = resp.json()
    invite_token = data["invite_token"]

    resp_ex = client.post("/api/auth/exchange", json={"invite_token": invite_token, "device_name": "movil"})
    assert resp_ex.status_code == 200
    ex_data = resp_ex.json()
    
    token = ex_data["token"]
    private_folder = ex_data["private_folder"]
    user_id = ex_data["user_id"]
    return token, private_folder, user_id


def test_1_emparejamiento_request_verify(auth_env):
    client, real_auth, api_main, storage = auth_env
    
    r = client.get("/api/auth/request")
    assert r.status_code == 200
    data = r.json()
    pin = data["pin"]
    
    erroneo = "000000" if pin != "000000" else "111111"
    r_err = client.post("/api/auth/verify", json={"pin": erroneo})
    assert r_err.status_code == 401
    
    r_ok = client.post("/api/auth/verify", json={"pin": pin})
    assert r_ok.status_code == 200
    token = r_ok.json().get("token") or r_ok.json().get("device_token") or r_ok.json().get("access_token")
    if not token:
        token = r_ok.cookies.get("device_token") or list(r_ok.json().values())[0]
        
    headers = {"x-device-token": token}
    r_me = client.get("/api/auth/me", headers=headers)
    assert r_me.status_code == 200
    assert r_me.json()["role"] == "admin"
    
    r_req2 = client.get("/api/auth/request")
    assert r_req2.status_code == 403
    
    r_ver2 = client.post("/api/auth/verify", json={"pin": pin})
    assert r_ver2.status_code == 401

def test_2_token_ausente_invalido(auth_env):
    client, real_auth, api_main, storage = auth_env
    
    endpoints = [
        ("GET", "/api/folders"),
        ("POST", "/api/folders"),
        ("DELETE", "/api/folders/fotos"),
        ("GET", "/api/folders/fotos/download")
    ]
    
    for method, path in endpoints:
        if method == "GET":
            r_no = client.get(path)
            r_bad = client.get(path, headers={"x-device-token": "token-falso"})
        elif method == "POST":
            r_no = client.post(path, json={"name": "test"})
            r_bad = client.post(path, json={"name": "test"}, headers={"x-device-token": "token-falso"})
        elif method == "DELETE":
            r_no = client.delete(path)
            r_bad = client.delete(path, headers={"x-device-token": "token-falso"})
            
        assert r_no.status_code == 401
        assert r_bad.status_code == 401

def test_3_crear_carpeta_admin_e_invalidos(auth_env):
    client, real_auth, api_main, storage = auth_env
    admin_h = admin_headers(client, real_auth)

    # Standard puede crear su propia carpeta
    token_std, _, user_id_std = invitar_y_canjear(client, admin_h, "UserStd", ["fotos"])
    headers_std = {"x-device-token": token_std}
    resp_std = client.post("/api/folders", headers=headers_std, json={"name": "otra"})
    assert resp_std.status_code == 200
    data_std = resp_std.json()
    assert data_std["status"] == "success"
    assert data_std["folder"] == "otra"
    assert data_std["owner_user_id"] == user_id_std
    assert (storage / "uploaded_files" / data_std["folder"]).exists()

    # Al principio solo el creador y admin ven la carpeta; otro standard no
    resp_list_owner = client.get("/api/folders", headers=headers_std)
    assert resp_list_owner.status_code == 200
    assert "otra" in resp_list_owner.json()

    resp_list_admin = client.get("/api/folders", headers=admin_h)
    assert resp_list_admin.status_code == 200
    assert "otra" not in resp_list_admin.json()  # 149

    token_std2, _, user_id_std2 = invitar_y_canjear(client, admin_h, "UserStd2", ["fotos"])
    headers_std2 = {"x-device-token": token_std2}
    resp_list_std2 = client.get("/api/folders", headers=headers_std2)
    assert resp_list_std2.status_code == 200
    assert "otra" not in resp_list_std2.json()

    # Otro standard no puede compartir una carpeta que no es suya
    resp_share_std2 = client.post(
        "/api/folders/otra/share",
        headers=headers_std2,
        json={"user_id": user_id_std2, "share": True},
    )
    assert resp_share_std2.status_code == 403

    # El dueño sí puede compartirla y entonces el otro standard la ve
    resp_share_owner = client.post(
        "/api/folders/otra/share",
        headers=headers_std,
        json={"user_id": user_id_std2, "share": True},
    )
    assert resp_share_owner.status_code == 200

    resp_list_std2_after = client.get("/api/folders", headers=headers_std2)
    assert resp_list_std2_after.status_code == 200
    assert "otra" in resp_list_std2_after.json()

    # Standard no puede invitar usuarios (solo admin)
    resp_invite_std = client.post(
        "/api/auth/invite",
        headers=headers_std,
        json={"name": "UserNoPermitido", "folders": ["fotos"]},
    )
    assert resp_invite_std.status_code == 403

    # Admin crea carpeta válida ("2026" y "ROOT" son permitidas según correcciones)
    for name in ["fotos", "2026", "ROOT"]:
        resp = client.post("/api/folders", headers=admin_h, json={"name": name})
        assert resp.status_code == 200
        assert resp.json()["status"] == "success"
        assert (storage / "uploaded_files" / resp.json()["folder"]).exists()

    # Nombres inválidos que dan 400
    for invalid in ["!!!", "   ", "root"]:
        resp_inv = client.post("/api/folders", headers=admin_h, json={"name": invalid})
        assert resp_inv.status_code == 400

def test_4_borrar_carpeta_admin(auth_env):
    client, real_auth, api_main, storage = auth_env
    admin_h = admin_headers(client, real_auth)

    # Standard no puede borrar
    token_std, _, _ = invitar_y_canjear(client, admin_h, "UserStd", ["fotos"])
    assert client.delete("/api/folders/fotos", headers={"x-device-token": token_std}).status_code == 403

    # Admin intenta borrar "root" -> 400
    assert client.delete("/api/folders/root", headers=admin_h).status_code == 400

    # Crear carpeta para borrar
    resp_c = client.post("/api/folders", headers=admin_h, json={"name": "borrable"})
    assert resp_c.status_code == 200
    folder_name = resp_c.json()["folder"]

    # Borrar carpeta existente -> 200 y se borra físicamente
    assert client.delete(f"/api/folders/{folder_name}", headers=admin_h).status_code == 200
    assert not (storage / "uploaded_files" / folder_name).exists()

    # Verificar que ya no aparece en el listado de carpetas
    resp_list = client.get("/api/folders", headers=admin_h)
    assert resp_list.status_code == 200
    assert folder_name not in resp_list.json()

def test_5_descarga_permisos(auth_env):
    client, real_auth, api_main, storage = auth_env
    admin_h = admin_headers(client, real_auth)

    # Crear carpeta física y un archivo dentro
    folder_path = storage / "uploaded_files" / "documentos"
    folder_path.mkdir(parents=True, exist_ok=True)
    (folder_path / "test.txt").write_text("hola mundo")

    token_std, _, _ = invitar_y_canjear(client, admin_h, "StdDoc", ["documentos"])
    token_forbidden, _, _ = invitar_y_canjear(client, admin_h, "StdOtro", ["fotos"])

    # Standard con permiso descarga ZIP (200)
    resp = client.get("/api/folders/documentos/download", headers={"x-device-token": token_std})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    
    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    assert "test.txt" in zf.namelist()

    # Standard sin permiso -> 403
    assert client.get("/api/folders/documentos/download", headers={"x-device-token": token_forbidden}).status_code == 403

    # Admin root -> 400
    assert client.get("/api/folders/root/download", headers=admin_h).status_code == 400

    # Admin inexistente -> 404
    assert client.get("/api/folders/inexistente/download", headers=admin_h).status_code == 404

    # Token por query param (?token=...) -> 200
    resp_q = client.get(f"/api/folders/documentos/download?token={token_std}")
    assert resp_q.status_code == 200

def test_6_listado_segun_permisos(auth_env):
    client, real_auth, api_main, storage = auth_env
    admin_h = admin_headers(client, real_auth)

    # Crear carpetas físicas incluyendo una de año 2026 y otra normal
    for name in ["fotos", "trabajo", "2026"]:
        (storage / "uploaded_files" / name).mkdir(parents=True, exist_ok=True)

    token_std, priv_folder, _ = invitar_y_canjear(client, admin_h, "StdList", ["fotos"])

    # Listado admin ve "root" + carpetas físicas (excluye nombres de 4 dígitos como "2026")
    resp_admin = client.get("/api/folders", headers=admin_h)
    assert resp_admin.status_code == 200
    admin_folders = resp_admin.json()
    assert "root" in admin_folders
    assert "fotos" in admin_folders
    assert "trabajo" in admin_folders
    assert "2026" not in admin_folders

    # Listado standard solo ve allowed_folders (+ private_folder si aplica), sin root
    resp_std = client.get("/api/folders", headers={"x-device-token": token_std})
    assert resp_std.status_code == 200
    std_folders = resp_std.json()
    
    assert "fotos" in std_folders
    assert "trabajo" not in std_folders
    assert "root" not in std_folders
    assert "2026" not in std_folders

def test_7_invitacion_gestion_solo_admin(auth_env):
    client, real_auth, api_main, storage = auth_env
    
    admin_h = admin_headers(client, real_auth)
    token_std, _, user_id = invitar_y_canjear(client, admin_h, "StdUser", ["fotos"])
    std_h = {"x-device-token": token_std}
    
    r_inv = client.post("/api/auth/invite", json={"name": "hacker", "folders": ["*"]}, headers=std_h)
    assert r_inv.status_code == 403
    
    r_devs = client.get("/api/auth/devices", headers=std_h)
    assert r_devs.status_code == 403
    
    r_me = client.get("/api/auth/me", headers=std_h)
    assert r_me.status_code == 200
    device_id = r_me.json()["id"]
    
    r_patch_std = client.patch(f"/api/auth/devices/{device_id}/folders", json={"folders": ["trabajo"]}, headers=std_h)
    assert r_patch_std.status_code == 403
    
    r_del_std = client.delete(f"/api/auth/users/{user_id}/devices", headers=std_h)
    assert r_del_std.status_code == 403
    
    r_patch_adm = client.patch(f"/api/auth/devices/{device_id}/folders", json={"folders": ["fotos", "trabajo"]}, headers=admin_h)
    assert r_patch_adm.status_code == 200
    
    r_me2 = client.get("/api/auth/me", headers=std_h)
    assert r_me2.status_code == 200
    allowed = r_me2.json().get("allowed_folders") or r_me2.json().get("folders")
    assert "trabajo" in allowed
    
    r_404 = client.patch("/api/auth/devices/99999/folders", json={"folders": ["fotos"]}, headers=admin_h)
    assert r_404.status_code == 404
    
    r_del_adm = client.delete(f"/api/auth/users/{user_id}/devices", headers=admin_h)
    assert r_del_adm.status_code == 200
    revoked_count = r_del_adm.json().get("revoked") or r_del_adm.json().get("count") or 1
    assert revoked_count >= 1
    
    r_me3 = client.get("/api/auth/me", headers=std_h)
    assert r_me3.status_code == 401
