from __future__ import annotations
import json
import hashlib
import os
from pathlib import Path
from typing import Dict, Optional, Tuple

def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

class HashIndex:
    """
    Simple index hash -> path stored in JSON.
    For MVP it's enough. If it grows, we migrate to SQLite.

    Bot y API corren en procesos distintos (dos servicios systemd) y
    cada uno tiene su HashIndex en memoria: sin recargar, ninguno ve
    lo que el otro acaba de registrar y la deduplicacion cruzada
    falla. Por eso exists()/add() recargan el JSON si cambio en disco
    (mtime+tamano) y add() recarga antes de guardar para no pisar las
    entradas del otro proceso.
    """
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: Dict[str, str] = {}
        self._signature: Optional[Tuple[int, int]] = None
        self._load()

    def _current_signature(self) -> Optional[Tuple[int, int]]:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def _load(self) -> None:
        self._signature = self._current_signature()
        if not self.path.exists():
            self._data = {}
            return
        try:
            obj = json.loads(self.path.read_text(encoding="utf-8"))
            self._data = obj if isinstance(obj, dict) else {}
        except Exception:
            self._data = {}

    def reload_if_changed(self) -> None:
        if self._current_signature() != self._signature:
            self._load()

    def _save(self) -> None:
        tmp = self.path.with_name(f"{self.path.name}.tmp{os.getpid()}")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self._signature = self._current_signature()

    def exists(self, hash_hex: str) -> Optional[str]:
        self.reload_if_changed()
        return self._data.get(hash_hex)

    def add(self, hash_hex: str, stored_path: Path) -> None:
        self.reload_if_changed()
        self._data[hash_hex] = str(stored_path)
        self._save()

    def discard_path(self, stored_path: Path) -> None:
        """Olvida las entradas que apuntan a un archivo borrado."""
        self.reload_if_changed()
        target = str(stored_path)
        stale = [h for h, p in self._data.items() if p == target]
        if stale:
            for h in stale:
                del self._data[h]
            self._save()
