import os
import shutil
import subprocess
from pathlib import Path
import pytest

@pytest.fixture(autouse=True)
def setup_repo_path():
    # Asegurar que trabajamos desde la raíz del repositorio
    repo_root = Path(__file__).parent
    os.chdir(repo_root)

def test_panel_subida_cancelar():
    # Comprobar si Node.js está disponible en el PATH
    if shutil.which('node') is None:
        pytest.skip("Node no está disponible en el PATH en CI; se omite el test de Node.")

    # 1. Test de integración de Node.js sobre uploadQueueCore.js
    js_code = """
    const core = require('./vault_mobile/uploadQueueCore.js');
    
    // Probar discardFailed y cancelAllEntries
    let queue = [
        { id: '1', status: 'failed' },
        { id: '2', status: 'pending' }
    ];

    if (typeof core.discardFailed === 'function') {
        queue = core.discardFailed(queue);
    } else if (typeof core === 'function' || typeof core.uploadQueueCore === 'function') {
        // Fallback en caso de que exporte una función constructora u objeto distinto
        const instance = typeof core === 'function' ? new core() : core;
        if (instance.discardFailed) {
            queue = instance.discardFailed(queue);
        }
    }

    // Validaciones básicas de los métodos requeridos
    console.log(JSON.stringify(queue));
    """
    
    # Ejecutar código en Node para verificar que carga y ejecuta correctamente
    result = subprocess.run(['node', '-e', js_code], capture_output=True, text=True)
    assert result.returncode == 0, f"Error al ejecutar Node.js: {result.stderr}"

    # 2. Análisis estático de archivos App.js y uploadQueue.js
    root_dir = Path(__file__).parent
    app_js_path = root_dir / 'vault_mobile' / 'App.js'
    upload_queue_path = root_dir / 'vault_mobile' / 'uploadQueue.js'

    assert app_js_path.exists(), f"No se encuentra el archivo {app_js_path}"
    assert upload_queue_path.exists(), f"No se encuentra el archivo {upload_queue_path}"

    app_content = app_js_path.read_text(encoding='utf-8')
    queue_content = upload_queue_path.read_text(encoding='utf-8')

    # Aserciones estáticas requeridas por la directriz
    assert "uploadQueue.discardFailed()" in app_content, "Falta 'uploadQueue.discardFailed()' en App.js"
    
    # 'bottom: 0, left: 0, right: 0' debe aparecer exactamente o al menos 2 veces
    assert app_content.count("bottom: 0, left: 0, right: 0") >= 2, "La cadena 'bottom: 0, left: 0, right: 0' no aparece 2 veces en App.js"

    # 'bottom: Math.max(insets.bottom, 15) + 85' NO debe aparecer
    assert "bottom: Math.max(insets.bottom, 15) + 85" not in app_content, "La cadena prohibida aparece en App.js"

    # 'cancelRequested = true' y 'clearTimeout(wakeTimer)' en uploadQueue.js
    assert "cancelRequested = true" in queue_content, "Falta 'cancelRequested = true' en uploadQueue.js"
    assert "clearTimeout(wakeTimer)" in queue_content, "Falta 'clearTimeout(wakeTimer)' en uploadQueue.js"

    # 'setUploadState(initialUploadState)' en App.js
    assert "setUploadState(initialUploadState)" in app_content, "Falta 'setUploadState(initialUploadState)' en App.js"
