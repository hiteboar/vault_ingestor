"""
Pruebas estáticas para la tarea 33:
- Verificación de unicidad del endpoint POST /api/folders y ausencia de FolderNameRequest.
- Comprobación de que no quedan valores por defecto obsoletos (8000, 8081).
- Confirmación del uso del puerto canónico 8001 en los ficheros de configuración y despliegue.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent

def test_una_sola_definicion_post_folders():
    api_main = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    assert api_main.count('@app.post("/api/folders")') == 1
    assert "FolderNameRequest" not in api_main
    assert "class FolderCreate" in api_main
    assert "isalnum" in api_main

def test_sin_defaults_8000_8081():
    archivos = [
        ROOT / "api" / "main.py",
        ROOT / "app.py",
        ROOT / "run_vault.sh",
        ROOT / "version_desktop" / "console_ui.py",
        ROOT / "version_desktop" / "setup_desktop.py"
    ]
    for archivo in archivos:
        if archivo.exists():
            contenido = archivo.read_text(encoding="utf-8")
            assert '"8000"' not in contenido
            assert "'8000'" not in contenido
            assert "8081" not in contenido

def test_puerto_canonico_8001():
    app_py = (ROOT / "app.py").read_text(encoding="utf-8")
    api_main = (ROOT / "api" / "main.py").read_text(encoding="utf-8")
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    run_vault = (ROOT / "run_vault.sh").read_text(encoding="utf-8")

    assert '"8001"' in app_py or "'8001'" in app_py
    assert '"8001"' in api_main or "'8001'" in api_main
    assert "API_PORT=8001" in env_example
    assert "API_PORT" in run_vault
    assert "localhost:8001" not in run_vault
