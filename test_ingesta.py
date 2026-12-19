"""Tarea 35: pruebas de ingesta sobre la rama de la tarea 30.

Cubren la subida directa y por chunks (incluida la cancelacion y un
chunk ausente), la deduplicacion SHA-256 en ambas vias de la API, la
fecha EXIF/MP4/nombre y el GPS, la organizacion por fecha/carpeta, el
registro en metadata.jsonl y la cache, y la auto-reparacion con
deduplicacion de metadatos al arrancar.

Todo con temporales: la API se apunta a un STORAGE_DIR de tmp_path y
la autenticacion se sustituye por un dispositivo de prueba, asi que
nunca se toca la galeria real. Sin ffmpeg/ffprobe el MP4 de prueba usa
el parser puro de atomos mvhd (core.media_metadata), igual que en
produccion cuando ffprobe no esta.
"""
import hashlib
import io
import json
import struct
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from core.dedup import HashIndex

TOKEN = {"x-device-token": "token-de-prueba"}
LAT, LON = 40.4168, -3.7038  # Madrid, solo para el EXIF generado


class _AuthDePrueba:
    def get_device_info(self, token):
        if token == TOKEN["x-device-token"]:
            return {"name": "prueba", "role": "admin",
                    "allowed_folders": ["*"]}
        return None


