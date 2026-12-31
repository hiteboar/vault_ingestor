import importlib.util
from pathlib import Path

# Carga del módulo desde Path(__file__).parent/scripts/ci_local.py usando importlib.util
scripts_path = Path(__file__).parent / "scripts" / "ci_local.py"
spec = importlib.util.spec_from_file_location("ci_local", scripts_path)
ci_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_local)

filtrar_requirements = ci_local.filtrar_requirements
resumen_pytest = ci_local.resumen_pytest


def test_ci_local_behavior():
    # 1. filtrar_requirements
    reqs_input = "requests==1\npywebview==5\nPystray==0.19\npytest"
    resultado_reqs = filtrar_requirements(reqs_input)

    assert "requests" in resultado_reqs
    assert "pytest" in resultado_reqs
    assert "pywebview" not in resultado_reqs
    assert "pystray" not in resultado_reqs

    # 2. resumen_pytest (caso con salida estándar)
    output_pytest = "a\n\n== 3 passed ==\n"
    assert resumen_pytest(output_pytest) == "== 3 passed =="

    # 3. resumen_pytest (caso sin salida)
    assert resumen_pytest("") == "Sin salida de pytest"


import json
from datetime import datetime, timedelta, timezone


def test_clave_cache_estable_y_cambia_con_entradas():
    deps = {"pytest": "8.0.0"}
    rt = {"python": "3.12"}
    base = ci_local.clave_cache("abc123", "pytest -q", deps, rt)

    assert base == ci_local.clave_cache("abc123", "pytest -q", dict(deps), dict(rt))
    assert ci_local.clave_cache("def456", "pytest -q", deps, rt) != base
    assert ci_local.clave_cache("abc123", "pytest -k x", deps, rt) != base
    assert ci_local.clave_cache("abc123", "pytest -q", {"pytest": "8.1.0"}, rt) != base
    assert ci_local.clave_cache("abc123", "pytest -q", deps, {"python": "3.13"}) != base


def test_cache_roundtrip_caducidad_y_casos_nulos(tmp_path):
    cache_dir = str(tmp_path / "cache")
    ahora = datetime.now(timezone.utc)
    clave = "clave_verde"

    ci_local.guardar_cache(cache_dir, clave, {"resultado": "VERDE", "clave": clave, "arbol": "t1", "commit_origen": "abc", "timestamp": ahora.isoformat(), "duracion_original_s": 10, "resumen": "ok"})
    leido = ci_local.leer_cache(cache_dir, clave, ahora=ahora)
    assert leido is not None
    assert leido["resultado"] == "VERDE"

    assert ci_local.leer_cache(cache_dir, clave, ahora=ahora + timedelta(hours=25)) is None

    ci_local.guardar_cache(cache_dir, "clave_rojo", {"resultado": "ROJO", "clave": "clave_rojo", "arbol": "t1", "commit_origen": "abc", "timestamp": ahora.isoformat(), "duracion_original_s": 10, "resumen": "ok"})
    assert ci_local.leer_cache(cache_dir, "clave_rojo", ahora=ahora) is None

    assert ci_local.leer_cache(cache_dir, "clave_distinta", ahora=ahora) is None

    (tmp_path / "cache" / "clave_corrupta.json").write_text("no-es-json", encoding="utf-8")
    assert ci_local.leer_cache(cache_dir, "clave_corrupta", ahora=ahora) is None


def test_registrar_evento_cache(tmp_path):
    cache_dir = str(tmp_path / "cache")
    ci_local.registrar_evento_cache(cache_dir, {"tipo": "hit", "clave": "k1"})

    lineas = (tmp_path / "cache" / "eventos.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1
    evento = json.loads(lineas[0])
    assert evento["tipo"] == "hit"
    assert "ts" in evento and evento["ts"]


def test_hash_archivo_ausente_y_cambia_con_contenido(tmp_path):
    archivo = tmp_path / "datos.txt"
    assert ci_local.hash_archivo(str(archivo)) is None

    archivo.write_text("contenido v1", encoding="utf-8")
    h1 = ci_local.hash_archivo(str(archivo))

    archivo.write_text("contenido v2", encoding="utf-8")
    h2 = ci_local.hash_archivo(str(archivo))

    assert h1 is not None and h2 is not None
    assert h1 != h2
