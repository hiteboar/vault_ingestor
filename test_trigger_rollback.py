"""Regresión (tarea 29): trigger_rollback usa os.getenv, debe importar os.

Antes faltaba el import y el rollback de emergencia moría con NameError
antes de intentar restaurar nada. Solo se importa el módulo; no se
ejecuta main() ni se toca ningún servicio.
"""
import importlib.util
from pathlib import Path


def test_trigger_rollback_importa_os():
    ruta = Path(__file__).parent / "scripts" / "trigger_rollback.py"
    spec = importlib.util.spec_from_file_location("trigger_rollback", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    assert modulo.os.getenv("STORAGE_DIR", "./vault_storage")