@pytest.fixture()
def api(tmp_path, monkeypatch):
    """api.main apuntando a temporales; devuelve (cliente, modulo, raiz)."""
    import api.main as api_main

    storage = tmp_path / "storage"
    (storage / "uploaded_files").mkdir(parents=True)
    monkeypatch.setattr(api_main, "STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "SAFE_STORAGE_DIR", storage)
    monkeypatch.setattr(api_main, "META_LOG", storage / "metadata.jsonl")
    monkeypatch.setattr(api_main, "CACHE_DIR", storage / ".cache" / "thumbnails")
    monkeypatch.setattr(api_main, "CHUNKS_DIR", storage / ".upload_chunks")
    monkeypatch.setattr(api_main, "AUDIT_LOG", storage / "audit.log")
    monkeypatch.setattr(
        api_main, "hash_index",
        HashIndex(storage / "dedup" / "hash_index.json"))
    monkeypatch.setattr(api_main, "metadata_cache",
                        api_main.MetadataManager())
    monkeypatch.setattr(api_main, "auth", _AuthDePrueba())
    # Sin context manager: no se dispara el startup (tunel, limpieza).
    return TestClient(api_main.app, raise_server_exceptions=False), api_main, storage


def _jpeg_con_exif_gps():
    """JPEG real generado con fecha EXIF y GPS conocidos."""
    piexif = pytest.importorskip("piexif")
    from core.media_metadata import decimal_to_dms

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(buffer, "JPEG")
    exif = {
        "0th": {piexif.ImageIFD.DateTime: "2023:05:15 10:11:12"},
        "Exif": {piexif.ExifIFD.DateTimeOriginal: "2023:05:15 10:11:12"},
        "GPS": {
            piexif.GPSIFD.GPSLatitudeRef: b"N",
            piexif.GPSIFD.GPSLatitude: decimal_to_dms(LAT),
            piexif.GPSIFD.GPSLongitudeRef: b"W",
            piexif.GPSIFD.GPSLongitude: decimal_to_dms(LON),
        },
        "Interop": {}, "1st": {}, "thumbnail": None,
    }
    salida = io.BytesIO()
    piexif.insert(piexif.dump(exif), buffer.getvalue(), salida)
    return salida.getvalue()


def _mp4_minimo():
    """MP4 minimo con atomo mvhd: 2026-04-30T12:00:00Z (epoca Apple)."""
    apple_ts = 2082844800 + 1777550400
    mvhd = b"\x00\x00\x00\x6cmvhd\x00\x00\x00\x00" + struct.pack(">I", apple_ts)
    return b"moov" + b"\x00" * 10 + mvhd + b"\x00" * 20


def _registros(storage):
    meta = storage / "metadata.jsonl"
    if not meta.exists():
        return []
    return [json.loads(l) for l in meta.read_text().splitlines() if l.strip()]


def _archivos(storage):
    base = storage / "uploaded_files"
    return sorted(p for p in base.rglob("*") if p.is_file()
                  and p.name != ".meta.json")


def _subir(cliente, contenido, nombre, context="root", **extra):
    datos = {"context": context}
    datos.update(extra)
    return cliente.post(
        "/api/upload", headers=TOKEN, data=datos,
        files={"file": (nombre, contenido, "image/jpeg")})


def _subir_por_chunks(cliente, contenido, nombre, context="root"):
    mitad = len(contenido) // 2
    partes = [contenido[:mitad], contenido[mitad:]]
    r = cliente.post("/api/upload/chunk/init", headers=TOKEN, json={
        "filename": nombre, "total_size": len(contenido),
        "chunk_size": mitad, "total_chunks": 2, "context": context})
    assert r.status_code == 200, r.text
    upload_id = r.json()["upload_id"]
    # Fuera de orden a proposito: el ensamblado debe ser secuencial.
    for indice in (1, 0):
        r = cliente.post(
            "/api/upload/chunk", headers=TOKEN,
            data={"upload_id": upload_id, "chunk_index": indice},
            files={"chunk": ("chunk", partes[indice],
                             "application/octet-stream")})
        assert r.status_code == 200, r.text
    return cliente.post("/api/upload/chunk/complete", headers=TOKEN,
                        json={"upload_id": upload_id})


def test_subida_directa_exif_gps_y_registro(api):
    cliente, modulo, storage = api
    contenido = _jpeg_con_exif_gps()
    r = _subir(cliente, contenido, "foto.jpg")
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    assert cuerpo["duplicate"] is False
    assert cuerpo["timestamp"] == "2023-05-15T10:11:12Z"

    # Organizacion por fecha de subida en root: uploaded_files/YYYY/MM
    ahora = datetime.now()
    esperado = (storage / "uploaded_files" / str(ahora.year)
                / f"{ahora.month:02d}" / "foto.jpg")
    assert esperado.read_bytes() == contenido

    (registro,) = _registros(storage)
    assert registro["id"] == cuerpo["id"]
    assert registro["timestamp"] == "2023-05-15T10:11:12Z"
    assert registro["gps"]["lat"] == pytest.approx(LAT, abs=1e-4)
    assert registro["gps"]["lon"] == pytest.approx(LON, abs=1e-4)
    assert registro["gps_scanned"] is True
    assert registro["sha256"] == hashlib.sha256(contenido).hexdigest()
    # La cache en RAM ve el item sin reiniciar.
    assert modulo.metadata_cache.get_item(cuerpo["id"])["name"] == "foto.jpg"


def test_subida_directa_duplicada_no_crea_archivo_ni_registro(api):
    cliente, _, storage = api
    contenido = _jpeg_con_exif_gps()
    primera = _subir(cliente, contenido, "foto.jpg").json()
    r = _subir(cliente, contenido, "copia-con-otro-nombre.jpg")
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is True
    assert r.json()["id"] == primera["id"]
    assert len(_archivos(storage)) == 1
    assert len(_registros(storage)) == 1


def test_subida_a_carpeta_nombrada(api):
    cliente, _, storage = api
    contenido = _jpeg_con_exif_gps()
    r = _subir(cliente, contenido, "foto.jpg", context="vacaciones")
    assert r.status_code == 200, r.text
    assert (storage / "uploaded_files" / "vacaciones"
            / "foto.jpg").read_bytes() == contenido
    (registro,) = _registros(storage)
    assert registro["context"] == "vacaciones"


def test_fecha_desde_nombre_y_desde_original_date(api):
    cliente, _, storage = api
    # Sin EXIF (no es un JPEG real): manda la fecha del nombre.
    r = _subir(cliente, b"\xff\xd8\xff\xe0" + b"x" * 100,
               "IMG_20230515_101112.jpg")
    assert r.json()["timestamp"] == "2023-05-15T12:00:00Z"
    # Sin EXIF ni fecha en el nombre: manda original_date del cliente.
    r = _subir(cliente, b"\xff\xd8\xff\xe0" + b"y" * 100, "foto.jpg",
               original_date="2022-01-02T03:04:05Z")
    assert r.json()["timestamp"] == "2022-01-02T03:04:05Z"
    assert r.json()["fallback_used"] is False


def test_subida_mp4_fecha_mvhd(api):
    cliente, _, storage = api
    r = cliente.post(
        "/api/upload", headers=TOKEN, data={"context": "root"},
        files={"file": ("video.mp4", _mp4_minimo(), "video/mp4")})
    assert r.status_code == 200, r.text
    assert r.json()["timestamp"] == "2026-04-30T12:00:00Z"
    (registro,) = _registros(storage)
    assert registro["timestamp"] == "2026-04-30T12:00:00Z"


def test_chunks_ensamblan_y_registran(api):
    cliente, modulo, storage = api
    contenido = _jpeg_con_exif_gps() * 4
    r = _subir_por_chunks(cliente, contenido, "grande.jpg")
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is False
    assert r.json()["timestamp"] == "2023-05-15T10:11:12Z"
    (archivo,) = _archivos(storage)
    assert archivo.read_bytes() == contenido
    (registro,) = _registros(storage)
    assert registro["source"] == "mobile_chunked"
    assert registro["sha256"] == hashlib.sha256(contenido).hexdigest()
    # La sesion de chunks se limpia al completar.
    assert not list((storage / ".upload_chunks").iterdir())


def test_chunks_duplicados_no_crean_archivo_ni_registro(api):
    cliente, _, storage = api
    contenido = _jpeg_con_exif_gps()
    primera = _subir(cliente, contenido, "foto.jpg").json()
    r = _subir_por_chunks(cliente, contenido, "otra-vez.jpg")
    assert r.status_code == 200, r.text
    assert r.json()["duplicate"] is True
    assert r.json()["id"] == primera["id"]
    assert len(_archivos(storage)) == 1
    assert len(_registros(storage)) == 1
    assert not list((storage / ".upload_chunks").iterdir())


def test_chunk_ausente_y_cancelacion(api):
    cliente, _, storage = api
    r = cliente.post("/api/upload/chunk/init", headers=TOKEN, json={
        "filename": "incompleto.jpg", "total_size": 10,
        "chunk_size": 5, "total_chunks": 2, "context": "root"})
    upload_id = r.json()["upload_id"]
    cliente.post("/api/upload/chunk", headers=TOKEN,
                 data={"upload_id": upload_id, "chunk_index": 0},
                 files={"chunk": ("chunk", b"12345",
                                  "application/octet-stream")})
    # Completar sin el chunk 1: error y la sesion sigue viva.
    r = cliente.post("/api/upload/chunk/complete", headers=TOKEN,
                     json={"upload_id": upload_id})
    assert r.status_code == 400
    sesion = storage / ".upload_chunks" / upload_id
    assert sesion.exists()
    # Cancelar limpia la sesion y no deja archivo ni registro.
    r = cliente.post("/api/upload/chunk/cancel", headers=TOKEN,
                     json={"upload_id": upload_id})
    assert r.status_code == 200
    assert not sesion.exists()
    assert _archivos(storage) == []
    assert _registros(storage) == []


def test_auto_reparacion_y_dedup_al_arrancar(api):
    _, modulo, storage = api
    real = storage / "uploaded_files" / "2024" / "01" / "foto.jpg"
    real.parent.mkdir(parents=True)
    real.write_bytes(_jpeg_con_exif_gps())
    # Ruta guardada caducada (otro disco) + duplicado manual_scan del
    # mismo archivo fisico: al cargar, se repara la ruta, se conserva
    # el registro real y metadata.jsonl se reescribe con backup.
    lineas = [
        {"id": "real", "name": "foto.jpg", "source": "mobile",
         "saved_path": "/disco-viejo/foto.jpg",
         "reported_path": "/disco-viejo/foto.jpg",
         "timestamp": "2023-05-15T10:11:12Z"},
        {"id": "escaneo", "name": "foto.jpg", "source": "manual_scan",
         "saved_path": str(real), "timestamp": "2023-05-15T10:11:12Z"},
    ]
    meta = storage / "metadata.jsonl"
    meta.write_text("".join(json.dumps(l) + "\n" for l in lineas))

    cache = modulo.MetadataManager()
    cache.load()
    assert cache.get_item("real")["saved_path"] == str(real.resolve())
    assert cache.get_item("escaneo") is None
    (registro,) = _registros(storage)
    assert registro["id"] == "real"
    assert (storage / "metadata.jsonl.bak").exists()
