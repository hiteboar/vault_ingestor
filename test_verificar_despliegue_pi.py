"""Pruebas unitarias sin red para scripts/verificar_despliegue_pi.py."""
import importlib.util
import json
import pathlib

RAIZ = pathlib.Path(__file__).parent
_spec = importlib.util.spec_from_file_location(
    "verificar_despliegue_pi",
    RAIZ / "scripts" / "verificar_despliegue_pi.py",
)
verificar_despliegue_pi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verificar_despliegue_pi)


def _openapi_con_rutas(rutas):
    paths = {}
    for metodo, ruta in rutas:
        paths.setdefault(ruta, {})[metodo.lower()] = {}
    return {"paths": paths}


def _crear_fetch(resp_health, resp_openapi):
    def _fetch(url, timeout):
        if url.endswith("/api/health"):
            return resp_health
        if url.endswith("/openapi.json"):
            return resp_openapi
        raise AssertionError(f"URL inesperada en prueba: {url}")

    return _fetch


def test_todo_presente_devuelve_verificado():
    fetch = _crear_fetch(
        (200, {"status": "ok"}),
        (200, _openapi_con_rutas(verificar_despliegue_pi.RUTAS_POR_DEFECTO)),
    )
    resultado = verificar_despliegue_pi.verificar(
        "https://vault-storage.taildb1883.ts.net/",
        verificar_despliegue_pi.RUTAS_POR_DEFECTO,
        fetch=fetch,
    )
    assert resultado["base_url"] == "https://vault-storage.taildb1883.ts.net"
    assert resultado["health_ok"] is True
    assert resultado["despliegue"] == "verificado"
    assert resultado["mensaje"] == "despliegue verificado en Pi"
    assert all(r["presente"] for r in resultado["rutas"])


def test_ruta_ausente_devuelve_sin_verificar():
    ruta_faltante = verificar_despliegue_pi.RUTAS_POR_DEFECTO[1]
    rutas_presentes = [
        r for r in verificar_despliegue_pi.RUTAS_POR_DEFECTO if r != ruta_faltante
    ]
    fetch = _crear_fetch(
        (200, {"status": "ok"}),
        (200, _openapi_con_rutas(rutas_presentes)),
    )
    resultado = verificar_despliegue_pi.verificar(
        verificar_despliegue_pi.BASE_URL_POR_DEFECTO,
        verificar_despliegue_pi.RUTAS_POR_DEFECTO,
        fetch=fetch,
    )
    assert resultado["health_ok"] is True
    assert resultado["despliegue"] == "sin_verificar"
    assert "fusionado/publicado, despliegue sin verificar" in resultado["mensaje"]
    assert ruta_faltante[1] in resultado["mensaje"]


def test_health_caido_devuelve_sin_verificar_aunque_rutas_presentes():
    fetch = _crear_fetch(
        (None, None),
        (200, _openapi_con_rutas(verificar_despliegue_pi.RUTAS_POR_DEFECTO)),
    )
    resultado = verificar_despliegue_pi.verificar(
        verificar_despliegue_pi.BASE_URL_POR_DEFECTO,
        verificar_despliegue_pi.RUTAS_POR_DEFECTO,
        fetch=fetch,
    )
    assert resultado["health_ok"] is False
    assert all(r["presente"] for r in resultado["rutas"])
    assert resultado["despliegue"] == "sin_verificar"
    assert "fusionado/publicado, despliegue sin verificar" in resultado["mensaje"]
    assert "health" in resultado["mensaje"]


def test_metodo_distinto_presente_se_considera_ausente():
    rutas_pedidas = [("POST", "/api/items/move")]
    fetch = _crear_fetch(
        (200, {"status": "ok"}),
        (200, _openapi_con_rutas([("GET", "/api/items/move")])),
    )
    resultado = verificar_despliegue_pi.verificar(
        verificar_despliegue_pi.BASE_URL_POR_DEFECTO,
        rutas_pedidas,
        fetch=fetch,
    )
    assert resultado["health_ok"] is True
    assert resultado["rutas"] == [
        {"metodo": "POST", "ruta": "/api/items/move", "presente": False}
    ]
    assert resultado["despliegue"] == "sin_verificar"


def test_main_json_y_registro_devuelve_cero(tmp_path, monkeypatch, capsys):
    fetch = _crear_fetch(
        (200, {"status": "ok"}),
        (200, _openapi_con_rutas(verificar_despliegue_pi.RUTAS_POR_DEFECTO)),
    )
    monkeypatch.setattr(verificar_despliegue_pi, "obtener_json", fetch)
    archivo_registro = tmp_path / "sub" / "despliegues.jsonl"

    codigo = verificar_despliegue_pi.main(
        [
            "--json",
            "--fusionado",
            "--publicado",
            "--registro",
            str(archivo_registro),
        ]
    )

    assert codigo == 0
    salida = json.loads(capsys.readouterr().out)
    assert salida["despliegue"] == "verificado"
    assert salida["fusionado"] is True
    assert salida["publicado"] is True

    lineas = archivo_registro.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 1
    registro = json.loads(lineas[0])
    assert registro["despliegue"] == "verificado"
    assert "registrado_en" in registro and registro["registrado_en"]


def test_main_devuelve_uno_con_ruta_ausente(monkeypatch, capsys):
    fetch = _crear_fetch(
        (200, {"status": "ok"}),
        (200, _openapi_con_rutas(verificar_despliegue_pi.RUTAS_POR_DEFECTO[:-1])),
    )
    monkeypatch.setattr(verificar_despliegue_pi, "obtener_json", fetch)

    codigo = verificar_despliegue_pi.main([])

    assert codigo == 1
    salida = capsys.readouterr().out
    assert "FALTA" in salida
    assert "despliegue sin verificar" in salida
