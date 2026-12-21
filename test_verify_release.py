"""Tarea 50: comprobaciones automáticas de publicación de APK.

Cubre los dos fallos de la 1.0.4: asset de la release truncado y
versión desalineada (APP_VERSION del auto-actualizador y versionName
dentro de la APK). Las APK de prueba son sintéticas: manifiesto AXML
binario y bloque de firma v2 construidos aquí, sin herramientas de
Android ni dependencias nuevas. Con todo correcto pasa en verde.
"""
import importlib.util
import json
import pathlib
import struct
import zipfile

RAIZ = pathlib.Path(__file__).parent
_spec = importlib.util.spec_from_file_location(
    "verify_release", RAIZ / "scripts" / "verify_release.py"
)
verify_release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify_release)

PAQUETE = "com.pccom.vaultingestor"


def _pool_strings(strings):
    datos = b""
    offsets = []
    for s in strings:
        offsets.append(len(datos))
        b = s.encode("utf-8")
        datos += bytes([len(s), len(b)]) + b + b"\x00"
    header_size = 28
    strings_start = header_size + 4 * len(strings)
    size = strings_start + len(datos)
    size += (-size) % 4
    chunk = struct.pack(
        "<HHIIIII", 0x0001, header_size, size, len(strings), 0, 0x100,
        strings_start,
    ) + struct.pack("<I", 0)
    chunk += b"".join(struct.pack("<I", o) for o in offsets)
    chunk += datos
    return chunk + b"\x00" * (size - len(chunk))


def _manifiesto(version_name="1.0.5", version_code=6, paquete=PAQUETE):
    strings = ["manifest", "package", "versionCode", "versionName",
               paquete, version_name]
    pool = _pool_strings(strings)
    ids = [0, 0, verify_release.ATTR_VERSION_CODE,
           verify_release.ATTR_VERSION_NAME, 0, 0]
    resource_map = struct.pack(
        "<HHI", 0x0180, 8, 8 + 4 * len(ids)
    ) + b"".join(struct.pack("<I", i) for i in ids)

    def attr(nombre_idx, raw, data_type, data):
        return struct.pack(
            "<IIIHBBI", 0xFFFFFFFF, nombre_idx, raw, 8, 0, data_type, data
        )

    attrs = b"".join([
        attr(1, 4, 0x03, 4),                    # package
        attr(2, 0xFFFFFFFF, 0x10, version_code),  # versionCode (entero)
        attr(3, 5, 0x03, 5),                    # versionName
    ])
    start = struct.pack(
        "<HHIII", 0x0102, 16, 16 + 20 + len(attrs), 1, 0xFFFFFFFF,
    ) + struct.pack(
        "<IIHHHHHH", 0xFFFFFFFF, 0, 20, 20, 3, 0, 0, 0
    ) + attrs
    cuerpo = pool + resource_map + start
    return struct.pack("<II", 0x00080003, 8 + len(cuerpo)) + cuerpo


def _lp(datos):
    return struct.pack("<I", len(datos)) + datos


def _bloque_firma(certificado=b"certificado-de-prueba",
                  firmas=b"firmas"):
    signed_data = _lp(b"") + _lp(_lp(certificado)) + _lp(b"")
    firmante = _lp(signed_data) + _lp(firmas) + _lp(b"clave-publica")
    # Estructura real de una APK de EAS (1.0.4/1.0.5): el valor del
    # bloque es la secuencia con prefijo de longitud de firmantes
    # con prefijo de longitud. Sin ese nivel, el lector confundía
    # las firmas (distintas en cada compilación) con el certificado.
    valor = _lp(_lp(firmante))
    par = struct.pack("<QI", 4 + len(valor), verify_release.SIG_BLOCK_V2)
    par += valor
    block_size = len(par) + 24
    return (
        struct.pack("<Q", block_size) + par
        + struct.pack("<Q", block_size) + verify_release.SIG_BLOCK_MAGIC
    )


def _crear_apk(path, certificado=b"certificado-de-prueba",
               firmas=b"firmas", **kwargs):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", _manifiesto(**kwargs))
        z.writestr("classes.dex", b"dex-de-prueba")
    datos = pathlib.Path(path).read_bytes()
    # Insertar el bloque de firma justo antes del directorio central.
    eocd = datos.rindex(b"PK\x05\x06")
    (cd_offset,) = struct.unpack_from("<I", datos, eocd + 16)
    bloque = _bloque_firma(certificado, firmas=firmas)
    datos = datos[:cd_offset] + bloque + datos[cd_offset:]
    eocd += len(bloque)
    datos = (
        datos[:eocd + 16]
        + struct.pack("<I", cd_offset + len(bloque))
        + datos[eocd + 20:]
    )
    pathlib.Path(path).write_bytes(datos)
    return path


