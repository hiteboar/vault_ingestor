"""Verifica el estado real del servicio vault_ingestor desplegado en la Pi.

Que un cambio esté fusionado o publicado en el repositorio no implica que esté
desplegado en producción (publicado != desplegado). Este script consulta por
HTTP GET los endpoints públicos `/api/health` y `/openapi.json` (sin tokens ni
dependencias externas) para comprobar que el servicio responde y expone las
rutas esperadas.

Uso:
    python3 scripts/verificar_despliegue_pi.py
    python3 scripts/verificar_despliegue_pi.py --base-url https://... --json
    python3 scripts/verificar_despliegue_pi.py --ruta POST:/api/items/move --registro logs/despliegues.jsonl
"""
import argparse
from datetime import datetime, timezone
import json
import pathlib
import sys
from typing import Callable, Optional, Sequence, Tuple
import urllib.error
import urllib.request

BASE_URL_POR_DEFECTO = "https://vault-storage.taildb1883.ts.net"
RUTAS_POR_DEFECTO = [
    ("POST", "/api/folders/{folder_name}/share"),
    ("POST", "/api/items/move"),
    ("PUT", "/api/items/{item_id}/gps"),
    ("POST", "/api/upload/chunk/cancel"),
]


def obtener_json(
    url: str,
    timeout: float = 10,
) -> Tuple[Optional[int], Optional[dict]]:
    """Realiza un GET HTTP y devuelve (codigo_http, dict_o_None) sin lanzar."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "vault-ingestor-verificar-despliegue/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            codigo = getattr(resp, "status", None)
            if codigo is None:
                codigo = resp.getcode()
            cuerpo = resp.read().decode("utf-8")
        datos = json.loads(cuerpo)
        if not isinstance(datos, dict):
            return codigo, None
        return codigo, datos
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None, None


def verificar(
    base_url: str,
    rutas: Sequence[Tuple[str, str]],
    timeout: float = 10,
    fetch: Callable[[str, float], Tuple[Optional[int], Optional[dict]]] = obtener_json,
    fusionado: Optional[bool] = None,
    publicado: Optional[bool] = None,
) -> dict:
    """Comprueba /api/health y la presencia de las rutas esperadas en /openapi.json."""
    base = base_url.rstrip("/")

    codigo_health, datos_health = fetch(f"{base}/api/health", timeout)
    health_ok = bool(
        codigo_health == 200
        and isinstance(datos_health, dict)
        and datos_health.get("status") == "ok"
    )

    codigo_openapi, datos_openapi = fetch(f"{base}/openapi.json", timeout)
    paths = (
        datos_openapi.get("paths")
        if codigo_openapi == 200 and isinstance(datos_openapi, dict)
        else None
    )
    if not isinstance(paths, dict):
        paths = {}

    resultados_rutas = []
    for metodo, ruta in rutas:
        metodo_norm = metodo.upper()
        entrada = paths.get(ruta)
        presente = isinstance(entrada, dict) and (metodo_norm.lower() in entrada)
        resultados_rutas.append(
            {
                "metodo": metodo_norm,
                "ruta": ruta,
                "presente": presente,
            }
        )

    todas_presentes = all(r["presente"] for r in resultados_rutas)
    if health_ok and todas_presentes:
        despliegue = "verificado"
        mensaje = "despliegue verificado en Pi"
    else:
        despliegue = "sin_verificar"
        faltantes = []
        if not health_ok:
            faltantes.append("health")
        ausentes = [
            f"{r['metodo']} {r['ruta']}"
            for r in resultados_rutas
            if not r["presente"]
        ]
        if ausentes:
            faltantes.append("rutas ausentes: " + ", ".join(ausentes))
        mensaje = (
            "fusionado/publicado, despliegue sin verificar"
            f" (falta: {'; '.join(faltantes)})"
        )

    return {
        "base_url": base,
        "fusionado": fusionado,
        "publicado": publicado,
        "health_ok": health_ok,
        "rutas": resultados_rutas,
        "despliegue": despliegue,
        "mensaje": mensaje,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Punto de entrada CLI; devuelve 0 si el despliegue está verificado y 1 si no."""
    parser = argparse.ArgumentParser(
        description=(
            "Verifica el despliegue real de vault_ingestor en la Pi "
            "consultando /api/health y /openapi.json."
        )
    )
    parser.add_argument(
        "--base-url",
        default=BASE_URL_POR_DEFECTO,
        help=f"URL base del servicio (por defecto: {BASE_URL_POR_DEFECTO}).",
    )
    parser.add_argument(
        "--ruta",
        action="append",
        default=None,
        metavar="METODO:/ruta",
        help="Ruta a verificar en formato METODO:/ruta (repetible; sustituye a las de por defecto).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Tiempo máximo de espera por petición en segundos (por defecto: 10).",
    )
    parser.add_argument(
        "--fusionado",
        action="store_true",
        help="Marca el cambio como fusionado.",
    )
    parser.add_argument(
        "--publicado",
        action="store_true",
        help="Marca el cambio como publicado.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="salida_json",
        help="Imprime el resultado como JSON.",
    )
    parser.add_argument(
        "--registro",
        default=None,
        metavar="RUTA",
        help="Añade el resultado como línea JSONL en RUTA con marca temporal UTC.",
    )

    args = parser.parse_args(argv)

    if args.ruta:
        rutas = []
        for item in args.ruta:
            if ":" not in item:
                parser.error(
                    f"Formato inválido para --ruta: {item!r} (esperado METODO:/ruta)"
                )
            metodo_raw, ruta = item.split(":", 1)
            metodo = metodo_raw.strip().upper()
            if not metodo or not metodo.isalpha() or not ruta.startswith("/"):
                parser.error(
                    f"Formato inválido para --ruta: {item!r} (esperado METODO:/ruta)"
                )
            rutas.append((metodo, ruta))
    else:
        rutas = list(RUTAS_POR_DEFECTO)

    resultado = verificar(
        base_url=args.base_url,
        rutas=rutas,
        timeout=args.timeout,
        fetch=obtener_json,
        fusionado=args.fusionado,
        publicado=args.publicado,
    )

    if args.registro:
        ruta_registro = pathlib.Path(args.registro)
        ruta_registro.parent.mkdir(parents=True, exist_ok=True)
        entrada = dict(resultado)
        entrada["registrado_en"] = datetime.now(timezone.utc).isoformat()
        with ruta_registro.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entrada, ensure_ascii=False) + "\n")

    if args.salida_json:
        print(json.dumps(resultado, ensure_ascii=False))
    else:
        estado_health = "OK" if resultado["health_ok"] else "FALTA"
        print(f"health: {estado_health} ({resultado['base_url']}/api/health)")
        for item in resultado["rutas"]:
            estado = "OK" if item["presente"] else "FALTA"
            print(f"{estado} {item['metodo']} {item['ruta']}")
        print(resultado["mensaje"])

    return 0 if resultado["despliegue"] == "verificado" else 1


if __name__ == "__main__":
    sys.exit(main())
