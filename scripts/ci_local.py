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
import os
import shutil
import subprocess
import sys
import tempfile
import time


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

        # 3. Ejecutar pytest
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["CI_LOCAL"] = "1"

        cmd_pytest = [python_bin, "-m", "pytest", "-q"]
        try:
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
