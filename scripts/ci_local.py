#!/usr/bin/env python3
"""
Módulo ci_local.py - CI local para vault_ingestor.

Uso y flujo del equipo:
1. Desarrollar cambios en rama local o preparar una Pull Request.
2. Ejecutar este script para validar localmente antes de solicitar fusión:
   python3 scripts/ci_local.py --rama <nombre-rama> [--conservar] [--timeout 900]
   o bien:
   python3 scripts/ci_local.py --pr <numero-pr> [--conservar]
3. Revisar el resultado final impreso:
   - CI LOCAL: VERDE (...) -> Apto para solicitar fusión.
   - CI LOCAL: ROJO (...) -> Corregir errores antes de pedir fusión.
   - CI LOCAL: ERROR (...) -> Fallo en la preparación, clonación o entorno.
"""

import argparse
import hashlib
import json
import platform
from datetime import datetime, timedelta, timezone
import os
import shutil
import subprocess
import sys
import tempfile
import time


CACHE_TTL_HORAS = 24


def hash_archivo(ruta):
    try:
        h = hashlib.sha256()
        with open(ruta, "rb") as f:
            for bloque in iter(lambda: f.read(65536), b""):
                h.update(bloque)
        return h.hexdigest()
    except Exception:
        return None


def clave_cache(arbol, comando, dependencias, runtime):
    payload = {
        "arbol": arbol,
        "comando": comando,
        "dependencias": dependencias,
        "runtime": runtime,
    }
    serializado = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()


def leer_cache(dir_cache, clave, ahora=None):
    try:
        ruta = os.path.join(dir_cache, f"{clave}.json")
        with open(ruta, "r", encoding="utf-8") as f:
            datos = json.load(f)
        if not isinstance(datos, dict):
            return None
        if datos.get("resultado") != "VERDE":
            return None
        if datos.get("clave") != clave:
            return None
        ts_raw = datos.get("timestamp")
        if not isinstance(ts_raw, str) or not ts_raw:
            return None
        ts_norm = ts_raw[:-1] + "+00:00" if ts_raw.endswith("Z") else ts_raw
        ts = datetime.fromisoformat(ts_norm)
        if ts.tzinfo is None or ts.utcoffset() is None:
            return None
        if ahora is None:
            ahora_dt = datetime.now(timezone.utc)
        elif isinstance(ahora, datetime):
            if ahora.tzinfo is None or ahora.utcoffset() is None:
                return None
            ahora_dt = ahora
        elif isinstance(ahora, str):
            ahora_norm = ahora[:-1] + "+00:00" if ahora.endswith("Z") else ahora
            ahora_dt = datetime.fromisoformat(ahora_norm)
            if ahora_dt.tzinfo is None or ahora_dt.utcoffset() is None:
                return None
        else:
            return None
        edad = ahora_dt - ts
        if edad < timedelta(0) or edad > timedelta(hours=CACHE_TTL_HORAS):
            return None
        return datos
    except Exception:
        return None


