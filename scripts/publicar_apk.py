#!/usr/bin/env python3
"""Publicación automatizada y verificada de la APK de Vault Mobile.

Fases disponibles (--fase):
  bump       Actualiza la versión en app.json, package.json y App.js (APP_VERSION).
  build      Compila la APK con EAS/Expo y guarda el artefacto local.
  verificar  Ejecuta scripts/verify_release.py sobre la APK y la versión previa.
  publicar   Prepara PR y release en GitHub y verifica el asset redescargado.
  limpiar    Borra APKs temporales sobrantes manteniendo las N más recientes.
  retencion  Conserva las 2 releases APK más recientes (última estable
             y anterior) y elimina las releases anteriores de GitHub
             (sin borrar los tags).
  todo       Ejecuta bump, build, verificar, publicar y limpiar en secuencia.

Controles obligatorios:
  --dry-run    Simula los pasos sin modificar archivos ni publicar nada.
  --confirmar  Obligatorio para ejecutar la fase publicar.
  Condición 3  Aprobación manual del PR antes de fusionar en main.

Ejemplo:
  python3 scripts/publicar_apk.py --fase todo --version 1.5.0 --local --dry-run
  # --local: eas build --local en mcserver (sin cuota EAS cloud); ver
  # docs/compilacion-local-apk.md. Es la vía por defecto desde 1.4.6.
  python3 scripts/publicar_apk.py --fase publicar --version 1.5.0 --confirmar
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_GITHUB = "hiteboar/vault_ingestor"

_RE_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z")
_RE_APP_VERSION = re.compile(r"(APP_VERSION\s*=\s*['\"])([^'\"]+)(['\"])")
_PATRONES_APK_TMP = ("vault-mobile-v*.apk", "asset-descargado*.apk")
_TAMANO_BLOQUE = 65536


HOSTS_DNS_BUILD = (
    "repo.maven.apache.org",
    "dl.google.com",
    "api.expo.dev",
)

_PATRONES_ERROR_RED_TRANSITORIO = (
    "eai_again",
    "temporary failure in name resolution",
    "getaddrinfo",
    "unknownhostexception",
    "name or service not known",
    "enotfound",
    "etimedout",
    "econnreset",
    "econnrefused",
    "ehostunreach",
    "sockettimeoutexception",
    "network is unreachable",
    "could not resolve host",
    "read timed out",
)

_BUILD_MAX_INTENTOS = 3
_BUILD_BACKOFF_BASE_S = 15
_BUILD_BACKOFF_MAX_S = 60


class ErrorPublicacion(Exception):
    """Error controlado durante el flujo de publicación de la APK."""


def validar_version(v: str) -> str:
    """Valida que la versión cumpla estrictamente el formato X.Y.Z."""
    if not isinstance(v, str) or not _RE_VERSION.match(v):
        raise ErrorPublicacion(f"Versión inválida (esperado X.Y.Z): {v!r}")
    return v


def comparar_version(a: str, b: str) -> int:
    """Compara dos versiones X.Y.Z y devuelve -1 si a<b, 0 si a==b o 1 si a>b."""
    ta = tuple(int(p) for p in validar_version(a).split("."))
    tb = tuple(int(p) for p in validar_version(b).split("."))
    if ta < tb:
        return -1
    if ta > tb:
        return 1
    return 0


def sha256_archivo(ruta: str | Path) -> str:
    """Calcula el hash SHA-256 hexadecimal de un archivo."""
    path = Path(ruta)
    if not path.is_file():
        raise ErrorPublicacion(f"No existe el archivo para SHA-256: {path}")
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            bloque = fh.read(_TAMANO_BLOQUE)
            if not bloque:
                break
            h.update(bloque)
    return h.hexdigest()


def _leer_json(ruta: Path) -> dict:
    if not ruta.is_file():
        raise ErrorPublicacion(f"Falta archivo requerido: {ruta}")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ErrorPublicacion(f"JSON inválido en {ruta}: {exc}") from exc
    if not isinstance(datos, dict):
        raise ErrorPublicacion(f"Se esperaba objeto JSON en {ruta}")
    return datos


def bump_archivos(
    repo: str | Path, version: str, dry_run: bool = False
) -> dict:
    """Actualiza app.json, package.json y APP_VERSION en App.js."""
    version = validar_version(version)
    repo_path = Path(repo)
    mobile_dir = repo_path / "vault_mobile"

    ruta_app_json = mobile_dir / "app.json"
    ruta_package_json = mobile_dir / "package.json"
    ruta_app_js = mobile_dir / "App.js"

    app_data = _leer_json(ruta_app_json)
    package_data = _leer_json(ruta_package_json)
    if not ruta_app_js.is_file():
        raise ErrorPublicacion(f"Falta archivo requerido: {ruta_app_js}")

    expo = app_data.get("expo")
    android = expo.get("android") if isinstance(expo, dict) else None
    if not isinstance(expo, dict) or not isinstance(android, dict):
        raise ErrorPublicacion("Falta sección expo/android en vault_mobile/app.json")

    version_actual_raw = expo.get("version")
    version_code_actual = android.get("versionCode")
    if version_actual_raw is None:
        raise ErrorPublicacion("Falta expo.version en vault_mobile/app.json")
    if isinstance(version_code_actual, bool) or not isinstance(version_code_actual, int):
        raise ErrorPublicacion(
            "Falta entero expo.android.versionCode en vault_mobile/app.json"
        )
    if "version" not in package_data:
        raise ErrorPublicacion("Falta clave version en vault_mobile/package.json")

    app_js_text = ruta_app_js.read_text(encoding="utf-8")
    if not _RE_APP_VERSION.search(app_js_text):
        raise ErrorPublicacion(
            "No se encontró ancla APP_VERSION en vault_mobile/App.js"
        )

    version_anterior = validar_version(version_actual_raw)
    cmp = comparar_version(version, version_anterior)
    if cmp < 0:
        raise ErrorPublicacion(
            f"La versión objetivo {version} es menor que la actual {version_anterior}"
        )

    version_code_nuevo = (
        version_code_actual + 1 if cmp > 0 else version_code_actual
    )

    expo["version"] = version
    android["versionCode"] = version_code_nuevo
    package_data["version"] = version
    nuevo_app_js, cambios = _RE_APP_VERSION.subn(
        lambda m: f"{m.group(1)}{version}{m.group(3)}", app_js_text, count=1
    )
    if cambios != 1:
        raise ErrorPublicacion(
            "No se pudo actualizar el ancla APP_VERSION en vault_mobile/App.js"
        )

    if not dry_run:
        ruta_app_json.write_text(
            json.dumps(app_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        ruta_package_json.write_text(
            json.dumps(package_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        ruta_app_js.write_text(nuevo_app_js, encoding="utf-8")

    return {
        "version_anterior": version_anterior,
        "version": version,
        "version_code_anterior": version_code_actual,
        "version_code": version_code_nuevo,
        "archivos": [
            "vault_mobile/app.json",
            "vault_mobile/package.json",
            "vault_mobile/App.js",
        ],
    }


def _formato_tamano(tamano: int | str) -> str:
    if isinstance(tamano, int) and not isinstance(tamano, bool):
        mib = tamano / (1024 * 1024)
        return f"{tamano} bytes ({mib:.2f} MiB)"
    return str(tamano)


def plantilla_pr(
    version: str, sha256: str, tamano: int | str, verificacion: object
) -> str:
    """Genera el cuerpo fijo en español para el Pull Request de la release."""
    validar_version(version)
    if isinstance(verificacion, dict):
        resumen_verif = "\n".join(
            f"- {clave}: {valor}" for clave, valor in verificacion.items()
        )
    else:
        resumen_verif = str(verificacion or "OK").strip()

    return (
        f"## Release Vault Mobile v{version}\n\n"
        f"- **Repositorio:** `{REPO_GITHUB}`\n"
        f"- **Versión:** `v{version}`\n"
        f"- **SHA-256:** `{sha256}`\n"
        f"- **Tamaño:** {_formato_tamano(tamano)}\n\n"
        f"### Resultado de verificación\n{resumen_verif}\n\n"
        "### Checklist obligatorio\n"
        "- [x] Firma, paquete y versión interna verificados (`verify_release.py`).\n"
        "- [x] Hash SHA-256 y tamaño del asset redescargado coinciden con la APK local.\n"
        "- [ ] Confirmar que es instalable encima de la versión anterior sin perder datos.\n"
        "- [ ] Aprobación manual del PR (condición 3) antes de fusionar en `main`.\n"
        "- [ ] Prueba real en Pixel completada.\n"
    )


def plantilla_release(version: str, sha256: str, tamano: int | str) -> str:
    """Genera el texto fijo en español para la GitHub Release de la APK."""
    validar_version(version)
    return (
        f"## Vault Mobile v{version}\n\n"
        f"- **Artefacto:** `vault-mobile-v{version}.apk`\n"
        f"- **SHA-256:** `{sha256}`\n"
        f"- **Tamaño:** {_formato_tamano(tamano)}\n\n"
        "### Verificaciones de publicación\n"
        "- Firma, paquete (`com.pccom.vaultingestor`) y versión interna validados.\n"
        "- Integridad y hash SHA-256 del asset redescargado comprobados.\n"
        "- Paquete compatible para instalarse encima de la versión anterior.\n"
        "- Sujeto a aprobación manual del PR (condición 3) y prueba en Pixel.\n"
    )


def apk_a_borrar(tmp_dir: str | Path, mantener: int) -> list[Path]:
    """Devuelve las APKs temporales sobrantes (manteniendo N más recientes) y todos los directorios temporales de build (`apk<digitos>` y `ci_local_vault_*`)."""
    if isinstance(mantener, bool) or not isinstance(mantener, int) or mantener < 0:
        raise ErrorPublicacion(
            f"mantener debe ser un entero >= 0, recibido: {mantener!r}"
        )
    base = Path(tmp_dir)
    if not base.is_dir():
        return []

    encontradas: dict[Path, float] = {}
    for patron in _PATRONES_APK_TMP:
        for ruta in base.glob(patron):
            if ruta.is_file():
                encontradas[ruta] = ruta.stat().st_mtime

    ordenadas = sorted(
        encontradas.keys(),
        key=lambda p: (encontradas[p], p.name),
        reverse=True,
    )

    dirs_tmp: dict[Path, float] = {}
    for ruta in base.iterdir():
        if ruta.is_dir() and not ruta.is_symlink() and (
            re.fullmatch(r"apk[0-9]+", ruta.name)
            or ruta.name.startswith("ci_local_vault_")
        ):
            dirs_tmp[ruta] = ruta.stat().st_mtime

    dirs_ordenados = sorted(
        dirs_tmp.keys(),
        key=lambda p: (dirs_tmp[p], p.name),
        reverse=True,
    )
    return ordenadas[mantener:] + dirs_ordenados


def descargar(
    url: str, destino: str | Path, token: str | None = None
) -> Path:
    """Descarga una URL a destino usando urllib sin exponer nunca el token."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise ErrorPublicacion(f"URL inválida para descarga: {url!r}")

    dest_path = Path(destino)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    parcial = dest_path.with_suffix(dest_path.suffix + ".part")

    headers = {"User-Agent": "vault-ingestor-publicar-apk"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            with parcial.open("wb") as salida:
                while True:
                    bloque = resp.read(_TAMANO_BLOQUE)
                    if not bloque:
                        break
                    salida.write(bloque)
        parcial.replace(dest_path)
    except urllib.error.HTTPError as exc:
        parcial.unlink(missing_ok=True)
        raise ErrorPublicacion(
            f"Error HTTP {exc.code} al descargar {url}"
        ) from None
    except (urllib.error.URLError, OSError) as exc:
        parcial.unlink(missing_ok=True)
        razon = getattr(exc, "reason", exc)
        raise ErrorPublicacion(
            f"Error de red al descargar {url}: {razon}"
        ) from None

    return dest_path


def _entorno() -> dict:
    env = dict(os.environ)
    home = Path.home()
    rutas = [
        str(p)
        for p in (home / "node94" / "bin", home / ".local" / "bin")
        if p.is_dir()
    ]
    # Herramientas locales de mcserver (instaladas en home, sin sudo):
    # JDK 17 en ~/android-tools/jdk17 y Android SDK en ~/android-sdk.
    java_home = home / "android-tools" / "jdk17"
    if "JAVA_HOME" not in env and (java_home / "bin" / "java").is_file():
        env["JAVA_HOME"] = str(java_home)
    android_home = home / "android-sdk"
    if "ANDROID_HOME" not in env and android_home.is_dir():
        env["ANDROID_HOME"] = str(android_home)
        env.setdefault("ANDROID_SDK_ROOT", str(android_home))
    for extra in (
        Path(env["JAVA_HOME"]) / "bin" if env.get("JAVA_HOME") else None,
        Path(env["ANDROID_HOME"]) / "cmdline-tools" / "latest" / "bin"
        if env.get("ANDROID_HOME") else None,
        Path(env["ANDROID_HOME"]) / "platform-tools"
        if env.get("ANDROID_HOME") else None,
    ):
        if extra is not None and extra.is_dir():
            rutas.append(str(extra))
    if rutas:
        actuales = [r for r in env.get("PATH", "").split(os.pathsep) if r]
        nuevas = [r for r in rutas if r not in actuales]
        if nuevas:
            env["PATH"] = os.pathsep.join(nuevas + actuales)
    return env


def comando_build(destino, local=False):
    """Comando EAS: local en mcserver (defecto) o cloud (reserva)."""
    if local:
        return [
            "eas", "build", "--local", "-p", "android",
            "--profile", "preview", "--non-interactive",
            "--output", str(destino),
        ]
    return [
        "eas", "build", "-p", "android", "-e", "preview",
        "--non-interactive", "--json",
    ]


def _buscar_url_apk(obj):
    if isinstance(obj, str):
        m = re.search(r"https://[^\s\"'<>]+\.apk(?=$|[\s\"'<>])", obj)
        return m.group(0) if m else None
    if isinstance(obj, dict):
        build_url = obj.get("buildUrl")
        if isinstance(build_url, str) and build_url.startswith("https://"):
            return build_url
        for valor in obj.values():
            encontrada = _buscar_url_apk(valor)
            if encontrada:
                return encontrada
    elif isinstance(obj, list):
        for item in obj:
            encontrada = _buscar_url_apk(item)
            if encontrada:
                return encontrada
    return None


def verificar_dns_hosts(
    hosts: tuple[str, ...] | list[str] = HOSTS_DNS_BUILD,
    intentos: int = 3,
    backoff_base_s: float = 2,
    backoff_max_s: float = 10,
) -> None:
    """Verifica la resolución DNS de los hosts de build reintentando solo los fallidos."""
    pendientes = list(hosts)
    if not pendientes:
        return
    total_intentos = max(1, int(intentos))
    errores: dict[str, str] = {}

    for intento in range(1, total_intentos + 1):
        fallidos: list[str] = []
        for host in pendientes:
            try:
                socket.getaddrinfo(host, 443)
            except OSError as exc:
                fallidos.append(host)
                errores[host] = str(exc)
        if not fallidos:
            return
        pendientes = fallidos
        if intento < total_intentos:
            espera = min(backoff_max_s, backoff_base_s * (2 ** (intento - 1)))
            print(
                f"[dns] Intento {intento}/{total_intentos} fallido para "
                f"{', '.join(fallidos)}; reintentando en {espera}s...",
                file=sys.stderr,
            )
            time.sleep(espera)

    detalle = "; ".join(f"{h}: {errores[h]}" for h in pendientes)
    raise ErrorPublicacion(
        f"Resolución DNS fallida tras {total_intentos} intentos para hosts "
        f"({', '.join(pendientes)}): {detalle}"
    )


def es_error_red_transitorio(salida: str | None) -> bool:
    """Devuelve True si la salida contiene indicios de un fallo transitorio de red/DNS."""
    if not salida:
        return False
    texto = str(salida).lower()
    return any(patron in texto for patron in _PATRONES_ERROR_RED_TRANSITORIO)


def fase_build(repo, version, tmp_dir, dry_run, local=False) -> Path:
    repo = Path(repo)
    tmp_dir = Path(tmp_dir)
    destino = tmp_dir / f"vault-mobile-v{version}.apk"
    cmd = comando_build(destino, local=local)
    if dry_run:
        print(f"[dry-run] (cd {repo / 'vault_mobile'}) {' '.join(cmd)} -> {destino}")
        return destino
    env = _entorno()
    if local and not (
        env.get("JAVA_HOME") and env.get("ANDROID_HOME")
    ):
        raise ErrorPublicacion(
            "Build local: falta JDK 17 (~/android-tools/jdk17) o Android "
            "SDK (~/android-sdk); ver docs/compilacion-local-apk.md"
        )
    tmp_dir.mkdir(parents=True, exist_ok=True)

    verificar_dns_hosts()

    max_intentos = _BUILD_MAX_INTENTOS
    res = None
    for intento in range(1, max_intentos + 1):
        try:
            res = subprocess.run(
                cmd,
                cwd=str(repo / "vault_mobile"),
                env=env,
                capture_output=not local,
                text=True,
            )
        except OSError as exc:
            raise ErrorPublicacion(f"No se pudo ejecutar eas build: {exc}") from None

        if res.returncode == 0:
            break

        salida_completa = "\n".join(p for p in (res.stderr or "", res.stdout or "") if p)
        lineas = [l for l in salida_completa.splitlines() if l.strip()]
        cola = "\n".join(lineas[-10:])

        if es_error_red_transitorio(salida_completa) and intento < max_intentos:
            espera = min(
                _BUILD_BACKOFF_MAX_S,
                _BUILD_BACKOFF_BASE_S * (2 ** (intento - 1)),
            )
            print(
                f"[build] Error de red transitorio en eas build "
                f"(intento {intento}/{max_intentos}, rc={res.returncode}); "
                f"reintentando en {espera}s...",
                file=sys.stderr,
            )
            time.sleep(espera)
            continue

        raise ErrorPublicacion(
            f"eas build falló tras {intento}/{max_intentos} intentos "
            f"(rc={res.returncode}):\n{cola}"
        )

    if local:
        if not destino.is_file() or destino.stat().st_size == 0:
            raise ErrorPublicacion(
                f"eas build --local no generó la APK esperada: {destino}"
            )
        return destino
    try:
        datos = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise ErrorPublicacion(f"Salida de eas build no es JSON válido: {exc}") from None
    url = _buscar_url_apk(datos)
    if not url:
        raise ErrorPublicacion("No se encontró URL de APK en la salida de eas build")
    descargar(url, destino)
    return destino


def _github_api(metodo, ruta, token, datos=None, content_type="application/json") -> dict:
    url = ruta if ruta.startswith("https://") else f"https://api.github.com/{ruta.lstrip('/')}"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if datos is not None:
        if isinstance(datos, (bytes, bytearray)):
            body = bytes(datos)
        else:
            body = json.dumps(datos).encode("utf-8")
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            crudo = resp.read().decode("utf-8", "replace").strip()
            return json.loads(crudo) if crudo else {}
    except urllib.error.HTTPError as exc:
        cuerpo = exc.read().decode("utf-8", "replace")[:400]
        if token:
            cuerpo = cuerpo.replace(token, "***")
        err = ErrorPublicacion(f"GitHub API {metodo} {url} -> HTTP {exc.code}: {cuerpo}")
        err.status = exc.code
        raise err from None
    except urllib.error.URLError as exc:
        msg = str(exc.reason)
        if token:
            msg = msg.replace(token, "***")
        raise ErrorPublicacion(f"Error de red GitHub API {metodo} {url}: {msg}") from None


def _descargar_prev_apk(version, tmp_dir, token):
    releases = _github_api("GET", f"/repos/{REPO_GITHUB}/releases?per_page=20", token)
    if not isinstance(releases, list):
        return None
    tag_actual = f"v{version}"
    for rel in releases:
        if not isinstance(rel, dict) or rel.get("tag_name") == tag_actual:
            continue
        for asset in rel.get("assets") or []:
            nombre = asset.get("name", "")
            url = asset.get("browser_download_url")
            if nombre.startswith("vault-mobile-") and nombre.endswith(".apk") and url:
                destino = Path(tmp_dir) / nombre
                descargar(url, destino, token=token)
                return destino
    return None


def fase_verificar(
    repo,
    version,
    apk,
    prev_apk,
    tmp_dir,
    expected_version_code=None,
    uploaded_apk=None,
) -> str:
    repo = Path(repo)
    if prev_apk is None:
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            prev_apk = _descargar_prev_apk(version, tmp_dir, token)
    cmd = [
        sys.executable,
        str(repo / "scripts" / "verify_release.py"),
        "--apk", str(apk),
        "--tag", f"v{version}",
    ]
    if prev_apk is not None:
        cmd += ["--prev-apk", str(prev_apk)]
    if expected_version_code is not None:
        cmd += ["--expected-version-code", str(expected_version_code)]
    if uploaded_apk is not None:
        cmd += ["--uploaded-apk", str(uploaded_apk)]
    res = subprocess.run(cmd, cwd=str(repo), capture_output=True, text=True)
    if res.returncode != 0:
        salida = "\n".join(p for p in (res.stdout.strip(), res.stderr.strip()) if p)
        raise ErrorPublicacion(f"verify_release.py falló (rc={res.returncode}):\n{salida}")
    return res.stdout.strip() or "OK"


def _llamar_plantilla(fn, valores, orden):
    code = getattr(fn, "__code__", None)
    if code is not None:
        nombres = code.co_varnames[:code.co_argcount]
        if nombres and all(n in valores for n in nombres):
            return fn(**{n: valores[n] for n in nombres})
    return fn(*(valores[k] for k in orden))


def _git(repo, *args, check=True):
    """Ejecuta git en repo; usa GITHUB_TOKEN vía credential.helper en push/fetch/pull."""
    token = os.environ.get("GITHUB_TOKEN")
    if args and args[0] in ("push", "fetch", "pull") and token:
        cmd = [
            "git",
            "-c",
            "credential.helper=!f() { echo username=x-access-token; echo password=$GITHUB_TOKEN; }; f",
            *args,
        ]
    else:
        cmd = ["git", *args]
    res = subprocess.run(
        cmd, cwd=str(repo), env=_entorno(), capture_output=True, text=True
    )
    if check and res.returncode != 0:
        detalle = (res.stderr or res.stdout or "").strip()
        if token:
            detalle = detalle.replace(token, "***")
        raise ErrorPublicacion(f"git {' '.join(args)} falló: {detalle}")
    return res


def fase_publicar(
    repo, version, apk, tmp_dir, tarea_id, confirmar, dry_run, verificacion="OK"
) -> dict:
    repo = Path(repo)
    apk = Path(apk)
    tmp_dir = Path(tmp_dir)
    tag = f"v{version}"
    nombre_asset = f"vault-mobile-v{version}.apk"
    rama = f"tarea/{tarea_id}-publicar-apk-{version.replace('.', '-')}"

    if apk.is_file():
        sha256 = sha256_archivo(apk)
        tamano = apk.stat().st_size
    elif dry_run or not confirmar:
        sha256, tamano = "", 0
    else:
        raise ErrorPublicacion(f"APK no encontrada para publicar: {apk}")

    if dry_run or not confirmar:
        print(
            f"[simulación] Publicaría en {REPO_GITHUB}: release {tag}, "
            f"asset {nombre_asset}, rama {rama}, PR {rama} -> main (sin fusionar)"
        )
        return {
            "version": version,
            "sha256": sha256,
            "tamano": tamano,
            "publicado": False,
        }

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise ErrorPublicacion("Falta la variable de entorno GITHUB_TOKEN")
    if tarea_id is None:
        raise ErrorPublicacion("Se requiere --tarea-id para publicar")

    bump_archivos(repo, version, False)

    valores = {
        "version": version,
        "tag": tag,
        "sha256": sha256,
        "tamano": tamano,
        "tamano_bytes": tamano,
        "tarea_id": tarea_id,
        "verificacion": verificacion,
        "rama": rama,
        "apk": nombre_asset,
        "release_url": "",
    }
    body_release = _llamar_plantilla(
        plantilla_release, valores, ("version", "sha256", "tamano", "verificacion")
    )
    try:
        release = _github_api(
            "POST",
            f"/repos/{REPO_GITHUB}/releases",
            token,
            datos={"tag_name": tag, "name": f"Vault Mobile {tag}", "body": body_release},
        )
    except ErrorPublicacion as exc:
        if getattr(exc, "status", None) != 422 and "HTTP 422" not in str(exc):
            raise
        release = _github_api("GET", f"/repos/{REPO_GITHUB}/releases/tags/{tag}", token)

    asset_url = None
    for asset in release.get("assets") or []:
        if asset.get("name") == nombre_asset:
            asset_url = asset.get("browser_download_url")
            break
    if not asset_url:
        upload_base = re.sub(r"\{[^}]*\}$", "", release.get("upload_url", ""))
        if not upload_base:
            raise ErrorPublicacion("La release no devolvió upload_url")
        subido = _github_api(
            "POST",
            f"{upload_base}?name={nombre_asset}",
            token,
            datos=apk.read_bytes(),
            content_type="application/vnd.android.package-archive",
        )
        asset_url = subido.get("browser_download_url")
    if not asset_url:
        raise ErrorPublicacion("El asset no devolvió browser_download_url")

    descargado = tmp_dir / f"asset-descargado-v{version}.apk"
    descargar(asset_url, descargado, token=token)
    verificacion = fase_verificar(
        repo, version, apk, None, tmp_dir, uploaded_apk=descargado
    )

    if _git(repo, "checkout", "-b", rama, check=False).returncode != 0:
        _git(repo, "checkout", rama)
    _git(
        repo, "add",
        "vault_mobile/app.json",
        "vault_mobile/package.json",
        "vault_mobile/App.js",
    )
    if _git(repo, "diff", "--cached", "--quiet", check=False).returncode != 0:
        _git(repo, "commit", "-m", f"Tarea {tarea_id}: bump version {version}")
    _git(repo, "push", "-u", "origin", rama)

    release_url = release.get("html_url", "")
    valores["verificacion"] = verificacion
    valores["release_url"] = release_url
    body_pr = _llamar_plantilla(
        plantilla_pr,
        valores,
        ("version", "tarea_id", "sha256", "tamano", "release_url", "verificacion"),
    )
    try:
        pr = _github_api(
            "POST",
            f"/repos/{REPO_GITHUB}/pulls",
            token,
            datos={
                "title": f"Tarea {tarea_id}: publicar APK {tag}",
                "head": rama,
                "base": "main",
                "body": body_pr,
            },
        )
    except ErrorPublicacion as exc:
        if getattr(exc, "status", None) != 422 and "HTTP 422" not in str(exc):
            raise
        owner = REPO_GITHUB.split("/")[0]
        prs = _github_api(
            "GET",
            f"/repos/{REPO_GITHUB}/pulls?state=open&head={owner}:{rama}",
            token,
        )
        if not isinstance(prs, list) or not prs:
            raise ErrorPublicacion(f"No se encontró PR abierto para la rama {rama}") from None
        pr = prs[0]

    return {
        "version": version,
        "sha256": sha256,
        "tamano": tamano,
        "publicado": True,
        "release_url": release_url,
        "pr_url": pr.get("html_url", ""),
    }


def releases_a_eliminar(releases, conservar=2):
    """Releases APK a eliminar: todas salvo las `conservar` más recientes.

    Orden por versión semver del tag (vX.Y.Z), no por fecha. Solo se
    consideran releases con asset vault-mobile-*.apk.
    """
    candidatas = []
    for rel in releases or []:
        if not isinstance(rel, dict):
            continue
        tag = str(rel.get("tag_name") or "")
        m = re.match(r"^v(\d+\.\d+\.\d+)$", tag)
        if not m:
            continue
        if not any(
            str(a.get("name", "")).startswith("vault-mobile-")
            and str(a.get("name", "")).endswith(".apk")
            for a in (rel.get("assets") or [])
            if isinstance(a, dict)
        ):
            continue
        candidatas.append((tuple(int(x) for x in m.group(1).split(".")), rel))
    candidatas.sort(key=lambda par: par[0], reverse=True)
    return [rel for _v, rel in candidatas[max(conservar, 0):]]


def fase_retencion(confirmar, dry_run, conservar=2):
    """Elimina releases APK antiguas conservando las `conservar` últimas.

    Borra solo la release (y su asset) vía API; el tag git se conserva.
    Sin --confirmar o con --dry-run solo lista lo que se eliminaría.
    """
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        if dry_run:
            return {"eliminadas": [], "a_eliminar": [], "conservar": conservar}
        raise ErrorPublicacion("Falta la variable de entorno GITHUB_TOKEN")
    releases = _github_api(
        "GET", f"/repos/{REPO_GITHUB}/releases?per_page=100", token
    )
    eliminar = releases_a_eliminar(releases, conservar=conservar)
    tags = [rel.get("tag_name") for rel in eliminar]
    if dry_run or not confirmar:
        print(f"[simulación] Retención: se eliminarían {tags} "
              f"(conservando las {conservar} más recientes, tags intactos)")
        return {"eliminadas": [], "a_eliminar": tags, "conservar": conservar}
    eliminadas = []
    for rel in eliminar:
        _github_api(
            "DELETE", f"/repos/{REPO_GITHUB}/releases/{rel['id']}", token
        )
        eliminadas.append(rel.get("tag_name"))
    return {"eliminadas": eliminadas, "a_eliminar": tags, "conservar": conservar}


def fase_limpiar(tmp_dir, mantener, dry_run) -> list:
    """Borra APKs temporales sobrantes (unlink) y directorios temporales de build (shutil.rmtree)."""
    objetivos = apk_a_borrar(tmp_dir, mantener)
    rutas = []
    for ruta in objetivos:
        p = Path(ruta)
        rutas.append(str(p))
        if not dry_run and (p.exists() or p.is_symlink()):
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()
    return rutas


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Publicación de APK de Vault Mobile")
    parser.add_argument("--version", help="Versión semver X.Y.Z")
    parser.add_argument(
        "--fase",
        choices=("bump", "build", "verificar", "publicar", "limpiar", "retencion", "todo"),
        default="todo",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--confirmar", action="store_true")
    parser.add_argument(
        "--local", action="store_true",
        help="Compilar en mcserver con eas build --local (sin cuota "
             "EAS cloud; firma remota EAS). Vía por defecto.",
    )
    parser.add_argument("--repo-dir", default=".")
    parser.add_argument("--apk")
    parser.add_argument("--prev-apk")
    parser.add_argument("--tarea-id", type=int)
    parser.add_argument("--mantener-apk", type=int, default=2)
    parser.add_argument("--tmp-dir", default="/tmp")
    parser.add_argument("--expected-version-code", type=int)
    args = parser.parse_args(argv)

    try:
        version = None
        if args.fase not in ("limpiar", "retencion"):
            if not args.version:
                raise ErrorPublicacion("--version es obligatorio salvo en fase limpiar")
            version = validar_version(args.version)
        if args.fase in ("publicar", "todo") and args.confirmar and args.tarea_id is None:
            raise ErrorPublicacion("--tarea-id es obligatorio para publicar/todo con --confirmar")

        repo = Path(args.repo_dir).resolve()
        tmp_dir = Path(args.tmp_dir)
        apk = Path(args.apk) if args.apk else (tmp_dir / f"vault-mobile-v{version}.apk" if version else None)
        resumen = {"fase": args.fase, "dry_run": args.dry_run}

        if args.fase == "bump":
            resumen["bump"] = bump_archivos(repo, version, args.dry_run)
        elif args.fase == "build":
            resumen["build"] = str(fase_build(repo, version, tmp_dir, args.dry_run, local=args.local))
        elif args.fase == "verificar":
            resumen["verificar"] = fase_verificar(
                repo, version, apk, args.prev_apk, tmp_dir,
                expected_version_code=args.expected_version_code,
            )
        elif args.fase == "publicar":
            resumen["publicar"] = fase_publicar(
                repo, version, apk, tmp_dir, args.tarea_id, args.confirmar, args.dry_run
            )
        elif args.fase == "retencion":
            resumen["retencion"] = fase_retencion(
                args.confirmar, args.dry_run
            )
        elif args.fase == "limpiar":
            resumen["limpiar"] = fase_limpiar(tmp_dir, args.mantener_apk, args.dry_run)
        elif args.fase == "todo":
            resumen["bump"] = bump_archivos(repo, version, args.dry_run)
            apk = fase_build(repo, version, tmp_dir, args.dry_run, local=args.local)
            resumen["build"] = str(apk)
            if args.dry_run and not apk.is_file():
                verif = "dry-run"
            else:
                verif = fase_verificar(
                    repo, version, apk, args.prev_apk, tmp_dir,
                    expected_version_code=args.expected_version_code,
                )
            resumen["verificar"] = verif
            resumen["publicar"] = fase_publicar(
                repo, version, apk, tmp_dir, args.tarea_id,
                args.confirmar, args.dry_run, verificacion=verif,
            )
            resumen["retencion"] = fase_retencion(
                args.confirmar, args.dry_run
            )
            resumen["limpiar"] = fase_limpiar(tmp_dir, args.mantener_apk, args.dry_run)

        print(json.dumps(resumen, ensure_ascii=False, indent=2, default=str))
        return 0
    except ErrorPublicacion as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
