"""Tarea 30: ingesta unificada bot/API.

- Mismo archivo por bot y por API no duplica (en ambos sentidos).
- Fecha real y GPS coherentes en el registro de ambas vias.
- HashIndex y metadata_cache ven lo que hace el otro proceso sin
  reiniciar.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

from core.dedup import HashIndex
from core.ingest import build_metadata_record, register_saved_file
from core.models import IncomingMedia
from core.pipeline import process_one

CONTENIDO = b"\xff\xd8\xff\xe0" + b"foto-de-prueba" * 64  # no es JPEG real


def _media(nombre="IMG_20230515_101112.jpg", contenido=CONTENIDO):
    return IncomingMedia(
        source="telegram", sender_id="1",
        received_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
        content_type="image/jpeg", stream=[contenido],
        suggested_filename=nombre, size_bytes=len(contenido),
        external_ids={"message_id": "7"},
    )


def _registros(meta_log):
    return [json.loads(l) for l in Path(meta_log).read_text().splitlines() if l.strip()]


def test_bot_y_api_no_duplican(tmp_path):
    base = tmp_path / "uploaded_files"
    meta = tmp_path / "metadata.jsonl"
    indice_bot = HashIndex(tmp_path / "dedup" / "hash_index.json")
    indice_api = HashIndex(tmp_path / "dedup" / "hash_index.json")

    # 1) Sube por el bot
    ruta, dup, _, sha = process_one(base, meta, _media(), hash_index=indice_bot)
    assert not dup and ruta.exists()

    # 2) El mismo contenido por la API (otro nombre y carpeta)
    copia = tmp_path / "otra" / "foto.jpg"
    copia.parent.mkdir()
    copia.write_bytes(CONTENIDO)
    resultado = register_saved_file(
        copia, indice_api, content_type="image/jpeg",
        filename_hint="foto.jpg")
    assert resultado.is_duplicate
    assert resultado.existing_path == str(ruta)
    assert not copia.exists()  # la copia se borra, no queda duplicado
    assert len(_registros(meta)) == 1

    # Registro del bot con fecha real (del nombre) y GPS escaneado,
    # igual que los que crea la API.
    (registro,) = _registros(meta)
    assert registro["timestamp"] == "2023-05-15T12:00:00Z"
    assert registro["gps"] is None and registro["gps_scanned"] is True
    assert registro["sha256"] == sha
    assert registro["name"] == "IMG_20230515_101112.jpg"


def test_api_y_bot_no_duplican(tmp_path):
    base = tmp_path / "uploaded_files"
    meta = tmp_path / "metadata.jsonl"
    indice_api = HashIndex(tmp_path / "dedup" / "hash_index.json")
    indice_bot = HashIndex(tmp_path / "dedup" / "hash_index.json")

    # 1) Sube por la API
    subida = base / "2026" / "12" / "IMG_20230515_101112.jpg"
    subida.parent.mkdir(parents=True)
    subida.write_bytes(CONTENIDO)
    resultado = register_saved_file(
        subida, indice_api, content_type="image/jpeg",
        filename_hint=subida.name)
    assert not resultado.is_duplicate
    item = build_metadata_record(
        item_id="abc", name=subida.name, saved_path=subida,
        source="mobile", context="root", result=resultado)
    meta.write_text(json.dumps(item) + "\n")

    # 2) El mismo contenido por el bot
    ruta, dup, existente, _ = process_one(
        base, meta, _media(), hash_index=indice_bot)
    assert dup and existente == str(subida) and ruta == subida
    assert len(_registros(meta)) == 1  # sin registro nuevo
    assert item["timestamp"] == "2023-05-15T12:00:00Z"
    assert item["gps_scanned"] is True and item["sha256"]


def test_hash_index_ve_al_otro_proceso(tmp_path):
    a = HashIndex(tmp_path / "hash_index.json")
    b = HashIndex(tmp_path / "hash_index.json")
    a.add("h1", tmp_path / "uno.jpg")
    assert b.exists("h1") == str(tmp_path / "uno.jpg")
    b.add("h2", tmp_path / "dos.jpg")  # no pisa lo de a
    assert a.exists("h2") == str(tmp_path / "dos.jpg")
    assert a.exists("h1") == str(tmp_path / "uno.jpg")
    a.discard_path(tmp_path / "uno.jpg")
    assert b.exists("h1") is None


def test_metadata_cache_ve_lo_del_bot_sin_reiniciar(tmp_path, monkeypatch):
    import api.main as api_main

    meta = tmp_path / "metadata.jsonl"
    meta.write_text(json.dumps(
        {"id": "1", "saved_path": str(tmp_path / "a.jpg"),
         "timestamp": "2026-01-01T00:00:00Z"}) + "\n")
    monkeypatch.setattr(api_main, "META_LOG", meta)
    monkeypatch.setattr(api_main, "STORAGE_DIR", tmp_path)

    cache = api_main.MetadataManager()
    cache.load()
    assert cache.get_item("1") is not None
    assert cache.get_item("2") is None

    # El bot (otro proceso) anade una linea; la API la ve sin reiniciar
    with open(meta, "a") as f:
        f.write(json.dumps(
            {"id": "2", "saved_path": str(tmp_path / "b.jpg"),
             "timestamp": "2026-01-02T00:00:00Z", "source": "telegram"}) + "\n")
    assert cache.get_item("2")["source"] == "telegram"
    assert cache.find_by_path(str(tmp_path / "b.jpg"))["id"] == "2"