def _crear_proyecto(tmp_path, version="1.0.5", version_code=6,
                    app_version=None):
    movil = tmp_path / "vault_mobile"
    movil.mkdir()
    (movil / "app.json").write_text(json.dumps({"expo": {
        "version": version,
        "android": {"package": PAQUETE, "versionCode": version_code},
    }}), encoding="utf-8")
    (movil / "package.json").write_text(
        json.dumps({"version": version}), encoding="utf-8"
    )
    (movil / "App.js").write_text(
        "const APP_VERSION = '%s';\n" % (app_version or version),
        encoding="utf-8",
    )
    return tmp_path


def test_publicacion_correcta_pasa_en_verde(tmp_path):
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "vault-mobile-v1.0.5.apk")
    prev = _crear_apk(tmp_path / "vault-mobile-v1.0.4.apk",
                      version_name="1.0.4", version_code=5)
    subida = tmp_path / "asset-descargado.apk"
    subida.write_bytes(pathlib.Path(apk).read_bytes())
    errores, resumen = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.5", prev_apk=prev, uploaded_apk=subida,
    )
    assert errores == []
    assert resumen["apk"]["version_name"] == "1.0.5"
    assert resumen["apk"]["version_code"] == 6
    assert resumen["apk"]["paquete"] == PAQUETE


def test_asset_subido_truncado_falla(tmp_path):
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk")
    subida = tmp_path / "asset-truncado.apk"
    datos = pathlib.Path(apk).read_bytes()
    subida.write_bytes(datos[:len(datos) - 40])
    try:
        errores, _ = verify_release.verificar_release(
            proyecto, apk, tag="v1.0.5", uploaded_apk=subida,
        )
        assert errores, "un asset truncado debe fallar la comprobación"
    except verify_release.ErrorVerificacion:
        pass  # también vale: ZIP incompleto detectado al leerlo


def test_apk_local_truncada_falla(tmp_path):
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk")
    datos = pathlib.Path(apk).read_bytes()
    pathlib.Path(apk).write_bytes(datos[:len(datos) // 2])
    codigo = verify_release.main(
        ["--project-dir", str(proyecto), "--apk", str(apk),
         "--tag", "v1.0.5"]
    )
    assert codigo == 1


def test_app_version_desalineada_falla(tmp_path):
    # El fallo de la 49: APP_VERSION=1.0.3 con app.json=1.0.4.
    proyecto = _crear_proyecto(tmp_path, version="1.0.4", version_code=5,
                               app_version="1.0.3")
    apk = _crear_apk(tmp_path / "app.apk", version_name="1.0.4",
                     version_code=5)
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.4",
    )
    assert any("APP_VERSION" in e for e in errores)


def test_version_name_en_apk_desalineada_falla(tmp_path):
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk", version_name="1.0.4")
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.5",
    )
    assert any("versionName" in e for e in errores)


def test_etiqueta_distinta_falla(tmp_path):
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk")
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.6",
    )
    assert any("etiqueta" in e for e in errores)


def test_firma_distinta_a_la_anterior_falla(tmp_path):
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk", certificado=b"otro-certificado")
    prev = _crear_apk(tmp_path / "prev.apk", version_name="1.0.4",
                      version_code=5)
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.5", prev_apk=prev,
    )
    assert any("certificado" in e for e in errores)


def test_mismo_certificado_con_firmas_distintas_pasa(tmp_path):
    # Regresión tarea 49: cada compilación firma distinto aunque el
    # certificado sea el mismo; comparar las firmas como si fueran
    # el certificado hacía fallar la 1.0.5 contra la 1.0.4 real.
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk", firmas=b"firmas-nuevas")
    prev = _crear_apk(tmp_path / "prev.apk", version_name="1.0.4",
                      version_code=5, firmas=b"firmas-anteriores")
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.5", prev_apk=prev,
    )
    assert errores == []


def test_version_code_distinto_falla_sin_override_y_pasa_con_el(tmp_path):
    # EAS con appVersionSource=remote puede poner otro versionCode en
    # el manifiesto: sin declararlo falla; declarándolo, pasa.
    proyecto = _crear_proyecto(tmp_path)
    apk = _crear_apk(tmp_path / "app.apk", version_code=1)
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.5",
    )
    assert any("versionCode" in e for e in errores)
    errores, _ = verify_release.verificar_release(
        proyecto, apk, tag="v1.0.5", expected_version_code=1,
    )
    assert errores == []
