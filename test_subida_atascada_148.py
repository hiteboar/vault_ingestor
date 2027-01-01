import subprocess
import shutil
from pathlib import Path
import pytest

HERE = Path(__file__).parent
UPLOAD_QUEUE_CORE_JS = HERE / "vault_mobile" / "uploadQueueCore.js"
UPLOAD_QUEUE_JS = HERE / "vault_mobile" / "uploadQueue.js"
APP_JS = HERE / "vault_mobile" / "App.js"

HAS_NODE = shutil.which("node") is not None


def run_node_snippet(snippet):
    if not HAS_NODE:
        pytest.skip("Node no esta disponible en el entorno")
    res = subprocess.run(
        ["node", "-e", snippet],
        capture_output=True,
        text=True,
        cwd=str(HERE)
    )
    assert res.returncode == 0, f"Error en node: {res.stderr}"
    return res.stdout.strip()


def test_stalled_logic_dynamic():
    if not HAS_NODE:
        pytest.skip("Node no esta disponible en el entorno")
    
    snippet = """
    const core = require('./vault_mobile/uploadQueueCore.js');
    
    const r1 = core.isStalled(1000, 2000);
    const r2 = core.isStalled(1000, 1000 + 120001);
    const r3 = core.isStalled(0, 999999999);
    const timeout = core.STALL_TIMEOUT_MS;
    
    const queue = [{id: '1', status: 'uploading', retries: 0}];
    const cancelRes = core.cancelAllEntries(queue);
    
    const failedEntry = { id: '2', status: 'uploading', attempts: 3 };
    const applied = core.applyFailure(failedEntry, 'Network error');
    
    const recoveryQueue = [{id: '3', status: 'uploading', progress: 10}];
    const recovered = core.recoverOnStartup(recoveryQueue);
    
    console.log(JSON.stringify({
        r1,
        r2,
        r3,
        timeout,
        cancelResIsEmpty: cancelRes.queue.length === 0 && cancelRes.removed.length === 1,
        appliedFailed: applied.status === 'failed' && applied.error === 'Network error',
        recoveredPending: recovered[0].status === 'pending'
    }));
    """
    out = run_node_snippet(snippet)
    import json
    data = json.loads(out)
    
    assert data["r1"] is False
    assert data["r2"] is True
    assert data["r3"] is False
    assert data["timeout"] == 120000
    assert data["cancelResIsEmpty"] is True
    assert data["appliedFailed"] is True
    assert data["recoveredPending"] is True


def test_upload_queue_core_static():
    assert UPLOAD_QUEUE_CORE_JS.exists(), "Falta uploadQueueCore.js"
    content = UPLOAD_QUEUE_CORE_JS.read_text(encoding="utf-8")
    assert "isStalled" in content
    assert "STALL_TIMEOUT_MS" in content
    assert "cancelAllEntries" in content
    assert "applyFailure" in content
    assert "recoverOnStartup" in content


def test_upload_queue_js_static():
    assert UPLOAD_QUEUE_JS.exists(), "Falta uploadQueue.js"
    content = UPLOAD_QUEUE_JS.read_text(encoding="utf-8")
    assert "resetUploadQueue" in content
    assert "isStalled" in content
    assert "queueGeneration++" in content


def test_app_js_static():
    assert APP_JS.exists(), "Falta App.js"
    content = APP_JS.read_text(encoding="utf-8")
    assert "Reiniciar cola de subidas" in content
    assert "uploadQueue.resetUploadQueue()" in content
    assert "Cola reiniciada" in content
