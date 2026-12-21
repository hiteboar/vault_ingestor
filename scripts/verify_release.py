#!/usr/bin/env python3
"""Comprobaciones automáticas antes de dar por buena una release de APK.

Tarea 50. Nació de dos fallos seguidos de la APK 1.0.4: el asset de la
release quedó truncado al subirse (Android rechazaba instalarlo) y la
constante de versión del auto-actualizador no coincidía con la release
(la app volvía a ofrecer la misma actualización en bucle).

Sin dependencias nuevas y sin herramientas de Android (en mcserver no
hay aapt/apksigner/keytool): el manifiesto binario (AXML) y el bloque
de firma de la APK (esquemas v2/v3) se leen en Python puro.

Verifica, antes de anunciar una release:
  1. Consistencia de versiones en el repo: app.json, package.json y la
     constante APP_VERSION que usa el auto-actualizador en App.js.
  2. Integridad de la APK: estructura ZIP completa (sin truncar) y,
     si se aporta el asset ya subido/descargado, tamaño y sha256
     idénticos a los del archivo local.
  3. versionName/versionCode y paquete dentro de la APK iguales a
     app.json y a la etiqueta de la release.
  4. Mismo certificado de firma que la APK de la versión anterior.

Uso típico al publicar (desde la raíz del repo):
    python3 scripts/verify_release.py --apk vault-mobile-v1.0.5.apk \
        --tag v1.0.5 --prev-apk vault-mobile-v1.0.4.apk
    # tras subir el asset, redescargarlo y comprobar que es el mismo:
    python3 scripts/verify_release.py --apk vault-mobile-v1.0.5.apk \
        --tag v1.0.5 --prev-apk vault-mobile-v1.0.4.apk \
        --uploaded-apk /tmp/asset-descargado.apk

Nota versionCode: con eas.json appVersionSource=remote, EAS puede
poner en el manifiesto un versionCode distinto del de app.json. En
ese caso hay que pasar explícitamente --expected-version-code con el
valor que debe llevar el manifiesto; sin ese argumento, cualquier
diferencia con app.json hace fallar la comprobación a propósito,
para que la divergencia sea una decisión consciente y no un despiste.

Código de salida: 0 si todo pasa, 1 si alguna comprobación falla.
"""
import argparse
import hashlib
import json
import pathlib
import re
import struct
import sys
import zipfile

# IDs de atributo Android (android.R.attr) en el manifiesto binario.
ATTR_VERSION_CODE = 0x0101021B
ATTR_VERSION_NAME = 0x0101021C

# IDs de bloque en el APK Signing Block.
SIG_BLOCK_V2 = 0x7109871A
SIG_BLOCK_V3 = 0xF05368C0
SIG_BLOCK_V3_1 = 0x1B93AD61
SIG_BLOCK_MAGIC = b"APK Sig Block 42"


class ErrorVerificacion(Exception):
    """Una comprobación de publicación ha fallado."""


# ---------------------------------------------------------------- repo

def leer_metadatos_repo(project_dir):
    """Versiones declaradas en app.json, package.json y App.js."""
    project_dir = pathlib.Path(project_dir)
    app_json = json.loads(
        (project_dir / "vault_mobile" / "app.json").read_text(encoding="utf-8")
    )
    expo = app_json.get("expo", {})
    android = expo.get("android", {})
    package_json = json.loads(
        (project_dir / "vault_mobile" / "package.json").read_text(encoding="utf-8")
    )
    app_js = (project_dir / "vault_mobile" / "App.js").read_text(encoding="utf-8")
    m = re.search(r"APP_VERSION\s*=\s*['\"]([^'\"]+)['\"]", app_js)
    return {
        "app_json_version": expo.get("version"),
        "app_json_version_code": android.get("versionCode"),
        "paquete": android.get("package"),
        "package_json_version": package_json.get("version"),
        "app_version_constante": m.group(1) if m else None,
    }


def verificar_metadatos(meta):
    """Devuelve la lista de errores de consistencia (vacía si todo ok)."""
    errores = []
    version = meta["app_json_version"]
    if not version:
        errores.append("app.json no declara expo.version")
        return errores
    if meta["package_json_version"] != version:
        errores.append(
            "package.json version=%r != app.json version=%r"
            % (meta["package_json_version"], version)
        )
    if meta["app_version_constante"] is None:
        errores.append("no se encontró APP_VERSION en vault_mobile/App.js")
    elif meta["app_version_constante"] != version:
        errores.append(
            "APP_VERSION en App.js=%r != app.json version=%r "
            "(el auto-actualizador ofrecería la actualización en bucle)"
            % (meta["app_version_constante"], version)
        )
    return errores


# ------------------------------------------------- manifiesto binario

