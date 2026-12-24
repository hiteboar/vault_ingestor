import hashlib
import json
import shutil
from pathlib import Path
from typing import Optional, Callable, Union

class MetadataManager:
    """Gestor de metadatos para archivos de vault_ingestor, con soporte para
    auto-reparación de rutas, caché en RAM y lectura incremental."""

    def __init__(self, meta_log: Union[Path, str, Callable[[], Union[Path, str]], None] = None, storage_dir: Union[Path, str, Callable[[], Union[Path, str]], None] = None):
        self._meta_log_arg = meta_log
        self._storage_dir_arg = storage_dir
        self._cache = {}
        self._loaded = False
        self._meta_offset = 0
        self._meta_tail = b""

    def _meta_log(self) -> Path:
        if self._meta_log_arg is None:
            raise ValueError("meta_log no está configurado.")
        if callable(self._meta_log_arg):
            val = self._meta_log_arg()
        else:
            val = self._meta_log_arg
        if val is None:
            raise ValueError("meta_log evaluado a None.")
        return Path(val)

    def _storage_dir(self) -> Path:
        if self._storage_dir_arg is None:
            raise ValueError("storage_dir no está configurado.")
        if callable(self._storage_dir_arg):
            val = self._storage_dir_arg()
        else:
            val = self._storage_dir_arg
        if val is None:
            raise ValueError("storage_dir evaluado a None.")
        return Path(val)

    def load(self):
        """Loads the metadata log into RAM for instant searches, auto-healing incorrect paths on startup."""
        meta_log = self._meta_log()
        storage_dir = self._storage_dir()

        if not meta_log.exists():
            self._cache = {}
            self._loaded = True
            self._meta_offset = 0
            self._meta_tail = b""
            return
        
        # 1. Escanear archivos físicos reales bajo el STORAGE_DIR actual
        base_upload = storage_dir / "uploaded_files"
        physical_files = {}
        try:
            if base_upload.exists():
                for p in base_upload.rglob("*"):
                    if p.is_file() and not p.name.startswith("."):
                        # Mapeamos nombre_archivo -> ruta_absoluta_real
                        physical_files[p.name] = p.resolve()
        except Exception as e:
            print(f"[META_WARNING] Error indexing physical files for self-healing: {e}")

        new_cache = {}
        path_to_id = {}
        healed_count = 0
        rewrite_needed = False
        original_line_count = 0
        
        try:
            with open(meta_log, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    original_line_count += 1
                    item = json.loads(line)
                    saved_path_str = item.get("saved_path", "")
                    saved_path = Path(saved_path_str) if saved_path_str else None
                    filename = item.get("name")

                    # Verificar si la ruta guardada es inválida o no existe físicamente
                    if filename and (not saved_path or not saved_path.exists()):
                        # Buscar si el archivo existe en la ubicación física real actual
                        if filename in physical_files:
                            real_path = physical_files[filename]
                            item["saved_path"] = str(real_path)
                            if "reported_path" in item:
                                item["reported_path"] = str(real_path)
                            healed_count += 1
                            print(f"[SELF-HEAL] Corregida ruta para {filename} -> {real_path}")

                    item_id = item.get("id")
                    if not item_id:
                        item_id = hashlib.md5(item.get("saved_path", "").encode()).hexdigest()
                        item["id"] = item_id
                        rewrite_needed = True
                    
                    # Deduplicate by resolved physical path
                    path_key = str(Path(item["saved_path"]).resolve())
                    if path_key in path_to_id:
                        existing_id = path_to_id[path_key]
                        existing_item = new_cache[existing_id]
                        # Prioritize keeping the one that is NOT a manual_scan
                        if existing_item.get("source") == "manual_scan" and item.get("source") != "manual_scan":
                            del new_cache[existing_id]
                            new_cache[item_id] = item
                            path_to_id[path_key] = item_id
                            rewrite_needed = True
                        else:
                            rewrite_needed = True
                    else:
                        new_cache[item_id] = item
                        path_to_id[path_key] = item_id

            # 2. Si hubo registros auto-reparados o deduplicados, hacemos backup y reescribimos de forma segura
            if healed_count > 0 or rewrite_needed or len(new_cache) < original_line_count:
                try:
                    backup_path = meta_log.with_suffix(".jsonl.bak")
                    shutil.copy2(meta_log, backup_path)
                    print(f"[SELF-HEAL] Creado backup de seguridad en {backup_path}")
                    
                    with open(meta_log, "w", encoding="utf-8") as f:
                        for item in new_cache.values():
                            f.write(json.dumps(item) + "\n")
                    print(f"[SELF-HEAL] ¡Se han reparado/deduplicado metadatos automáticamente! (Deduplicados: {original_line_count - len(new_cache)})")
                except Exception as save_err:
                    print(f"[SELF-HEAL_ERROR] Error al guardar metadatos reparados: {save_err}")

            self._cache = new_cache
            self._loaded = True
            try:
                self._meta_offset = meta_log.stat().st_size
                with open(meta_log, "rb") as f:
                    f.seek(max(0, self._meta_offset - 64))
                    self._meta_tail = f.read()
            except OSError:
                self._meta_offset = 0
                self._meta_tail = b""
            print(f"[META] Cache loaded: {len(self._cache)} files indexed in RAM. (Self-heal: {healed_count} repaired)")
        except Exception as e:
            print(f"[META_ERROR] Error loading metadata: {e}")
            
    def refresh_if_changed(self):
        """Incorpora sin reiniciar lo que otro proceso (el bot) anadio
        a metadata.jsonl: lee solo las lineas nuevas desde el ultimo
        offset. Si el archivo encogio (reescritura/borrado), recarga."""
        meta_log = self._meta_log()
        try:
            size = meta_log.stat().st_size
        except OSError:
            return
        if not self._loaded or size < self._meta_offset:
            self.load()
            return
        if size == self._meta_offset:
            return
        try:
            with open(meta_log, "rb") as f:
                # Si la cola ya leida cambio, el archivo fue reescrito
                # (borrado/GPS): recarga completa en vez de leer a ciegas.
                if self._meta_tail:
                    f.seek(self._meta_offset - len(self._meta_tail))
                    if f.read(len(self._meta_tail)) != self._meta_tail:
                        self.load()
                        return
                f.seek(self._meta_offset)
                chunk = f.read()
        except OSError:
            return
        if not chunk.endswith(b"\n"):
            chunk = chunk[:chunk.rfind(b"\n") + 1]
        if not chunk:
            return
        self._meta_offset += len(chunk)
        self._meta_tail = (self._meta_tail + chunk)[-64:]
        for line in chunk.decode("utf-8", errors="ignore").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            item_id = item.get("id") or hashlib.md5(
                item.get("saved_path", "").encode()).hexdigest()
            item["id"] = item_id
            self._cache[item_id] = item

    def find_by_path(self, saved_path: str) -> Optional[dict]:
        self.refresh_if_changed()
        for item in self._cache.values():
            if item.get("saved_path") == saved_path:
                return item
        return None

    def get_item(self, item_id: str) -> Optional[dict]:
        self.refresh_if_changed()
        return self._cache.get(item_id)

    def get_path(self, item_id: str) -> Optional[str]:
        item = self._cache.get(item_id)
        return item.get("saved_path") if item else None
        
    def update(self, item: dict):
        self._cache[item["id"]] = item
        
    def remove(self, item_id: str):
        if item_id in self._cache:
            del self._cache[item_id]
