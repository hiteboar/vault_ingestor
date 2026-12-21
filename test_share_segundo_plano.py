"""Tarea 42: Share Intent con subida en segundo plano de verdad.

La logica pura de la cola (uploadQueueCore.js, sin React Native) se prueba
ejecutandola con Node si esta disponible; el resto son comprobaciones
estaticas sobre App.js/api.js/uploadQueue.js/app.json. La verificacion
final (compartir, cerrar la app y que termine sola) la hace Francisco en
la APK.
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
APP_JSON = json.loads((MOVIL / "app.json").read_text(encoding="utf-8"))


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


def test_cola_reintenta_con_backoff_y_no_pierde_archivo():
    salida = _node("""
const core = require('./uploadQueueCore');
let e = core.createEntry({id:'1', localUri:'file:///x/a.jpg', name:'a.jpg', size:1000}, 0);
const pasos = [];
for (let i = 0; i < core.MAX_QUEUE_ATTEMPTS; i++) {
  e = core.applyFailure(e, 'sin red', 100000);
  pasos.push({status: e.status, attempts: e.attempts, nextRetryAt: e.nextRetryAt, localUri: e.localUri});
}
console.log(JSON.stringify(pasos));
""")
    # Reprogramada con espera creciente mientras quedan intentos...
    assert [p["status"] for p in salida[:-1]] == ["pending"] * (len(salida) - 1)
    esperas = [p["nextRetryAt"] for p in salida[:-1]]
    assert esperas == sorted(esperas) and len(set(esperas)) == len(esperas)
    # ...y al agotarlos queda 'failed' esperando reintento manual, sin
    # descartar la copia local.
    assert salida[-1]["status"] == "failed"
    assert all(p["localUri"] == "file:///x/a.jpg" for p in salida)


def test_cola_reanudacion_tras_cerrar_app():
    salida = _node("""
const core = require('./uploadQueueCore');
const cola = core.sanitizeQueue([
  {...core.createEntry({id:'a', localUri:'file:///x/a.jpg', name:'a.jpg'}, 0), status:'uploading', nativeUploadId:'n1'},
  {...core.createEntry({id:'b', localUri:'file:///x/b.jpg', name:'b.jpg'}, 1), status:'failed'},
  {id:'roto'},
  'basura',
]);
const recuperada = core.recoverOnStartup(cola, 5000);
console.log(JSON.stringify({
  total: recuperada.length,
  a: recuperada.find(e => e.id === 'a'),
  b: recuperada.find(e => e.id === 'b').status,
  siguienteAhora: core.nextDueEntry(recuperada, 5000),
  siguienteTrasEspera: core.nextDueEntry(recuperada, 5000 + 61000).id,
  reintentoManual: core.applyManualRetry(recuperada.find(e => e.id === 'b'), 6000),
}));
""")
    assert salida["total"] == 2  # entradas invalidas fuera
    assert salida["a"]["status"] == "pending"
    assert salida["a"]["nextRetryAt"] == 5000 + 60000
    assert salida["b"] == "failed"
    assert salida["siguienteAhora"] is None  # gracia para el evento nativo
    assert salida["siguienteTrasEspera"] == "a"
    assert salida["reintentoManual"]["status"] == "pending"
    assert salida["reintentoManual"]["attempts"] == 0


def test_umbral_segundo_plano_directo():
    salida = _node("""
const core = require('./uploadQueueCore');
console.log(JSON.stringify({
  foto: core.useBackgroundDirect({size: 8 * 1024 * 1024}),
  video90: core.useBackgroundDirect({size: core.BACKGROUND_DIRECT_MAX_BYTES}),
  enorme: core.useBackgroundDirect({size: core.BACKGROUND_DIRECT_MAX_BYTES + 1}),
  limiteMb: core.BACKGROUND_DIRECT_MAX_BYTES / (1024 * 1024),
}));
""")
    assert salida == {"foto": True, "video90": True, "enorme": False, "limiteMb": 90}


def test_copia_propia_y_cola_persistente():
    assert "pending_uploads/" in QUEUE_JS
    assert "documentDirectory}upload_queue.json" in QUEUE_JS
    assert "FileSystem.copyAsync" in QUEUE_JS
    # La copia solo se borra al retirar la entrada (exito o cancelacion).
    assert QUEUE_JS.count("deleteAsync(entry.localUri") == 1


def test_notificacion_nativa_y_reintento():
    assert "enabled: true" in QUEUE_JS
    assert "onCompleteTitle: 'Subida completada'" in QUEUE_JS
    assert "FAILED_CATEGORY_ID" in QUEUE_JS
    assert "buttonTitle: 'Reintentar'" in QUEUE_JS
    assert "uploadQueue.RETRY_ACTION_ID" in APP_JS
    assert "notification: options.notification" in API_JS
    assert "onCancelled" in API_JS


def test_share_encola_y_cierra_modal():
    assert "uploadQueue.enqueueSharedFiles(files, selectedShareFolder)" in APP_JS
    assert "Subir en segundo plano" in APP_JS
    assert "uploadQueue.initUploadQueue()" in APP_JS
    assert "uploadQueue.processQueue()" in APP_JS  # al volver a primer plano


def test_permisos_segundo_plano():
    permisos = APP_JSON["expo"]["android"]["permissions"]
    assert "android.permission.POST_NOTIFICATIONS" in permisos
    assert "android.permission.FOREGROUND_SERVICE" in permisos
    assert "android.permission.FOREGROUND_SERVICE_DATA_SYNC" in permisos
