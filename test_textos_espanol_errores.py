# Test: test_textos_espanol_errores.py
from pathlib import Path
import re

def test_textos_espanol_errores():
    base_dir = Path(__file__).parent
    app_js_path = base_dir / "vault_mobile" / "App.js"
    api_js_path = base_dir / "vault_mobile" / "api.js"

    assert app_js_path.exists(), f"No se encuentra App.js en {app_js_path}"
    assert api_js_path.exists(), f"No se encuentra api.js en {api_js_path}"

    app_content = app_js_path.read_text(encoding="utf-8")
    api_content = api_js_path.read_text(encoding="utf-8")

    # 1. Sin alert() nativo en App.js (Alert.alert permitido)
    native_alert_pattern = re.compile(r'(?<![\w.])alert\s*\(')
    matches = native_alert_pattern.findall(app_content)
    assert len(matches) == 0, f"Se encontraron alertas nativas prohibidas en App.js: {matches}"

    # 2. Ninguna cadena EN prohibida en App.js
    prohibited_strings = [
        "Link Vault", "Scan a QR", "OR MANUALLY", "Server URL", "Cancel Scan", 
        "Delete File", "Delete Folder", "No files in this folder", "By time", 
        "By type", "Disk Usage", "Files in Vault", "Error loading image", 
        "Error loading video", "Could not", "File Information", "Close Info", 
        "Map Explorer", "Control Panel", "New Folder", "Folder name", 
        "Select Media", "Link error", "Camera permission is required", 
        "Not Connected", "seguira", "seguiran", "avisara", "cancelara", "borrara"
    ]
    for s in prohibited_strings:
        assert s not in app_content, f"La cadena prohibida '{s}' sigue presente en App.js"

    # 3. Mapeo login presente en App.js
    assert "PIN incorrecto o caducado" in app_content, "Falta el mensaje de PIN incorrecto o caducado en App.js"
    assert "No se pudo conectar con el servidor" in app_content, "Falta el mensaje de conexión con el servidor en App.js"
    assert "e.status === 401" in app_content, "Falta la validación de estado 401 en App.js"

    # 4. Validaciones en api.js
    assert "Not connected" not in api_content, "La cadena 'Not connected' todavía aparece en api.js"
    assert "HTTP error" not in api_content, "La cadena 'HTTP error' todavía aparece en api.js"
    assert "error.status = response.status" in api_content, "Falta asignar error.status en api.js"
    assert "Sin conexión con tu galería." in api_content, "Falta el mensaje 'Sin conexión con tu galería.' en api.js"