def guardar_cache(dir_cache, clave, datos):
    ruta_tmp = None
    try:
        os.makedirs(dir_cache, exist_ok=True)
        ruta_destino = os.path.join(dir_cache, f"{clave}.json")
        ruta_tmp = os.path.join(
            dir_cache, f".{clave}.{os.getpid()}.{time.time_ns()}.tmp"
        )
        with open(ruta_tmp, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, sort_keys=True, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(ruta_tmp, ruta_destino)
        return True
    except Exception:
        if ruta_tmp:
            try:
                if os.path.exists(ruta_tmp):
                    os.remove(ruta_tmp)
            except Exception:
                pass
        return False


def registrar_evento_cache(dir_cache, evento):
    try:
        os.makedirs(dir_cache, exist_ok=True)
        registro = dict(evento) if isinstance(evento, dict) else {"evento": evento}
        registro["ts"] = datetime.now(timezone.utc).isoformat()
        ruta = os.path.join(dir_cache, "eventos.jsonl")
        linea = json.dumps(registro, ensure_ascii=False, sort_keys=True)
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except Exception:
        pass


def _salida(cmd):
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            return ""
        return ((proc.stdout or "") + (proc.stderr or "")).strip()
    except Exception:
        return ""


def datos_cache_ci(dir_temp, python_bin):
    try:
        arbol = _salida(["git", "-C", dir_temp, "rev-parse", "HEAD^{tree}"])
        commit = _salida(["git", "-C", dir_temp, "rev-parse", "HEAD"])
        if not arbol or not commit:
            return None
        comando = ["python", "-m", "pytest", "-q"]
        dependencias = {
            "requirements.txt": hash_archivo(os.path.join(dir_temp, "requirements.txt")),
            "vault_mobile/package.json": hash_archivo(
                os.path.join(dir_temp, "vault_mobile", "package.json")
            ),
            "vault_mobile/package-lock.json": hash_archivo(
                os.path.join(dir_temp, "vault_mobile", "package-lock.json")
            ),
        }
        pytest_raw = _salida([python_bin, "-m", "pytest", "--version"])
        pytest_ver = pytest_raw.splitlines()[0].strip() if pytest_raw else ""
        pip_freeze = _salida([python_bin, "-m", "pip", "freeze"])
        runtime = {
            "platform": platform.platform(),
            "python": _salida([python_bin, "--version"]),
            "pytest": pytest_ver,
            "pip_freeze_sha256": hashlib.sha256(pip_freeze.encode("utf-8")).hexdigest(),
        }
        clave = clave_cache(arbol, comando, dependencias, runtime)
        return {
            "arbol": arbol,
            "commit": commit,
            "clave": clave,
            "comando": comando,
            "dependencias": dependencias,
            "runtime": runtime,
        }
    except Exception:
        return None


def filtrar_requirements(texto: str) -> str:
    """Filtra el contenido de requirements.txt quitando líneas pywebview y pystray (insensible a mayúsculas)."""
    lineas_filtradas = []
    for linea in texto.splitlines():
        linea_lower = linea.lower()
        if "pywebview" in linea_lower or "pystray" in linea_lower:
            continue
        lineas_filtradas.append(linea)
    return "\n".join(lineas_filtradas) + "\n"


def resumen_pytest(salida: str) -> str:
    """Devuelve la última línea no vacía de la salida de pytest."""
    lineas = [l.strip() for l in salida.splitlines() if l.strip()]
    if not lineas:
        return "Sin salida de pytest"
    return lineas[-1]


def main():
    parser = argparse.ArgumentParser(
        description="Ejecuta CI local para vault_ingestor."
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--rama", help="Nombre de la rama a probar")
    grupo.add_argument("--pr", type=int, help="Número de PR a probar")

    parser.add_argument(
        "--repo",
        default="https://github.com/hiteboar/vault_ingestor",
        help="URL del repositorio",
    )
    parser.add_argument(
        "--sin-instalar",
        metavar="RUTA_VENV",
        help="Ruta a venv existente; usa su python y omite instalación",
    )
    parser.add_argument('--instalar', action='store_true', help="Forzar instalacion de dependencias")
    parser.add_argument(
        "--conservar",
        action="store_true",
        help="Conserva el directorio temporal e imprime su ruta",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=900,
        help="Timeout en segundos para pytest (defecto 900)",
    )

    parser.add_argument("--sin-cache", action="store_true", help="No reutilizar ni guardar caché CI")
    parser.add_argument("--cache-dir", default="~/.cache/vault_ingestor/ci_local", help="Directorio de caché CI")
    args = parser.parse_args()

    identificador = f"rama {args.rama}" if args.rama else f"PR #{args.pr}"
    tiempo_inicio = time.time()
    dir_temp = tempfile.mkdtemp(prefix="ci_local_vault_")
    exito_prep = False

    try:
        # 1. Clonación
        if args.rama:
            cmd_clone = [
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                args.rama,
                args.repo,
                dir_temp,
            ]
        else:
            cmd_clone = ["git", "clone", "--depth", "1", args.repo, dir_temp]

        res_clone = subprocess.run(cmd_clone, capture_output=True, text=True)
        if res_clone.returncode != 0:
            print(res_clone.stderr, file=sys.stderr)
            print(f"CI LOCAL: ERROR clonando repositorio ({identificador})")
            sys.exit(2)

        # Si es PR, configurar fetch y checkout específicos
        if args.pr:
            os.chdir(dir_temp)
            res_fetch = subprocess.run(
                [
                    "git",
                    "fetch",
                    "--depth",
                    "1",
                    "origin",
                    f"refs/pull/{args.pr}/head:ci-pr",
                ],
                capture_output=True,
                text=True,
            )
            if res_fetch.returncode != 0:
                print(res_fetch.stderr, file=sys.stderr)
                print(f"CI LOCAL: ERROR haciendo fetch de PR #{args.pr}")
                sys.exit(2)

            res_co = subprocess.run(
                ["git", "checkout", "ci-pr"], capture_output=True, text=True
            )
            if res_co.returncode != 0:
                print(res_co.stderr, file=sys.stderr)
                print(f"CI LOCAL: ERROR haciendo checkout de PR #{args.pr}")
                sys.exit(2)
        else:
            os.chdir(dir_temp)

        # 2. Configurar entorno Python y dependencias
        venv_defecto = os.path.expanduser('~/sistema-multiagente/entornos/vault_ingestor/venv')
        ruta_venv = args.sin_instalar or (venv_defecto if not args.instalar and os.path.exists(os.path.join(venv_defecto, 'bin', 'python')) else None)
        if ruta_venv:
            python_bin = os.path.join(ruta_venv, 'bin', 'python')
            if not os.path.exists(python_bin):
                python_bin = os.path.join(ruta_venv, 'Scripts', 'python.exe')
            if not os.path.exists(python_bin):
                print(f"CI LOCAL: ERROR venv no valido en {ruta_venv}")
                sys.exit(2)
            print(f"Reutilizando venv existente en {ruta_venv}")
        else:
            res_venv = subprocess.run(
                [sys.executable, "-m", "venv", ".venv"],
                capture_output=True,
                text=True,
            )
            if res_venv.returncode != 0:
                print(res_venv.stderr, file=sys.stderr)
                print(f"CI LOCAL: ERROR creando entorno virtual")
                sys.exit(2)

            if os.name == "nt":
                python_bin = os.path.join(dir_temp, ".venv", "Scripts", "python.exe")
            else:
                python_bin = os.path.join(dir_temp, ".venv", "bin", "python")

            req_path = os.path.join(dir_temp, "requirements.txt")
            if os.path.exists(req_path):
                with open(req_path, "r", encoding="utf-8") as f:
                    contenido_req = f.read()
                contenido_filtrado = filtrar_requirements(contenido_req)
                with open(req_path, "w", encoding="utf-8") as f:
                    f.write(contenido_filtrado)

                [
                    python_bin,
                    "-m",
                    "pip",
                    "install",
                    "-q",
                    "--retries",
                    "5",
                    "--timeout",
                    "120",
                    "--resume-retries",
                    "5",
                    "--only-binary=:all:",
                    "-r",
                    "requirements.txt",
                ]
                res_pip = subprocess.run(cmd_pip, capture_output=True, text=True)
                if res_pip.returncode != 0:
                    res_pip = subprocess.run(cmd_pip, capture_output=True, text=True)
                if res_pip.returncode != 0:
                    print(res_pip.stderr)
                    print("CI LOCAL: ERROR instalando dependencias pip")
                    sys.exit(2)

            # Instalar paquete en modo editable si pyproject.toml / setup.py existe
            if os.path.exists(os.path.join(dir_temp, "pyproject.toml")) or os.path.exists(
                os.path.join(dir_temp, "setup.py")
            ):
                subprocess.run(
                    [python_bin, "-m", "pip", "install", "-q", "-e", "."],
                    capture_output=True,
                    text=True,
                )

        exito_prep = True
        datos = None
        inicio_pytest = None
        cache_dir = os.path.expanduser(args.cache_dir)
        try:
            if args.sin_cache:
                registrar_evento_cache(
                    cache_dir,
                    {
                        "tipo": "sin_cache",
                        "identificador": identificador,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                )
            else:
                datos = datos_cache_ci(dir_temp, python_bin)
                if datos:
                    cached = leer_cache(cache_dir, datos["clave"])
                    if cached and cached.get("resultado", "VERDE") == "VERDE":
                        arbol = cached.get("arbol") or datos["arbol"]
                        commit_origen = cached.get("commit_origen", "?")
                        resumen = cached.get("resumen", "")
                        duracion_orig = cached.get("duracion_original_s", 0)
                        tiempo_ahorrado = max(0, int(duracion_orig - (time.time() - tiempo_inicio)))
                        edad_min = 0
                        ts_str = cached.get("timestamp")
                        if ts_str:
                            try:
                                ts_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                                if ts_dt.tzinfo is None:
                                    ts_dt = ts_dt.replace(tzinfo=timezone.utc)
                                edad_min = max(0, int((datetime.now(timezone.utc) - ts_dt).total_seconds() // 60))
                            except Exception:
                                edad_min = 0
                        try:
                            registrar_evento_cache(
                                cache_dir,
                                {
                                    "tipo": "hit",
                                    "clave": datos["clave"],
                                    "arbol": arbol,
                                    "commit_origen": commit_origen,
                                    "identificador": identificador,
                                    "tiempo_ahorrado_estimado_s": tiempo_ahorrado,
                                    "timestamp": datetime.now(timezone.utc).isoformat(),
                                },
                            )
                        except Exception:
                            pass
                        print(
                            f"CI LOCAL: VERDE ({identificador}, caché árbol {arbol} commit origen {commit_origen} edad {edad_min} min, {resumen})"
                        )
                        sys.exit(0)
                    else:
                        registrar_evento_cache(
                            cache_dir,
                            {
                                "tipo": "miss",
                                "clave": datos["clave"],
                                "arbol": datos["arbol"],
                                "identificador": identificador,
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                            },
                        )
        except Exception:
            pass

        # 3. Ejecutar pytest
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CI_LOCAL"] = "1"

        cmd_pytest = [python_bin, "-m", "pytest", "-q"]
        try:
            inicio_pytest = time.time()
            res_pytest = subprocess.run(
                cmd_pytest,
                capture_output=True,
                text=True,
                timeout=args.timeout,
                env=env,
            )
        except subprocess.TimeoutExpired:
            duracion = int(time.time() - tiempo_inicio)
            print(f"CI LOCAL: ERROR timeout agotado ({duracion}s)")
            sys.exit(2)

        salida_pytest = res_pytest.stdout + "\n" + res_pytest.stderr
        lineas_salida = [
            l for l in salida_pytest.splitlines() if l.strip()
        ]
        ultimas_15 = lineas_salida[-15:]

        print("\n--- ÚLTIMAS LÍNEAS DE PYTEST ---")
        for linea in ultimas_15:
            print(linea)
        print("--------------------------------\n")

        duracion_total = int(time.time() - tiempo_inicio)

        if res_pytest.returncode == 0:
            if datos:
                try:
                    guardar_cache(
                        os.path.expanduser(args.cache_dir),
                        datos["clave"],
                        {
                            "resultado": "VERDE",
                            "clave": datos["clave"],
                            "arbol": datos["arbol"],
                            "commit_origen": datos["commit"],
                            "identificador": identificador,
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "duracion_original_s": int(time.time() - inicio_pytest) if inicio_pytest is not None else duracion_total,
                            "resumen": resumen_pytest(salida_pytest),
                        },
                    )
                except Exception:
                    pass
            print(f"CI LOCAL: VERDE ({identificador}, {duracion_total}s)")
            sys.exit(0)
        else:
            print(f"CI LOCAL: ROJO ({identificador}, {duracion_total}s)")
            sys.exit(1)

    except Exception as e:
        if not exito_prep:
            print(f"CI LOCAL: ERROR excepción en preparación: {e}", file=sys.stderr)
            sys.exit(2)
        else:
            print(f"CI LOCAL: ERROR inesperado: {e}", file=sys.stderr)
            sys.exit(2)

    finally:
        if args.conservar:
            print(f"CI LOCAL: Directorio temporal conservado en: {dir_temp}")
        else:
            try:
                shutil.rmtree(dir_temp)
            except Exception:
                pass


if __name__ == "__main__":
    main()
