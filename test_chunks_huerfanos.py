import time
import json
import asyncio
import pytest
from fastapi.testclient import TestClient
import api.main as api_main

class FakeAuth:
    def get_device_info(self, token: str):
        if token == "admin-token":
            return {"name": "admin", "role": "admin", "allowed_folders": ["*"]}
        return None

@pytest.fixture
def api(tmp_path, monkeypatch):
    chunks_dir = tmp_path / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(api_main, "CHUNKS_DIR", chunks_dir)
    monkeypatch.setattr(api_main, "auth", FakeAuth())
    client = TestClient(api_main.app, raise_server_exceptions=False)
    return client, chunks_dir

def _sesion(chunks_dir, nombre, last_activity):
    s_dir = chunks_dir / nombre
    s_dir.mkdir(parents=True, exist_ok=True)
    meta = s_dir / "session.json"
    meta.write_text(json.dumps({"last_activity": last_activity}))
    return s_dir

def test_alta_no_limpia(api, monkeypatch):
    client, chunks_dir = api
    s_dir = _sesion(chunks_dir, "pausada", time.time())
    llamadas = []
    monkeypatch.setattr(api_main, "cleanup_orphaned_chunks", lambda *a, **k: llamadas.append(1))
    
    response = client.post(
        "/api/upload/chunk/init",
        json={
            "filename": "test.mp4",
            "total_size": 1024,
            "chunk_size": 512,
            "total_chunks": 2,
            "context": "root"
        },
        headers={"x-device-token": "admin-token"}
    )
    
    assert response.status_code == 200
    assert llamadas == []
    assert s_dir.exists()

def test_purga_selectiva(api):
    client, chunks_dir = api
    expirada = _sesion(chunks_dir, "expirada", time.time() - 90000)
    vigente = _sesion(chunks_dir, "vigente", time.time() - 3600)
    
    api_main.cleanup_orphaned_chunks()
    
    assert not expirada.exists()
    assert vigente.exists()

def test_ttl_env(api, monkeypatch):
    client, chunks_dir = api
    vieja = _sesion(chunks_dir, "vieja", time.time() - 120)
    monkeypatch.setenv("CHUNK_SESSION_TTL_SECONDS", "60")
    api_main.cleanup_orphaned_chunks()
    assert not vieja.exists()

    otra = _sesion(chunks_dir, "otra", time.time() - 120)
    monkeypatch.setenv("CHUNK_SESSION_TTL_SECONDS", "abc")
    api_main.cleanup_orphaned_chunks()
    assert otra.exists()

def test_worker_desacoplado(api, monkeypatch):
    client, chunks_dir = api
    expirada = _sesion(chunks_dir, "expirada", time.time() - 90000)
    monkeypatch.delenv("CHUNK_SESSION_TTL_SECONDS", raising=False)

    async def run_worker():
        task = asyncio.create_task(api_main._chunk_cleanup_worker(interval_seconds=0.01))
        await asyncio.sleep(0.1)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(run_worker())
    assert not expirada.exists()