def _leer_pool_strings(datos, inicio, header_size, size):
    """Lee el string pool (UTF-8 o UTF-16) de un chunk AXML."""
    (string_count, _style_count, flags, strings_start, _styles_start) = (
        struct.unpack_from("<IIIII", datos, inicio + 8)
    )
    es_utf8 = bool(flags & 0x100)
    offsets = [
        struct.unpack_from("<I", datos, inicio + header_size + 4 * i)[0]
        for i in range(string_count)
    ]
    base = inicio + strings_start
    strings = []
    for off in offsets:
        pos = base + off
        if es_utf8:
            # Longitud en caracteres y en bytes, cada una en 1-2 bytes.
            for _ in range(2):
                b = datos[pos]
                pos += 1
                if b & 0x80:
                    pos += 1
            fin = datos.index(b"\x00", pos)
            strings.append(datos[pos:fin].decode("utf-8", "replace"))
        else:
            (n,) = struct.unpack_from("<H", datos, pos)
            pos += 2
            if n & 0x8000:
                (n2,) = struct.unpack_from("<H", datos, pos)
                pos += 2
                n = ((n & 0x7FFF) << 16) | n2
            strings.append(
                datos[pos:pos + 2 * n].decode("utf-16-le", "replace")
            )
    return strings


def parsear_manifiesto_binario(datos):
    """Extrae package/versionCode/versionName de un AndroidManifest AXML."""
    if len(datos) < 8:
        raise ErrorVerificacion("AndroidManifest.xml demasiado corto")
    magic, _tam = struct.unpack_from("<II", datos, 0)
    if magic != 0x00080003:
        raise ErrorVerificacion(
            "AndroidManifest.xml no es AXML binario (magic %#x)" % magic
        )
    strings = []
    resource_ids = []
    pos = 8
    resultado = {}
    while pos + 8 <= len(datos):
        tipo, header_size, size = struct.unpack_from("<HHI", datos, pos)
        if size < 8 or pos + size > len(datos):
            break
        if tipo == 0x0001:  # string pool
            strings = _leer_pool_strings(datos, pos, header_size, size)
        elif tipo == 0x0180:  # resource map
            n = (size - header_size) // 4
            resource_ids = list(
                struct.unpack_from("<%dI" % n, datos, pos + header_size)
            )
        elif tipo == 0x0102:  # start element
            # ResXMLTree_node (16) + ResXMLTree_attrExt
            (_linea, _comentario, _ns, nombre_idx) = struct.unpack_from(
                "<IIII", datos, pos + 8
            )
            nombre = strings[nombre_idx] if nombre_idx < len(strings) else ""
            if nombre == "manifest":
                attr_ext = pos + 16
                (_ans, _anombre, attr_start, attr_size, attr_count) = (
                    struct.unpack_from("<IIHHH", datos, attr_ext)
                )
                for i in range(attr_count):
                    a = attr_ext + attr_start + i * attr_size
                    (_ns_a, nombre_a, raw_value) = struct.unpack_from(
                        "<III", datos, a
                    )
                    (_vsize, _res0, data_type, data) = struct.unpack_from(
                        "<HBBI", datos, a + 12
                    )
                    nombre_attr = (
                        strings[nombre_a] if nombre_a < len(strings) else ""
                    )
                    res_id = (
                        resource_ids[nombre_a]
                        if nombre_a < len(resource_ids)
                        else None
                    )
                    if nombre_attr == "package" or (
                        res_id is None and nombre_attr == "package"
                    ):
                        if raw_value != 0xFFFFFFFF and raw_value < len(strings):
                            resultado["paquete"] = strings[raw_value]
                    elif res_id == ATTR_VERSION_CODE or (
                        nombre_attr == "versionCode"
                    ):
                        resultado["version_code"] = data
                    elif res_id == ATTR_VERSION_NAME or (
                        nombre_attr == "versionName"
                    ):
                        if raw_value != 0xFFFFFFFF and raw_value < len(strings):
                            resultado["version_name"] = strings[raw_value]
                        elif data_type == 0x03 and data < len(strings):
                            resultado["version_name"] = strings[data]
                return resultado
        pos += size
    raise ErrorVerificacion("no se encontró el elemento <manifest> en la APK")


# ------------------------------------------------------- firma (v2/v3)

def _secuencia_lp(datos, pos):
    """Lee una secuencia de elementos con prefijo de longitud u32."""
    elementos = []
    fin = len(datos)
    while pos < fin:
        if pos + 4 > fin:
            raise ErrorVerificacion("secuencia de firma truncada")
        (n,) = struct.unpack_from("<I", datos, pos)
        pos += 4
        if pos + n > fin:
            raise ErrorVerificacion("elemento de firma truncado")
        elementos.append(datos[pos:pos + n])
        pos += n
    return elementos


