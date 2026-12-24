from __future__ import annotations
from pathlib import Path
from typing import Optional, Dict, List
from .models import IncomingMedia
from .storage import save_media
from .metadata import append_jsonl
from .dedup import HashIndex
from .ingest import build_metadata_record, item_id_for_path, register_saved_file

ALLOWED_PREFIXES = ("image/", "video/")

def process_one(
    base_dir: Path,
    meta_log: Path,
    media: IncomingMedia,
    context: str = "default",
    max_bytes: int | None = None,
    hash_index: HashIndex | None = None,
    formats_dict: Optional[Dict[str, str]] = None,
    allowed_prefixes: Optional[List[str]] = None,
) -> tuple[Path, bool, str | None, str | None]:
    """
    Returns:
      (path_to_report, is_duplicate, existing_path_if_duplicate, sha256_hex)
    - If duplicate: the newly downloaded file is deleted and path_to_report points to the existing one.
    """

    prefixes = allowed_prefixes if allowed_prefixes is not None else ALLOWED_PREFIXES
    if not any(media.content_type.startswith(p) for p in prefixes):
        # If not in prefixes, check explicit mapping
        valid_formats = formats_dict if formats_dict is not None else {}
        if media.content_type not in valid_formats:
            raise ValueError(f"Disallowed type: {media.content_type}")

    if max_bytes is not None and max_bytes > 0:
        if media.size_bytes is not None and media.size_bytes > max_bytes:
            raise ValueError(f"File too large: {media.size_bytes} > {max_bytes}")

    # Save first
    saved_path = save_media(base_dir, media, context=context, fsync=True, formats_dict=formats_dict)

    # Ingesta compartida con la API (tarea 30): misma deduplicacion
    # SHA-256 contra el mismo HashIndex, misma fecha real EXIF/MP4
    # (con el nombre sugerido como pista) y mismo GPS. Si es
    # duplicado, register_saved_file borra la copia y no se crea un
    # registro nuevo en metadata.jsonl.
    result = register_saved_file(
        saved_path,
        hash_index,
        content_type=media.content_type,
        filename_hint=media.suggested_filename,
        context=context,
        owner=None,
    )
    if result.is_duplicate:
        return Path(result.existing_path), True, result.existing_path, result.sha256

    append_jsonl(meta_log, build_metadata_record(
        item_id=item_id_for_path(saved_path),
        name=media.suggested_filename or saved_path.name,
        saved_path=saved_path,
        source=media.source,
        context=context,
        result=result,
        extra={
            "sender_id": media.sender_id,
            "sender_name": media.sender_name,
            "content_type": media.content_type,
            "size_bytes": media.size_bytes,
            "external_ids": media.external_ids,
            "suggested_filename": media.suggested_filename,
            "received_at": media.received_at.isoformat(),
        },
        owner=None,
    ))

    return saved_path, False, None, result.sha256
