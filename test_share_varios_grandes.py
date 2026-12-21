"""Tarea 43: Share Intent con varios archivos y vídeos grandes.

Criterio: compartir 20 fotos y un vídeo grande termina sin errores y con
progreso claro. Se prueba la lógica pura de la cola con Node, el endpoint
de estado/reanudación por trozos con la API de prueba y el cableado
estático del lote resiliente. Verificación final en la APK por Francisco.
"""
import json
import pathlib
import shutil
import subprocess

import pytest

RAIZ = pathlib.Path(__file__).parent
MOVIL = RAIZ / "vault_mobile"
APP_JS = (MOVIL / "App.js").read_text(encoding="utf-8")
API_JS = (MOVIL / "api.js").read_text(encoding="utf-8")
QUEUE_JS = (MOVIL / "uploadQueue.js").read_text(encoding="utf-8")


def _node(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("sin Node en este entorno")
    resultado = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, timeout=30,
        cwd=str(MOVIL),
    )
    assert resultado.returncode == 0, resultado.stderr
    return json.loads(resultado.stdout)


def test_progreso_lote_20_fotos_y_video():
    salida = _node("""
const core = require('./uploadQueueCore');
// Lote de 21: 20 fotos de 5 MB y un video de 200 MB. Ya terminaron 10 fotos
// (salieron de la cola) y el video va por la mitad.
const foto = 5 * 1024 * 1024, video = 200 * 1024 * 1024;
const totalBytes = 20 * foto + video;
const cola = [];
for (let i = 10; i < 20; i++) {
  cola.push({...core.createEntry({id:'f'+i, localUri:'file:///x/'+i, name:'foto'+i+'.jpg',
    size: foto, batchId:'lote-1', batchIndex:i, batchTotal:21, batchTotalBytes:totalBytes}, i),
    status:'pending'});
}
cola.unshift({...core.createEntry({id:'v', localUri:'file:///x/v', name:'video.mp4',
  size: video, batchId:'lote-1', batchIndex:20, batchTotal:21, batchTotalBytes:totalBytes}, 0),
  status:'uploading', chunkUploadId:'abc123'});
const qp = core.queueProgress(cola, {percent:50, loadedBytes: video/2});
console.log(JSON.stringify({qp, entrada: cola[0].chunkUploadId,
  faltan: core.missingChunks(6, [0,1,3])}));
""")
    qp = salida["qp"]
    assert qp["currentName"] == "video.mp4"
    assert qp["currentIndex"] == 21
    assert qp["batchTotal"] == 21
    assert qp["batchDone"] == 10
    assert qp["filePercent"] == 50
    # Hecho: 10 fotos (50 MB) + mitad del video (100 MB) de 300 MB = 50 %.
    assert qp["overallPercent"] == 50
    assert salida["entrada"] == "abc123"
    assert salida["faltan"] == [2, 4, 5]


def test_fallo_conserva_sesion_de_trozos_para_reanudar():
    salida = _node("""
const core = require('./uploadQueueCore');
let e = {...core.createEntry({id:'v', localUri:'file:///x/v', name:'video.mp4',
  size: 200*1024*1024}, 0), status:'uploading', chunkUploadId:'sesion1'};
e = core.applyFailure(e, 'sin red', 1000);
const reintento = core.applyManualRetry({...e, status:'failed'}, 2000);
console.log(JSON.stringify({trasFallo: e.chunkUploadId, estado: e.status,
  trasManual: reintento.chunkUploadId}));
""")
    assert salida == {"trasFallo": "sesion1", "estado": "pending",
                      "trasManual": "sesion1"}