def _certificados_de_bloque(block_id, valor):
    """Huellas sha256 de los certificados de un bloque v2/v3/v3.1.

    El valor del bloque es una secuencia con prefijo de longitud de
    firmantes con prefijo de longitud (verificado contra las APK
    reales 1.0.4 y 1.0.5 de EAS: sin desenvolver esa secuencia, el
    primer "firmante" es en realidad todo el bloque y lo que se
    leía como certificado eran las firmas, distintas en cada
    compilación aunque el certificado sea el mismo).
    """
    huellas = set()
    if len(valor) >= 4:
        (n_secuencia,) = struct.unpack_from("<I", valor, 0)
        if n_secuencia == len(valor) - 4:
            valor = valor[4:]
    for firmante in _secuencia_lp(valor, 0):
        # firmante: signed_data(lp) [+ min/max SDK en v3] + firmas + clave
        if len(firmante) < 4:
            continue
        (n_signed,) = struct.unpack_from("<I", firmante, 0)
        signed_data = firmante[4:4 + n_signed]
        # signed_data: digests(lp-seq) + certificados(lp-seq) + atributos
        partes = []
        pos = 0
        for _ in range(2):
            if pos + 4 > len(signed_data):
                break
            (n,) = struct.unpack_from("<I", signed_data, pos)
            pos += 4
            partes.append(signed_data[pos:pos + n])
            pos += n
        if len(partes) < 2:
            continue
        for cert in _secuencia_lp(partes[1], 0):
            huellas.add(hashlib.sha256(cert).hexdigest())
    return huellas


def certificados_firma(apk_path):
    """Huellas sha256 de los certificados que firman la APK.

    Lee el APK Signing Block (v2/v3) en Python puro; si no existe,
    cae a los bloques META-INF/*.RSA|DSA|EC de la firma v1.
    """
    datos = pathlib.Path(apk_path).read_bytes()
    # Localizar el End Of Central Directory del ZIP.
    eocd = -1
    inicio_busqueda = max(0, len(datos) - (65536 + 22))
    for i in range(len(datos) - 22, inicio_busqueda - 1, -1):
        if datos[i:i + 4] == b"PK\x05\x06":
            (comentario,) = struct.unpack_from("<H", datos, i + 20)
            if i + 22 + comentario == len(datos):
                eocd = i
                break
    if eocd < 0:
        raise ErrorVerificacion(
            "APK sin directorio central ZIP (¿archivo truncado?)"
        )
    (cd_offset,) = struct.unpack_from("<I", datos, eocd + 16)
    huellas = set()
    if cd_offset >= 24 and datos[cd_offset - 16:cd_offset] == SIG_BLOCK_MAGIC:
        (block_size,) = struct.unpack_from("<Q", datos, cd_offset - 24)
        block_start = cd_offset - (block_size + 8)
        if block_start >= 0:
            (size_inicial,) = struct.unpack_from("<Q", datos, block_start)
            if size_inicial == block_size:
                pos = block_start + 8
                fin = cd_offset - 24
                while pos + 12 <= fin:
                    (pair_len,) = struct.unpack_from("<Q", datos, pos)
                    (pair_id,) = struct.unpack_from("<I", datos, pos + 8)
                    valor = datos[pos + 12:pos + 8 + pair_len]
                    if pair_id in (SIG_BLOCK_V2, SIG_BLOCK_V3, SIG_BLOCK_V3_1):
                        huellas |= _certificados_de_bloque(pair_id, valor)
                    pos += 8 + pair_len
    if huellas:
        return huellas
    # Firma v1 (JAR): huella del bloque PKCS#7, comparable entre versiones.
    with zipfile.ZipFile(apk_path) as z:
        for nombre in z.namelist():
            if re.match(r"META-INF/[^/]+\.(RSA|DSA|EC)$", nombre):
                huellas.add(hashlib.sha256(z.read(nombre)).hexdigest())
    if not huellas:
        raise ErrorVerificacion("no se encontró certificado de firma en la APK")
    return huellas


# ----------------------------------------------------------------- APK

