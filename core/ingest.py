"""Servicio de ingesta compartido por el bot de Telegram y la API.

Tarea 30: antes el bot deduplicaba con HashIndex SHA-256 pero guardaba
sin fecha real ni GPS, y la API extraia fecha/GPS pero no consultaba
HashIndex, asi que subir lo mismo por ambas vias duplicaba el archivo
y los metadatos no coincidian. Ahora ambas vias, tras guardar el
archivo, pasan por register_saved_file() y construyen el registro de
metadata.jsonl con build_metadata_record() (mismo formato, sin cambiar
el esquema: solo se anaden campos que ya existian en una u otra via).
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .dedup import HashIndex, sha256_file
from .media_metadata import extract_gps, extract_metadata_timestamp


@dataclass
class IngestResult:
    is_duplicate: bool
    sha256: str
    existing_path: Optional[str] = None
    timestamp: Optional[str] = None
    gps: Optional[dict] = None
    fallback_used: bool = False


def _validate_gps_fallback(gps_fallback: Optional[dict]) -> Optional[dict]:
    if not isinstance(gps_fallback, dict):
        return None
    lat = gps_fallback.get("lat")
    lon = gps_fallback.get("lon")
    if isinstance(lat, bool) or isinstance(lon, bool):
        return None
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon):
        return None
    if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
        return None
    return {"lat": float(lat), "lon": float(lon)}


def register_saved_file(
    file_path: Path,
    hash_index: Optional[HashIndex],
    *,
    content_type: Optional[str] = None,
    original_date: Optional[str] = None,
    filename_hint: Optional[str] = None,
    gps_fallback: Optional[dict] = None,
    context: Optional[str] = None,
    owner: Optional[str] = None,
) -> IngestResult:
    """Deduplica y extrae fecha/GPS de un archivo ya guardado en disco.

    Si el contenido ya existia (subido por la otra via), borra la copia
    recien guardada y devuelve is_duplicate con la ruta existente; el
    llamador no debe crear un registro nuevo en metadata.jsonl.
    Una entrada del indice cuyo archivo ya no existe se considera
    caducada y se sustituye por la nueva ruta.
    """
    file_hash = sha256_file(file_path)
    if hash_index is not None:
        # Familiar: dedup por carpeta/dueño; admin/bot: global (tarea 30)
        dedup_key = (
            f"{context or ''}|{owner}|{file_hash}"
            if owner and owner != "admin"
            else file_hash
        )
        existing = hash_index.exists(dedup_key)
        if existing and Path(existing).exists():
            if Path(existing).resolve() != file_path.resolve():
                file_path.unlink(missing_ok=True)
                return IngestResult(
                    is_duplicate=True, sha256=file_hash,
                    existing_path=existing,
                )
            return IngestResult(
                is_duplicate=True, sha256=file_hash,
                existing_path=existing,
            )
        hash_index.add(dedup_key, file_path)

    timestamp = extract_metadata_timestamp(
        file_path, content_type, filename_hint=filename_hint)
    fallback_used = False
    if not timestamp and original_date:
        timestamp = original_date
    if not timestamp:
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        fallback_used = True
    
    gps = extract_gps(file_path)
    if gps is None:
        gps = _validate_gps_fallback(gps_fallback)

    return IngestResult(
        is_duplicate=False, sha256=file_hash, timestamp=timestamp,
        gps=gps, fallback_used=fallback_used,
    )


def build_metadata_record(
    *,
    item_id: str,
    name: Optional[str],
    saved_path: Path,
    source: str,
    context: str,
    result: IngestResult,
    extra: Optional[dict] = None,
    owner: Optional[str] = None,
) -> dict:
    """Registro unico de metadata.jsonl para bot y API."""
    record = {
        "id": item_id,
        "name": name or saved_path.name,
        "saved_path": str(saved_path),
        "reported_path": str(saved_path),
        "timestamp": result.timestamp,
        "source": source,
        "context": context,
        "owner": owner,
        "gps": result.gps,
        "gps_scanned": True,
        "sha256": result.sha256,
        "is_duplicate": False,
        "duplicate_of": None,
    }
    if extra:
        record.update(extra)
    return record


def item_id_for_path(path: Path) -> str:
    """Id estable historico del bot (md5 de la ruta guardada)."""
    return hashlib.md5(str(path).encode()).hexdigest()