def test_lote_resiliente_y_reanudacion_cableados():
    # Cada archivo se encola por separado y los fallos se devuelven.
    assert "const failures = []" in QUEUE_JS
    assert "return { entries, failures }" in QUEUE_JS
    assert "batchTotalBytes" in QUEUE_JS
    assert "No se pudieron copiar" in APP_JS
    assert "uploadQueue.queueProgress(queueEntries, queueProgress)" in APP_JS
    # Reanudación: sesión persistida, consulta de estado, sin cancelar al fallar.
    assert "resumeUploadId: entry.chunkUploadId" in QUEUE_JS
    assert "/api/upload/chunk/status" in API_JS
    assert "receivedSet.has(chunkIdx)" in API_JS
    assert "NO cancelar la sesion al fallar la red" in API_JS
    # La cancelación manual sí sigue cancelando en el servidor.
    assert API_JS.count("/api/upload/chunk/cancel") >= 1


# --- Servidor: estado de trozos para reanudar ---

TOKEN = {"X-Device-Token": "token-prueba-43"}


class _AuthDePrueba:
    def get_device_info(self, token):
        if token == TOKEN["X-Device-Token"]:
            return {"name": "prueba", "role": "admin",
                    "allowed_folders": ["*"]}
        return None


@pytest.fixture()
def api(tmp_path, monkeypatch):
    """api.main apuntando a temporales, como en test_ingesta."""
    from fastapi.testclient import TestClient

    import api.main as api_main
    from core.dedup import HashIndex

    storage = tmp_path / "storage"
    (storage / "uploaded_files").mkdir(parents=True)
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "META_LOG", storage / "metadata.jsonl")
    monkeypatch.setattr(api_main, "CACHE_DIR", storage / ".cache" / "thumbnails")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", storage / ".upload_chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", storage / "audit.log")
    monkeypatch.setattr(api_main, "hash_index",
                        HashIndex(storage / "dedup" / "hash_index.json"))
    monkeypatch.setattr(api_main, "metadata_cache",
                        api_main.MetadataManager())
    monkeypatch.setattr(api_main, "auth", _AuthDePrueba())
    cliente = TestClient(api_main.app, raise_server_exceptions=False)
    return cliente, storage


def test_status_devuelve_solo_trozos_completos(api):
    cliente, storage = api
    contenido = b"0123456789"  # 2 trozos de 5
    r = cliente.post("/api/upload/chunk/init", headers=TOKEN, json={
        "filename": "video.mp4", "total_size": len(contenido),
        "chunk_size": 5, "total_chunks": 2, "context": "root"})
    assert r.status_code == 200, r.text
    upload_id = r.json()["upload_id"]
    cliente.post("/api/upload/chunk", headers=TOKEN,
                 data={"upload_id": upload_id, "chunk_index": 0},
                 files={"chunk": ("chunk", contenido[:5],
                                  "application/octet-stream")})
    # Trozo 1 truncado: no debe contar como recibido.
    cliente.post("/api/upload/chunk", headers=TOKEN,
                 data={"upload_id": upload_id, "chunk_index": 1},
                 files={"chunk": ("chunk", b"67",
                                  "application/octet-stream")})
    r = cliente.post("/api/upload/chunk/status", headers=TOKEN,
                     json={"upload_id": upload_id})
    assert r.status_code == 200, r.text
    datos = r.json()
    assert datos["received_chunks"] == [0]
    assert datos["total_size"] == len(contenido)
    assert datos["total_chunks"] == 2
    # Reanudar subiendo solo el trozo que falta completa el archivo.
    cliente.post("/api/upload/chunk", headers=TOKEN,
                 data={"upload_id": upload_id, "chunk_index": 1},
                 files={"chunk": ("chunk", contenido[5:],
                                  "application/octet-stream")})
    r = cliente.post("/api/upload/chunk/status", headers=TOKEN,
                     json={"upload_id": upload_id})
    assert r.json()["received_chunks"] == [0, 1]


def test_status_sesion_inexistente_y_sin_token(api):
    cliente, _storage = api
    r = cliente.post("/api/upload/chunk/status", headers=TOKEN,
                     json={"upload_id": "0" * 32})
    assert r.status_code == 404
    r = cliente.post("/api/upload/chunk/status",
                     json={"upload_id": "0" * 32})
    assert r.status_code in (401, 422)
    r = cliente.post("/api/upload/chunk/status", headers=TOKEN,
                     json={"upload_id": "../fuera"})
    assert r.status_code == 400