def sha256_archivo(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for trozo in iter(lambda: f.read(1024 * 1024), b""):
            h.update(trozo)
    return h.hexdigest()


def verificar_integridad_zip(apk_path):
    """La APK debe ser un ZIP completo: ni truncada ni corrupta."""
    apk_path = pathlib.Path(apk_path)
    if not apk_path.is_file() or apk_path.stat().st_size == 0:
        raise ErrorVerificacion("APK no existe o está vacía: %s" % apk_path)
    if not zipfile.is_zipfile(apk_path):
        raise ErrorVerificacion(
            "APK no es un ZIP válido (¿truncada al subirse?): %s" % apk_path
        )
    with zipfile.ZipFile(apk_path) as z:
        malo = z.testzip()
        if malo is not None:
            raise ErrorVerificacion("entrada corrupta en la APK: %s" % malo)
        if "AndroidManifest.xml" not in z.namelist():
            raise ErrorVerificacion("la APK no contiene AndroidManifest.xml")


def info_apk(apk_path):
    verificar_integridad_zip(apk_path)
    with zipfile.ZipFile(apk_path) as z:
        manifiesto = parsear_manifiesto_binario(z.read("AndroidManifest.xml"))
    return {
        "paquete": manifiesto.get("paquete"),
        "version_name": manifiesto.get("version_name"),
        "version_code": manifiesto.get("version_code"),
        "certificados": certificados_firma(apk_path),
        "tamano": pathlib.Path(apk_path).stat().st_size,
        "sha256": sha256_archivo(apk_path),
    }


def verificar_release(project_dir, apk_path, tag=None, prev_apk=None,
                      uploaded_apk=None, expected_version_code=None):
    """Devuelve (errores, resumen). Errores vacío = release buena."""
    errores = []
    meta = leer_metadatos_repo(project_dir)
    errores += verificar_metadatos(meta)

    info = info_apk(apk_path)
    version = meta["app_json_version"]
    if info["version_name"] != version:
        errores.append(
            "versionName dentro de la APK=%r != app.json version=%r"
            % (info["version_name"], version)
        )
    codigo_esperado = (
        expected_version_code
        if expected_version_code is not None
        else meta["app_json_version_code"]
    )
    if codigo_esperado is not None and info["version_code"] != codigo_esperado:
        errores.append(
            "versionCode dentro de la APK=%r != esperado %r "
            "(app.json=%r; con appVersionSource=remote pasa "
            "--expected-version-code si el de EAS es el bueno)"
            % (info["version_code"], codigo_esperado,
               meta["app_json_version_code"])
        )
    if meta["paquete"] and info["paquete"] != meta["paquete"]:
        errores.append(
            "paquete dentro de la APK=%r != app.json %r"
            % (info["paquete"], meta["paquete"])
        )
    if tag:
        version_tag = tag[1:] if tag[:1] in ("v", "V") else tag
        if version_tag != version:
            errores.append(
                "etiqueta de release %r != app.json version=%r"
                % (tag, version)
            )
        if version_tag != info["version_name"]:
            errores.append(
                "etiqueta de release %r != versionName de la APK=%r"
                % (tag, info["version_name"])
            )
    if prev_apk:
        info_prev = info_apk(prev_apk)
        if info["certificados"] != info_prev["certificados"]:
            errores.append(
                "certificado de firma distinto al de la versión anterior "
                "(%s != %s): Android no dejaría actualizar encima"
                % (sorted(info["certificados"]),
                   sorted(info_prev["certificados"]))
            )
    if uploaded_apk:
        verificar_integridad_zip(uploaded_apk)
        tam_subido = pathlib.Path(uploaded_apk).stat().st_size
        sha_subido = sha256_archivo(uploaded_apk)
        if tam_subido != info["tamano"]:
            errores.append(
                "asset subido truncado o distinto: tamaño %d != local %d"
                % (tam_subido, info["tamano"])
            )
        if sha_subido != info["sha256"]:
            errores.append(
                "asset subido distinto al local: sha256 %s != %s"
                % (sha_subido, info["sha256"])
            )
    resumen = {"metadatos": meta, "apk": {
        k: (sorted(v) if isinstance(v, set) else v) for k, v in info.items()
    }}
    return errores, resumen


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-dir", default=".",
                        help="raíz del repo (contiene vault_mobile/)")
    parser.add_argument("--apk", required=True, help="APK local a publicar")
    parser.add_argument("--tag", help="etiqueta de la release, p. ej. v1.0.5")
    parser.add_argument("--prev-apk",
                        help="APK de la versión anterior (misma firma)")
    parser.add_argument("--uploaded-apk",
                        help="asset redescargado de la release ya subida")
    parser.add_argument("--expected-version-code", type=int,
                        help="versionCode esperado en el manifiesto si "
                             "EAS (appVersionSource=remote) pone otro")
    args = parser.parse_args(argv)
    try:
        errores, resumen = verificar_release(
            args.project_dir, args.apk, tag=args.tag, prev_apk=args.prev_apk,
            uploaded_apk=args.uploaded_apk,
            expected_version_code=args.expected_version_code,
        )
    except (ErrorVerificacion, OSError, ValueError, KeyError) as exc:
        print("FALLO: %s" % exc)
        return 1
    print(json.dumps(resumen, ensure_ascii=False, indent=2))
    if errores:
        for error in errores:
            print("FALLO: %s" % error)
        print("Release NO válida: corrige lo anterior antes de anunciarla.")
        return 1
    print("OK: comprobaciones de publicación en verde.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
