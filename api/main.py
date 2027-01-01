import json
import os
import asyncio
import hashlib
import shutil
import re
from pathlib import Path
from typing import List, Dict, Any, Optional

import psutil
from fastapi import FastAPI, HTTPException, Body, Header, UploadFile, File, Form, Query, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import io
import time
from datetime import datetime, timezone
from PIL import Image as PILImage, ImageOps

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

from core.auth import AuthManager
from core.network import get_local_ip
from core.dedup import HashIndex
from core.ingest import build_metadata_record, register_saved_file
from core.media_metadata import (
    decimal_to_dms,
    extract_gps,
    extract_metadata_timestamp,
    extract_mp4_creation_time,
    extract_timestamp,
    update_physical_gps,
)
from api.metadata_manager import MetadataManager as _MetadataManagerBase
from api.mapa_clusters import agrupar_clusters, deducir_viajes, gps_valido, lugares_frecuentes

app = FastAPI(title="Vault API & Dashboard")

# Enable CORS for the webapp and desktop console
app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
    expose_headers=['X-Total-Count', 'X-Offset', 'X-Limit']
)

import sys
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
# We look for storage_dir in env or use default
from dotenv import load_dotenv, set_key
load_dotenv()

STORAGE_DIR = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "vault_storage"))).resolve()

def get_robust_path(target_path: Path, fallback_subdir: str) -> Path:
    """Ensures the directory is writable, otherwise returns a local fallback."""
    try:
        target_path.mkdir(parents=True, exist_ok=True)
        # Test de escritura
        test_file = target_path / ".init_test"
        test_file.touch()
        test_file.unlink()
        return target_path
    except Exception as e:
        fallback = BASE_DIR / "vault_internal" / fallback_subdir
        print(f"\n[!] PERMISSIONS ERROR at: {target_path}")
        print(f"    Using local fallback: {fallback}")
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

# Apply robust logic to critical directories
SAFE_STORAGE_DIR = get_robust_path(STORAGE_DIR, "storage")
META_LOG = Path(os.getenv("META_LOG", str(SAFE_STORAGE_DIR / "metadata.jsonl"))).resolve()
CACHE_DIR = get_robust_path(STORAGE_DIR / ".cache" / "thumbnails", "thumbnails")
CHUNKS_DIR = get_robust_path(STORAGE_DIR / ".upload_chunks", "upload_chunks")
AUDIT_LOG = SAFE_STORAGE_DIR / "audit.log"
ENV_PATH = BASE_DIR / ".env"
RECOVERY_FILE = BASE_DIR / "vault_internal" / ".recovery_token"

# Initialize Auth (now uses original STORAGE_DIR but AuthManager must be robust internally)
# However, we pass a safe path to avoid initial crash
auth = AuthManager(get_robust_path(STORAGE_DIR / ".vault", "vault_auth"))

# Deduplicacion SHA-256 compartida con el bot (tarea 30): mismo
# indice en disco; HashIndex se recarga si el otro proceso lo toca.
hash_index = HashIndex(STORAGE_DIR / "dedup" / "hash_index.json")

def reinitialize_config():
    """Dynamically re-initializes configuration variables after .env has changed."""
    global STORAGE_DIR, SAFE_STORAGE_DIR, META_LOG, CACHE_DIR, CHUNKS_DIR, AUDIT_LOG, auth, hash_index
    from dotenv import load_dotenv
    load_dotenv(override=True)
    
    STORAGE_DIR = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "vault_storage"))).resolve()
    SAFE_STORAGE_DIR = get_robust_path(STORAGE_DIR, "storage")
    META_LOG = Path(os.getenv("META_LOG", str(SAFE_STORAGE_DIR / "metadata.jsonl"))).resolve()
    CACHE_DIR = get_robust_path(STORAGE_DIR / ".cache" / "thumbnails", "thumbnails")
    CHUNKS_DIR = get_robust_path(STORAGE_DIR / ".upload_chunks", "upload_chunks")
    AUDIT_LOG = SAFE_STORAGE_DIR / "audit.log"
    
    # Reinitialize auth manager
    auth_dir = get_robust_path(STORAGE_DIR / ".vault", "vault_auth")
    auth.state_dir = auth_dir
    auth.state_file = auth_dir / "linked_devices.json"
    auth.pin_file = auth_dir / "pending_pins.json"
    try:
        auth.state_dir.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        print(f"[AUTH_ERROR] Could not create state directory: {e}")
    auth.linked_devices = auth._load(auth.state_file)
    auth.invites_file = auth_dir / "pending_invites.json"
    auth.pending_invites = auth._load(auth.invites_file)
    
    hash_index = HashIndex(STORAGE_DIR / "dedup" / "hash_index.json")
    # Reload metadata
    metadata_cache.load()
    print(f"[CONFIG] Reinitialized config with STORAGE_DIR: {STORAGE_DIR}")


def maintain_cache(cache_dir: Path, max_size_mb: int = 500):
    """Deletes the oldest thumbnails if the space limit is exceeded."""
    try:
        # Buscar todos los formatos soportados
        files = []
        for ext in ["*.webp", "*.jpg", "*.jpeg"]:
            files.extend(cache_dir.glob(ext))
        
        files.sort(key=lambda x: x.stat().st_mtime)
        total_size = sum(f.stat().st_size for f in files)
        
        if total_size > max_size_mb * 1024 * 1024:
            # Delete the oldest 20%
            to_delete = files[:max(1, len(files) // 5)]
            for f in to_delete:
                try:
                    f.unlink()
                except:
                    pass
            print(f"[CACHE] Automatic cleanup: {len(to_delete)} thumbnails removed.")
    except Exception as e:
        print(f"[CACHE_ERROR] Error en mantenimiento: {e}")

_chunk_cleanup_lock = asyncio.Lock()
_chunk_cleanup_task = None

def _get_chunk_session_ttl() -> int:
    val = os.getenv("CHUNK_SESSION_TTL_SECONDS", "86400")
    try:
        parsed = int(val)
        return parsed if parsed > 0 else 86400
    except ValueError:
        return 86400

def _get_chunk_cleanup_interval() -> int:
    val = os.getenv("CHUNK_CLEANUP_INTERVAL_SECONDS", "3600")
    try:
        parsed = int(val)
        return parsed if parsed > 0 else 3600
    except ValueError:
        return 3600

async def _run_chunk_cleanup_once():
    async with _chunk_cleanup_lock:
        await asyncio.to_thread(cleanup_orphaned_chunks)

async def _chunk_cleanup_worker(interval_seconds=None):
    if interval_seconds is None:
        interval_seconds = _get_chunk_cleanup_interval()
    while True:
        try:
            await _run_chunk_cleanup_once()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        await asyncio.sleep(interval_seconds)

def cleanup_orphaned_chunks(max_age_seconds: int = None):
    """Limpia sesiones de fragmentos huérfanos o expiradas."""
    ttl = _get_chunk_session_ttl() if max_age_seconds is None else max_age_seconds
    try:
        if not CHUNKS_DIR.exists():
            return
        now = time.time()
        for session_dir in CHUNKS_DIR.iterdir():
            if session_dir.is_dir():
                session_meta_file = session_dir / "session.json"
                last_activity = None
                if session_meta_file.exists():
                    try:
                        with open(session_meta_file, "r", encoding="utf-8") as f:
                            meta = json.load(f)
                        last_activity = meta.get("last_activity") or meta.get("created_at")
                    except Exception:
                        pass
                if last_activity is None:
                    try:
                        last_activity = session_dir.stat().st_mtime
                    except Exception:
                        last_activity = now
                if now - last_activity > ttl:
                    shutil.rmtree(session_dir, ignore_errors=True)
                    print(f"[CHUNKS] Cleaned up expired upload session: {session_dir.name}")
    except Exception as e:
        print(f"[CHUNKS_ERROR] Failed during cleanup_orphaned_chunks: {e}")

async def verify_device(x_device_token: Optional[str] = Header(None)):
    """Simple security check for linked devices."""
    if not x_device_token or not auth.is_token_valid(x_device_token):
        raise HTTPException(status_code=401, detail="No autorizado")
    return x_device_token

def _require_device(token: Optional[str]) -> dict:
    """Dispositivo vinculado válido o 401 (tarea 31)."""
    device = auth.get_device_info(token) if token else None
    if not device:
        raise HTTPException(status_code=401,
                            detail="No autorizado")
    return device


def _require_admin(token: Optional[str]) -> dict:
    """Como _require_device, exigiendo además rol admin (403)."""
    device = _require_device(token)
    if device.get("role") != "admin":
        raise HTTPException(status_code=403,
                            detail="Se requiere rol de administrador")
    return device


def _owner_de(device: dict) -> Optional[str]:
    """Propietario efectivo del dispositivo (tarea 83)."""
    return device.get("user_id") or ("admin" if device.get("role") == "admin" else None)


def _puede_gestionar(device: dict, item: dict) -> bool:
    """Comprueba si el dispositivo puede gestionar el item (tarea 83)."""
    if device.get("role") == "admin":
        carpeta = _carpeta_item(item, item.get("saved_path", ""))
        return not _es_carpeta_privada_ajena(device, carpeta)
    user_id = device.get("user_id")
    allowed_folders = device.get("allowed_folders", [])
    return (
        bool(user_id)
        and item.get("owner") == user_id
        and (
            _carpeta_item(item, item.get("saved_path", "")) in allowed_folders
            or "*" in allowed_folders
        )
    )


def log_audit(action: str, path: Path, device_info: dict):
    """Records an action to the audit log."""
    try:
        import time
        from datetime import datetime
        
        # Calculate relative path if possible
        try:
            rel_path = str(path.relative_to(STORAGE_DIR))
        except ValueError:
            rel_path = str(path.name)
            
        entry = {
            "timestamp": datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "action": action,
            "path": rel_path,
            "user": device_info.get("name", "unknown_device"),
            "role": device_info.get("role", "standard")
        }
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as e:
        print(f"[AUDIT_ERROR] {e}")







class MetadataManager(_MetadataManagerBase):
    """Subclase de compatibilidad: sin argumentos lee los globales vigentes de api.main en cada llamada."""
    def __init__(self, meta_log=None, storage_dir=None):
        resolved_meta_log = (lambda: META_LOG) if meta_log is None else meta_log
        resolved_storage_dir = (lambda: STORAGE_DIR) if storage_dir is None else storage_dir
        super().__init__(meta_log=resolved_meta_log, storage_dir=resolved_storage_dir)

metadata_cache = MetadataManager()
thumb_semaphore = asyncio.Semaphore(3)  # Limit of 3 simultaneous generations
import threading
_cache_lock = threading.Lock()  # protege contador y flag de mantenimiento de caché (tarea 61)
_cache_cleanup_counter = 0
_cache_cleanup_running = False

def _thumb_cache_max_mb() -> int:
    try:
        val = int(os.environ.get("THUMB_CACHE_MAX_MB", "500"))
        return val if val > 0 else 500
    except (ValueError, TypeError):
        return 500

def _thumb_cache_cleanup_every() -> int:
    try:
        val = int(os.environ.get("THUMB_CACHE_CLEANUP_EVERY", "50"))
        return val if val > 0 else 50
    except (ValueError, TypeError):
        return 50

def _generate_thumbnail(item_id: str, orig_path: Path) -> Optional[Path]:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for ext in (".webp", ".jpg"):
            p = CACHE_DIR / f"{item_id}{ext}"
            if p.exists():
                return p
        if not orig_path.exists():
            return None
        
        ext_lower = orig_path.suffix.lower()
        img_exts = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif"}
        vid_exts = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
        
        im = None
        if ext_lower in img_exts:
            try:
                im = PILImage.open(orig_path)
            except Exception:
                pass
        elif ext_lower in vid_exts:
            tmp_jpg = CACHE_DIR / f"{item_id}.tmp.jpg"
            import subprocess
            res = subprocess.run(
                ["ffmpeg", "-y", "-i", str(orig_path), "-ss", "00:00:01", "-vframes", "1", "-q:v", "4", str(tmp_jpg)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            if res.returncode == 0 and tmp_jpg.exists():
                try:
                    im = PILImage.open(tmp_jpg)
                    im.load()
                except Exception:
                    pass
                finally:
                    try:
                        tmp_jpg.unlink(missing_ok=True)
                    except Exception:
                        pass
        else:
            try:
                im = PILImage.open(orig_path)
            except Exception:
                tmp_jpg = CACHE_DIR / f"{item_id}.tmp.jpg"
                import subprocess
                res = subprocess.run(
                    ["ffmpeg", "-y", "-i", str(orig_path), "-ss", "00:00:01", "-vframes", "1", "-q:v", "4", str(tmp_jpg)],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                if res.returncode == 0 and tmp_jpg.exists():
                    try:
                        im = PILImage.open(tmp_jpg)
                        im.load()
                    except Exception:
                        pass
                    finally:
                        try:
                            tmp_jpg.unlink(missing_ok=True)
                        except Exception:
                            pass

        if im is None:
            return None

        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "P"):
            im = im.convert("RGB")
        im.thumbnail((300, 300))

        out_path = CACHE_DIR / f"{item_id}.webp"
        try:
            im.save(out_path, "WEBP", quality=70)
        except Exception:
            out_path = CACHE_DIR / f"{item_id}.jpg"
            im.save(out_path, "JPEG", quality=75)

        _maybe_schedule_cache_maintenance()
        return out_path
    except Exception:
        return None

async def _pre_generate_one(item_id: str) -> None:
    saved_path = metadata_cache.get_path(item_id)
    if not saved_path or not Path(saved_path).exists():
        return
    async with thumb_semaphore:
        await asyncio.to_thread(_generate_thumbnail, item_id, Path(saved_path))

def _run_cache_maintenance() -> None:
    global _cache_cleanup_running
    try:
        maintain_cache(CACHE_DIR, _thumb_cache_max_mb())
    finally:
        with _cache_lock:
            _cache_cleanup_running = False

def _maybe_schedule_cache_maintenance(force: bool = False) -> bool:
    global _cache_cleanup_counter, _cache_cleanup_running
    should_run = False
    with _cache_lock:
        if not force:
            _cache_cleanup_counter += 1
        if force or _cache_cleanup_counter >= _thumb_cache_cleanup_every():
            if not _cache_cleanup_running:
                _cache_cleanup_running = True
                _cache_cleanup_counter = 0
                should_run = True
    if should_run:
        threading.Thread(target=_run_cache_maintenance, daemon=True).start()
        return True
    return False

async def pre_generate_thumbnails_worker() -> None:
    print("[WORKER] Iniciando pre-generación de miniaturas")
    count = 0
    try:
        ids = list(metadata_cache._cache.keys())
        for item_id in ids:
            if any((CACHE_DIR / f"{item_id}{ext}").exists() for ext in (".webp", ".jpg")):
                continue
            await _pre_generate_one(item_id)
            if any((CACHE_DIR / f"{item_id}{ext}").exists()
                   for ext in (".webp", ".jpg")):
                count += 1
            await asyncio.sleep(0.5)
    except Exception as e:
        print(f"[WORKER] Error en bucle: {e}")
    finally:
        _maybe_schedule_cache_maintenance(force=True)
        print(f"[WORKER] Finalizado. Generadas: {count}")

cloudflare_tunnel = None

@app.on_event("shutdown")
async def shutdown_event():
    global _chunk_cleanup_task
    if _chunk_cleanup_task is not None:
        _chunk_cleanup_task.cancel()
        try:
            await _chunk_cleanup_task
        except asyncio.CancelledError:
            pass
        _chunk_cleanup_task = None

@app.on_event("startup")
async def startup_event():
    # Iniciar caché de metadatos
    metadata_cache.load()
    global _chunk_cleanup_task
    if _chunk_cleanup_task is None:
        _chunk_cleanup_task = asyncio.create_task(_chunk_cleanup_worker())
    
    # Generar token de recuperación local
    try:
        import secrets
        RECOVERY_FILE.parent.mkdir(parents=True, exist_ok=True)
        RECOVERY_FILE.write_text(secrets.token_hex(16))
    except Exception as e:
        print(f"[*] Failed generating recovery token: {e}")

    
    # Lanzar worker de pre-generación en segundo plano (sin esperar)
    asyncio.create_task(pre_generate_thumbnails_worker())
    
    # No lanzar cloudflared cuando Tailscale Funnel ya ofrece una URL .ts.net estable
    if os.getenv("ENABLE_REMOTE_ACCESS", "false").lower() == "true" and ".ts.net" not in os.getenv("PUBLIC_URL", ""):
        import threading
        import subprocess
        
        def _start_tunnel():
            global cloudflare_tunnel
            port = int(os.getenv("API_PORT", "8001"))
            token = os.getenv("CLOUDFLARE_TOKEN")
            
            # Estrategia 1: Intentar usar el binario oficial del sistema (más estable en Pi)
            try:
                if token:
                    print(f"[*] Using Cloudflare Token for persistent tunnel...")
                    process = subprocess.Popen(
                        ["cloudflared", "tunnel", "run", "--token", token],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1
                    )
                    # In token mode, the URL should already be configured in the Cloudflare panel
                    # and point to this local port. We use PUBLIC_URL from .env if it exists.
                    url = os.getenv("PUBLIC_URL", "Configured in Cloudflare dashboard")
                    print("\n" + "!"*50)
                    print("   REMOTE ACCESS (PERSISTENT) ENABLED")
                    print(f"   URL: {url}")
                    print("!"*50)
                else:
                    process = subprocess.Popen(
                        ["cloudflared", "tunnel", "--url", f"http://localhost:{port}"],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1
                    )
                    
                    # Buscar la URL y mantener el pipe abierto para evitar crash (SIGPIPE)
                    found_url = False
                    for line in process.stdout:
                        if not found_url and "trycloudflare.com" in line:
                            parts = line.split()
                            for p in parts:
                                if "https://" in p and "trycloudflare.com" in p:
                                    url = p.strip()
                                    os.environ["PUBLIC_URL"] = url
                                    print("\n" + "!"*50)
                                    print("   REMOTE ACCESS (OFFICIAL) ENABLED")
                                    print(f"   URL: {url}")
                                    print("!"*50)
                                    found_url = True
            except Exception as e:
                if not token:
                    print(f"[*] System cloudflared not available or failed: {e}")
                    # Strategy 2: Fallback to pycloudflared (for Windows/others)
                    try:
                        from pycloudflared import try_cloudflare
                        cloudflare_tunnel = try_cloudflare(port=port)
                        os.environ["PUBLIC_URL"] = cloudflare_tunnel.tunnel
                        
                        print("\n" + "!"*50)
                        print("   REMOTE ACCESS (PY) ENABLED")
                        print(f"   URL: {cloudflare_tunnel.tunnel}")
                        print("!"*50)
                    except Exception as e2:
                        print(f"\n[TUNNEL_ERROR] Could not start remote access: {e2}")
                        print("[*] The system will continue running locally.\n")
                else:
                    print(f"\n[TUNNEL_ERROR] Cloudflare Token error: {e}")
                
        threading.Thread(target=_start_tunnel, daemon=True).start()

class ConfigUpdate(BaseModel):
    key: str
    value: str

class LocationUpdate(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)

class PinVerify(BaseModel):
    pin: str

class FolderCreate(BaseModel):
    name: str

def update_folder_meta(folder_name: str):
    if folder_name == "root":
        return
    base_upload = STORAGE_DIR / "uploaded_files"
    folder_path = base_upload / folder_name
    if not folder_path.exists() or not META_LOG.exists():
        return
    
    timestamps = []
    try:
        with open(META_LOG, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    item = json.loads(line)
                    if item.get("context") == folder_name:
                        ts = item.get("timestamp")
                        if ts and Path(item.get("saved_path", "")).exists():
                            timestamps.append(ts)
    except Exception as e:
        print(f"[META] Error reading META_LOG for folder {folder_name}: {e}")
        return

    if timestamps:
        timestamps.sort()
        meta_data = {
            "date_range": {
                "oldest": timestamps[0],
                "newest": timestamps[-1]
            }
        }
    else:
        meta_data = {"date_range": None}
        
    meta_file = folder_path / ".meta.json"
    try:
        with open(meta_file, "w", encoding="utf-8") as f:
            json.dump(meta_data, f)
    except Exception as e:
        print(f"[META] Error writing .meta.json: {e}")

@app.get("/api/folders")
async def list_folders(x_device_token: Optional[str] = Header(None)):
    """Returns the list of folders available in storage."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    owners = _load_folder_owners()
    
    base_upload = STORAGE_DIR / "uploaded_files"
    if not base_upload.exists():
        return []
        
    folders = []
    # Incluimos 'root' como carpeta virtual por defecto
    if role == "admin" or "root" in allowed_folders or "*" in allowed_folders:
        folders.append("root")
        
    for item in base_upload.iterdir():
        if item.is_dir():
            folder_name = item.name
            if re.match(r'^\d{4}$', folder_name):
                continue
            if _puede_ver_carpeta(device, folder_name, owners):
                folders.append(folder_name)
                
    return sorted(list(set(folders)))

@app.get("/api/folders/meta")
async def get_folders_meta(x_device_token: Optional[str] = Header(None)):
    """Returns the meta-information of all folders (dynamically calculated from cache)."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    owners = _load_folder_owners()
    
    metadata_cache.refresh_if_changed()
    # Agrupar timestamps por carpeta desde la caché en RAM
    folder_stats = {}
    for item in metadata_cache._cache.values():
        ctx = item.get("context", "root")
        ts = item.get("timestamp")
        if not ts: continue
        
        if ctx not in folder_stats:
            folder_stats[ctx] = []
        folder_stats[ctx].append(ts)
    
    meta_dict = {}
    for folder_name, timestamps in folder_stats.items():
        # Saltamos root porque se maneja implícitamente en la línea de tiempo
        if folder_name == "root": continue
        
        # Verificar permisos
        if _puede_ver_carpeta(device, folder_name, owners):
            timestamps.sort()
            owner_entry = owners.get(folder_name) if isinstance(owners.get(folder_name), dict) else {}
            meta_dict[folder_name] = {
                "date_range": {
                    "oldest": timestamps[0],
                    "newest": timestamps[-1]
                },
                "owner_user_id": owner_entry.get("owner_user_id"),
                "shared_with": list(owner_entry.get("shared_with") or []),
            }

    base_upload = STORAGE_DIR / "uploaded_files"
    if base_upload.exists():
        for entry_path in base_upload.iterdir():
            if not entry_path.is_dir():
                continue
            folder_name = entry_path.name
            if folder_name == "root" or re.match(r'^\d{4}$', folder_name) or folder_name in meta_dict:
                continue
            if _puede_ver_carpeta(device, folder_name, owners):
                owner_entry = owners.get(folder_name) if isinstance(owners.get(folder_name), dict) else {}
                meta_dict[folder_name] = {
                    "date_range": None,
                    "owner_user_id": owner_entry.get("owner_user_id"),
                    "shared_with": list(owner_entry.get("shared_with") or []),
                }
                        
    return meta_dict

def _folder_owners_path() -> Path:
    return STORAGE_DIR / ".vault" / "folder_owners.json"


def _load_folder_owners() -> dict:
    path = _folder_owners_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_folder_owners(data: dict) -> None:
    path = _folder_owners_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _es_carpeta_privada_ajena(device, folder_name, owners=None):
    """Tarea 149: True si la carpeta es privada de otro usuario (aplica también a admin)."""
    if not folder_name or folder_name == "root":
        return False
    device = device or {}
    if folder_name == device.get("private_folder"):
        return False
    if owners is None:
        owners = _load_folder_owners()
    owners = owners or {}
    info = owners.get(folder_name) or {}
    owner_id = info.get("owner_user_id")
    mi_owner = _owner_de(device)
    if owner_id is not None and mi_owner is not None and owner_id == mi_owner:
        return False
    allowed = device.get("allowed_folders") or []
    explicito = folder_name in allowed and folder_name != "*"
    compartida = mi_owner is not None and mi_owner in (info.get("shared_with") or [])
    if str(folder_name).startswith("privado_"):
        return not (compartida or explicito)
    if owner_id is None:
        return False
    return not (compartida or explicito)


def _puede_ver_carpeta(device, folder_name, owners=None):
    """Tarea 149: indica si el dispositivo puede ver la carpeta (privadas ajenas siempre False)."""
    device = device or {}
    if _es_carpeta_privada_ajena(device, folder_name, owners):
        return False
    allowed = device.get("allowed_folders") or []
    if device.get("role") == "admin" or "*" in allowed or folder_name in allowed:
        return True
    return False


class FolderShareRequest(BaseModel):
    user_id: str
    share: bool = True


@app.post("/api/folders")
async def create_folder(data: FolderCreate, x_device_token: Optional[str] = Header(None)):
    """Creates a new physical folder in storage."""
    device = _require_device(x_device_token)
        
    # Limpiar el nombre de la carpeta
    clean_name = "".join(c for c in data.name if c.isalnum() or c in (" ", "-", "_")).strip()
    if not clean_name or clean_name == "root":
        raise HTTPException(status_code=400, detail="Invalid folder name")
        
    folder_path = STORAGE_DIR / "uploaded_files" / clean_name
    owners = _load_folder_owners()
    existing_entry = owners.get(clean_name) if isinstance(owners.get(clean_name), dict) else None
    role = device.get("role", "standard")
    user_id = device.get("user_id")
    allowed_folders = device.get("allowed_folders", [])
    is_admin = role == "admin"
    is_owner = bool(existing_entry and user_id and existing_entry.get("owner_user_id") == user_id)
    has_access = clean_name in allowed_folders or "*" in allowed_folders
    if folder_path.exists() and not (is_admin or is_owner or has_access):
        raise HTTPException(status_code=409, detail="Ya existe una carpeta con ese nombre")

    owner_user_id = user_id or "admin"
    try:
        folder_path.mkdir(parents=True, exist_ok=True)
        if clean_name not in owners:
            owners[clean_name] = {"owner_user_id": owner_user_id, "shared_with": []}
            _save_folder_owners(owners)
        else:
            owner_user_id = owners[clean_name].get("owner_user_id") or owner_user_id
        if user_id:
            auth.grant_folder_to_user(user_id, clean_name)
        log_audit("CREATE_FOLDER", folder_path, device)
        return {"status": "success", "folder": clean_name, "owner_user_id": owner_user_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/folders/{folder_name}/share")
async def share_folder(
    folder_name: str,
    data: FolderShareRequest,
    x_device_token: Optional[str] = Header(None),
):
    """Shares or revokes access to a folder for a target user."""
    device = _require_device(x_device_token)
    folder_path = STORAGE_DIR / "uploaded_files" / folder_name
    if folder_name == "root" or not folder_path.exists() or not folder_path.is_dir():
        raise HTTPException(status_code=404, detail="Carpeta no encontrada")

    owners = _load_folder_owners()
    entry = owners.get(folder_name) if isinstance(owners.get(folder_name), dict) else None
    owner_user_id = entry.get("owner_user_id") if entry else None
    is_admin = device.get("role") == "admin"
    is_owner = bool(owner_user_id and device.get("user_id") == owner_user_id)
    if not (is_admin or is_owner):
        raise HTTPException(status_code=403, detail="No autorizado para compartir esta carpeta")

    target_user_id = data.user_id.strip()
    if not target_user_id:
        raise HTTPException(status_code=400, detail="user_id inválido")

    if not entry:
        entry = {"owner_user_id": device.get("user_id") or "admin", "shared_with": []}
    shared_with = list(entry.get("shared_with") or [])
    if data.share:
        auth.grant_folder_to_user(target_user_id, folder_name)
        if target_user_id not in shared_with:
            shared_with.append(target_user_id)
    else:
        auth.revoke_folder_from_user(target_user_id, folder_name)
        shared_with = [u for u in shared_with if u != target_user_id]
    entry["shared_with"] = shared_with
    owners[folder_name] = entry
    _save_folder_owners(owners)
    log_audit("SHARE_FOLDER" if data.share else "UNSHARE_FOLDER", folder_path, device)
    return {"folder": folder_name, "shared_with": shared_with}

def _carpeta_item(item, saved_path):
    try:
        ctx = item.get("context") if hasattr(item, "get") else None
        if isinstance(ctx, str) and ctx.strip():
            return ctx
        rel = Path(saved_path).relative_to(STORAGE_DIR)
        parts = rel.parts
        if len(parts) < 2:
            return "root"
        if parts[0] == "uploaded_files":
            if len(parts) < 3:
                return "root"
            if len(parts[1]) == 4 and parts[1].isascii() and parts[1].isdigit():
                return "root"
            return parts[1]
        return parts[0]
    except Exception:
        return "root"

def _carpeta_de_ruta_media(target_path: Path, base_dir: Path) -> str:
    try:
        rel = target_path.relative_to(base_dir)
        parts = rel.parts
        if len(parts) < 2:
            return "root"
        if parts[0] == "uploaded_files":
            if len(parts) < 3:
                return "root"
            if len(parts[1]) == 4 and parts[1].isascii() and parts[1].isdigit():
                return "root"
            return parts[1]
        return parts[0]
    except Exception:
        return "root"


@app.get("/api/items")
async def get_items(
    x_device_token: Optional[str] = Header(None),
    limit: Optional[int] = Query(None, ge=1, le=500),
    offset: int = Query(0, ge=0),
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None)
):
    import os
    from fastapi.responses import JSONResponse

    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")

    metadata_cache.refresh_if_changed()
    items_dict = getattr(metadata_cache, "_cache", {})

    role = device.get("role")
    allowed_folders = device.get("allowed_folders", [])

    filtered_items = []
    for item_id, item_data in items_dict.items():
        if not isinstance(item_data, dict):
            continue

        item = item_data
        
        saved_path_str = item.get("saved_path")
        if not saved_path_str:
            continue
        saved_path = Path(saved_path_str)
        if not saved_path.exists():
            continue

        folder_name = _carpeta_item(item, saved_path)

        if not _puede_ver_carpeta(device, folder_name):
            continue

        if not item.get("id"):
            item["id"] = hashlib.md5(item.get("saved_path", "unknown").encode()).hexdigest()
        if not item.get("name"):
            item["name"] = item.get("suggested_filename") or saved_path.name
        if not item.get("timestamp"):
            item["timestamp"] = item.get("received_at") or "1970-01-01T00:00:00Z"
        if "context" not in item:
            item["context"] = "root"

        ts = item.get("timestamp", "")
        if desde and ts < desde:
            continue
        if hasta and ts >= hasta:
            continue

        filtered_items.append(item)

    filtered_items.sort(
        key=lambda x: (x.get("timestamp", ""), x.get("id", "")),
        reverse=True
    )

    total = len(filtered_items)

    if limit is not None:
        page_items = filtered_items[offset : offset + limit]
    else:
        page_items = filtered_items[offset:]

    gps_changed = False

    for item in page_items:
        try:
            p = Path(item["saved_path"])
            if 'gps' not in item and not item.get('gps_scanned', False):
                coords = extract_gps(p)
                item["gps"] = coords
                item["gps_scanned"] = True
                gps_changed = True

            try:
                rel_safe = p.relative_to(SAFE_STORAGE_DIR)
                item["web_path"] = str(rel_safe).replace(chr(92), "/")
            except ValueError:
                try:
                    rel_base = p.relative_to(BASE_DIR)
                    item["web_path"] = str(rel_base).replace(chr(92), "/")
                except ValueError:
                    item["web_path"] = p.name
        except Exception:
            continue

    if gps_changed:
        try:
            meta_path = Path(META_LOG)
            tmp_path = meta_path.with_suffix(meta_path.suffix + ".tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                for val in metadata_cache._cache.values():
                    f.write(json.dumps(val, ensure_ascii=False) + "\n")
            os.replace(tmp_path, meta_path)
        except Exception:
            pass

    headers = {
        "X-Total-Count": str(total),
        "X-Offset": str(offset),
        "X-Limit": str(limit) if limit is not None else str(total)
    }

    return JSONResponse(content=page_items, headers=headers)

_map_places_lock = threading.Lock()  # protege lectura/escritura de nombres de lugares (tarea 96)


class PlaceNameRequest(BaseModel):
    """Petición para nombrar o borrar el nombre de un lugar frecuente (tarea 96)."""
    nombre: str


def _items_mapa_visibles(
    device: dict,
    carpeta: Optional[str] = None,
    persona: Optional[str] = None,
    desde: Optional[str] = None,
    hasta: Optional[str] = None,
) -> list:
    """Devuelve copias de los ítems con GPS válido visibles para el dispositivo (tarea 96)."""
    role = device.get("role")
    if persona and persona != device.get("user_id") and role != "admin":
        return []

    metadata_cache.refresh_if_changed()
    items_dict = getattr(metadata_cache, "_cache", {})
    allowed_folders = device.get("allowed_folders", [])

    visibles = []
    for item in items_dict.values():
        if not isinstance(item, dict):
            continue

        saved_path_str = item.get("saved_path")
        if not saved_path_str:
            continue
        saved_path = Path(saved_path_str)
        if not saved_path.exists():
            continue

        folder_name = _carpeta_item(item, saved_path)
        if not _puede_ver_carpeta(device, folder_name):
            continue
        if carpeta and folder_name != carpeta:
            continue
        if persona and item.get("owner") != persona:
            continue

        ts = item.get("timestamp") or item.get("received_at") or ""
        if desde and ts < desde:
            continue
        if hasta and ts >= hasta:
            continue

        if not gps_valido(item.get("gps")):
            continue

        copia = dict(item)
        if not copia.get("id"):
            copia["id"] = hashlib.md5(saved_path_str.encode()).hexdigest()
        copia["context"] = folder_name
        visibles.append(copia)

    return visibles


def _ruta_nombres_lugares() -> Path:
    """Ruta dinámica al fichero de nombres de lugares frecuentes (tarea 96)."""
    return Path(SAFE_STORAGE_DIR) / "map_places.json"


def _nombres_lugares(owner: str) -> dict:
    """Carga el mapa {place_id: nombre} del propietario de forma tolerante a fallos (tarea 96)."""
    ruta = _ruta_nombres_lugares()
    if not ruta.exists():
        return {}
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        owner_map = data.get(owner)
        if not isinstance(owner_map, dict):
            return {}
        return {k: v for k, v in owner_map.items() if isinstance(k, str) and isinstance(v, str)}
    except Exception:
        return {}


def _guardar_nombre_lugar(owner: str, place_id: str, nombre: str) -> None:
    """Guarda o elimina de forma atómica el nombre de un lugar para el propietario (tarea 96)."""
    with _map_places_lock:
        ruta = _ruta_nombres_lugares()
        data = {}
        if ruta.exists():
            try:
                with open(ruta, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                data = {}

        owner_map = data.get(owner)
        owner_map = dict(owner_map) if isinstance(owner_map, dict) else {}

        if nombre:
            owner_map[place_id] = nombre
            data[owner] = owner_map
        else:
            owner_map.pop(place_id, None)
            if owner_map:
                data[owner] = owner_map
            else:
                data.pop(owner, None)

        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = ruta.with_suffix(ruta.suffix + ".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, ruta)


@app.get("/api/map/clusters")
async def get_map_clusters(
    zoom: int = Query(10, ge=0, le=18),
    carpeta: Optional[str] = Query(None),
    persona: Optional[str] = Query(None),
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    bbox: Optional[str] = Query(None),
    x_device_token: Optional[str] = Header(None),
):
    """Devuelve clusters espaciales de ítems geolocalizados filtrados (tarea 96)."""
    device = _require_device(x_device_token)

    bounds = None
    if bbox is not None:
        parts = bbox.split(",")
        if len(parts) != 4:
            raise HTTPException(status_code=400, detail="bbox no válido")
        try:
            min_lon, min_lat, max_lon, max_lat = (float(p.strip()) for p in parts)
        except ValueError:
            raise HTTPException(status_code=400, detail="bbox no válido")
        if any(v != v or abs(v) == float("inf") for v in (min_lon, min_lat, max_lon, max_lat)):
            raise HTTPException(status_code=400, detail="bbox no válido")
        if min_lon > max_lon or min_lat > max_lat:
            raise HTTPException(status_code=400, detail="bbox no válido")
        bounds = (min_lon, min_lat, max_lon, max_lat)

    items = _items_mapa_visibles(device, carpeta=carpeta, persona=persona, desde=desde, hasta=hasta)
    if bounds is not None:
        min_lon, min_lat, max_lon, max_lat = bounds
        items = [
            it for it in items
            if min_lon <= float(it["gps"]["lon"]) <= max_lon
            and min_lat <= float(it["gps"]["lat"]) <= max_lat
        ]

    clusters = agrupar_clusters(items, zoom)
    return {
        "zoom": zoom,
        "total_items": len(items),
        "total_clusters": len(clusters),
        "clusters": clusters,
    }


@app.get("/api/map/places")
async def get_map_places(
    min_items: int = Query(5, ge=1, le=1000),
    carpeta: Optional[str] = Query(None),
    persona: Optional[str] = Query(None),
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    x_device_token: Optional[str] = Header(None),
):
    """Lista los lugares frecuentes con los nombres guardados del propietario (tarea 96)."""
    device = _require_device(x_device_token)
    owner = _owner_de(device) or str(device.get("id") or "anon")
    items = _items_mapa_visibles(device, carpeta=carpeta, persona=persona, desde=desde, hasta=hasta)
    return {"places": lugares_frecuentes(items, _nombres_lugares(owner), min_items=min_items)}


@app.put("/api/map/places/{place_id}")
async def update_map_place_name(
    place_id: str,
    body: PlaceNameRequest,
    x_device_token: Optional[str] = Header(None),
):
    """Asigna o elimina el nombre personalizado de un lugar frecuente (tarea 96)."""
    device = _require_device(x_device_token)
    if not re.fullmatch(r"lugar_-?\d+_-?\d+", place_id):
        raise HTTPException(status_code=400, detail="place_id no válido")

    nombre = body.nombre.strip()
    if len(nombre) > 80:
        raise HTTPException(status_code=400, detail="Nombre demasiado largo")

    owner = _owner_de(device) or str(device.get("id") or "anon")
    _guardar_nombre_lugar(owner, place_id, nombre)
    return {"id": place_id, "nombre": nombre or None}


@app.get("/api/map/trips")
async def get_map_trips(
    carpeta: Optional[str] = Query(None),
    persona: Optional[str] = Query(None),
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    x_device_token: Optional[str] = Header(None),
):
    """Deduce viajes a partir de los ítems geolocalizados visibles (tarea 96)."""
    device = _require_device(x_device_token)
    items = _items_mapa_visibles(device, carpeta=carpeta, persona=persona, desde=desde, hasta=hasta)
    return {"trips": deducir_viajes(items)}


@app.get("/api/items/{item_id}/info")
async def get_item_info(item_id: str, x_device_token: Optional[str] = Header(None)):
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")

    item_meta = metadata_cache.get_item(item_id)
    if not item_meta:
        raise HTTPException(status_code=404, detail="Item not found in cache")
    role = device.get("role", "user")
    allowed_folders = device.get("allowed_folders", [])
    item_folder = _carpeta_item(item_meta, item_meta.get("saved_path", ""))
    if not _puede_ver_carpeta(device, item_folder):
        raise HTTPException(status_code=403, detail="No permission to view this item")
        
    saved_path_str = item_meta.get("saved_path")
    orig_path = Path(saved_path_str)
    if not orig_path.exists():
        raise HTTPException(status_code=404, detail="Original file missing")
        
    info = {
        "id": item_id,
        "name": orig_path.name,
        "size": orig_path.stat().st_size,
        "gps": None,
        "timestamp": item_meta.get("timestamp")
    }
    
    # Always try a fresh extraction of ACTUAL METADATA to ensure the most accurate date is shown
    fresh_ts = extract_metadata_timestamp(orig_path)
    meta_modified = False
    
    if fresh_ts and fresh_ts != item_meta.get("timestamp"):
        item_meta["timestamp"] = fresh_ts
        meta_modified = True
        
    if "gps" not in item_meta and not item_meta.get("gps_scanned", False):
        gps_data = extract_gps(orig_path)
        item_meta["gps"] = gps_data
        item_meta["gps_scanned"] = True
        meta_modified = True
        
    if meta_modified:
        metadata_cache.update(item_meta)
        try:
            remaining_lines = []
            with open(META_LOG, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        m = json.loads(line)
                        if m.get("id") == item_id:
                            m["timestamp"] = item_meta["timestamp"]
                            m["gps"] = item_meta.get("gps")
                            m["gps_scanned"] = True
                            remaining_lines.append(json.dumps(m) + "\n")
                        else:
                            remaining_lines.append(line)
            with open(META_LOG, "w", encoding="utf-8") as f:
                f.writelines(remaining_lines)
        except:
            pass
            
    info["timestamp"] = item_meta.get("timestamp")
    info["gps"] = item_meta.get("gps")
    
    return info

@app.put("/api/items/{item_id}/gps")
async def update_item_gps(item_id: str, data: LocationUpdate, x_device_token: Optional[str] = Header(None)):
    """Updates the GPS location of an item in the metadata DB and physical file (if supported)."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")

    item_meta = metadata_cache.get_item(item_id)
    if not item_meta:
        raise HTTPException(status_code=404, detail="Item not found")

    if not _puede_gestionar(device, item_meta):
        raise HTTPException(status_code=403, detail="No permission to edit this item")

    # Update in memory cache
    item_meta["gps"] = {"lat": data.lat, "lon": data.lon}
    item_meta["gps_scanned"] = True
    metadata_cache.update(item_meta)

    # Rewrite the whole log file safely
    try:
        remaining_lines = []
        with open(META_LOG, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    m = json.loads(line)
                    if m.get("id") == item_id:
                        m["gps"] = item_meta["gps"]
                        m["gps_scanned"] = True
                    remaining_lines.append(json.dumps(m) + "\n")
        with open(META_LOG, "w", encoding="utf-8") as f:
            f.writelines(remaining_lines)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to save metadata: {e}")

    # Try to update physical EXIF if supported
    saved_path_str = item_meta.get("saved_path")
    if saved_path_str:
        file_path = Path(saved_path_str)
        if file_path.exists():
            update_physical_gps(file_path, data.lat, data.lon)

    return {"status": "success", "gps": item_meta["gps"]}


@app.get("/api/system/status")
async def get_system_status(x_device_token: Optional[str] = Header(None)):
    """Returns disk usage, RAM, and CPU info. Requires a linked device;
    the storage path is only disclosed to admins (tarea 31)."""
    device = _require_device(x_device_token)
    try:
        # Disk usage for the storage directory
        # If it doesn't exist, use the directory containing it
        check_path = STORAGE_DIR if STORAGE_DIR.exists() else STORAGE_DIR.parent
        usage = shutil.disk_usage(check_path)
        
        # CPU & RAM
        cpu_pct = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory()

        # Vault specific stats
        file_count = 0
        total_size = 0
        if STORAGE_DIR.exists():
            for p in STORAGE_DIR.rglob("*"):
                if p.is_file() and not any(part in p.parts for part in ["_tmp", ".cache"]):
                    file_count += 1
                    total_size += p.stat().st_size

        return {
            "disk": {
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": (usage.used / usage.total) * 100 if usage.total > 0 else 0
            },
            "ram": {
                "total": ram.total,
                "used": ram.used,
                "free": ram.available,
                "percent": ram.percent
            },
            "cpu": {
                "percent": cpu_pct
            },
            "vault": {
                "file_count": file_count,
                "total_size": total_size,
                **({"storage_path": str(STORAGE_DIR)}
                   if device.get("role") == "admin" else {})
            },
            "status": "healthy"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/system/logs")
async def get_logs(lines: int = 50,
                   x_device_token: Optional[str] = Header(None)):
    """Returns the last N lines of the metadata log. Admin only: the
    log carries activity and locations (tarea 31)."""
    _require_admin(x_device_token)
    lines = max(1, min(lines, 500))
    if not META_LOG.exists():
        return []

    try:
        raw_lines = [
            line
            for line in META_LOG.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        return [json.loads(line) for line in raw_lines[-lines:]]
    except Exception as e:
        return [{"error": str(e)}]

_ALLOWED_CONFIG_KEYS = {
    "STORAGE_DIR",
    "API_PORT",
    "ALLOW_COMPRESSED_PHOTOS",
    "ENABLE_REMOTE_ACCESS",
}
_BOOL_CONFIG_KEYS = {"ALLOW_COMPRESSED_PHOTOS", "ENABLE_REMOTE_ACCESS"}


@app.get("/api/config")
async def get_config(x_device_token: Optional[str] = Header(None)):
    """Returns the current relevant environment variables. Admin only
    (tarea 31)."""
    _require_admin(x_device_token)
    return {
        "STORAGE_DIR": os.getenv("STORAGE_DIR", ""),
        "API_PORT": os.getenv("API_PORT", "8001"),
        "ALLOW_COMPRESSED_PHOTOS": os.getenv("ALLOW_COMPRESSED_PHOTOS", "true"),
        "ENABLE_REMOTE_ACCESS": os.getenv("ENABLE_REMOTE_ACCESS", "false"),
    }

@app.post("/api/config")
async def update_config(update: ConfigUpdate,
                        x_device_token: Optional[str] = Header(None)):
    """Updates a value in the .env file. Admin only and limited to an
    allowlist of keys with validated values (tarea 31): arbitrary keys
    could inject tokens or URLs into the process environment."""
    _require_admin(x_device_token)
    key = update.key
    value = update.value

    if key not in _ALLOWED_CONFIG_KEYS:
        raise HTTPException(status_code=400,
                            detail=f"Clave no permitida: {key}")

    if key == "API_PORT":
        if not (value.isascii() and value.isdigit()
                and 1 <= int(value) <= 65535):
            raise HTTPException(
                status_code=400,
                detail="API_PORT debe ser un entero entre 1 y 65535")
    elif key in _BOOL_CONFIG_KEYS:
        if value not in ("true", "false"):
            raise HTTPException(
                status_code=400,
                detail=f"{key} debe ser 'true' o 'false'")
    elif key == "STORAGE_DIR":
        if not value.strip() or "\n" in value or "\r" in value:
            raise HTTPException(
                status_code=400,
                detail="STORAGE_DIR no puede estar vacío ni contener "
                       "saltos de línea")

    try:
        set_key(str(ENV_PATH), key, value)
        # Update current process environment
        os.environ[key] = value
        return {"status": "success", "message": f"Updated {key}"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# --- AUTH ENDPOINTS ---

from urllib.parse import quote
from fastapi import Request

_auth_failures = {}
_auth_blocked_until = {}


def _public_base_url() -> str:
    public_url = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
    if public_url:
        return public_url
    port = int(os.getenv("API_PORT", "8001"))
    return f"http://{get_local_ip()}:{port}"


def _auth_limit(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _client_ip(request: Request) -> str:
    return request.client.host if request.client and request.client.host else "unknown"


def _auth_rate_check(request: Request) -> None:
    ip = _client_ip(request)
    now = time.time()
    blocked_until = _auth_blocked_until.get(ip, 0.0)
    if blocked_until > now:
        raise HTTPException(status_code=429, detail="Demasiados intentos")
    if blocked_until:
        _auth_blocked_until.pop(ip, None)
    window = _auth_limit("VAULT_AUTH_WINDOW_SECONDS", 300)
    cutoff = now - window
    recent = [t for t in _auth_failures.get(ip, []) if t >= cutoff]
    if recent:
        _auth_failures[ip] = recent
    else:
        _auth_failures.pop(ip, None)


def _auth_rate_fail(request: Request, endpoint: str) -> None:
    ip = _client_ip(request)
    now = time.time()
    window = _auth_limit("VAULT_AUTH_WINDOW_SECONDS", 300)
    max_attempts = _auth_limit("VAULT_AUTH_MAX_ATTEMPTS", 10)
    block_seconds = _auth_limit("VAULT_AUTH_BLOCK_SECONDS", 900)
    cutoff = now - window
    recent = [t for t in _auth_failures.get(ip, []) if t >= cutoff]
    recent.append(now)
    _auth_failures[ip] = recent
    if len(recent) >= max_attempts:
        _auth_blocked_until[ip] = now + block_seconds
    try:
        entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            "action": "auth_rejected",
            "ip": ip,
            "endpoint": endpoint,
        }
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def _auth_rate_ok(request: Request) -> None:
    ip = _client_ip(request)
    _auth_failures.pop(ip, None)
    _auth_blocked_until.pop(ip, None)


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/auth/request")
async def request_pairing(recovery: Optional[str] = Query(None)):
    """Generates a Master PIN for the mobile app to link. Only allowed if no admin exists or via recovery token."""
    is_recovery = False
    if recovery and RECOVERY_FILE.exists():
        if recovery == RECOVERY_FILE.read_text().strip():
            is_recovery = True

    if auth.get_admins_count() > 0 and not is_recovery:
        raise HTTPException(status_code=403, detail="Admin already registered. Use App to invite.")

    pin = auth.generate_pin(role="admin", allowed_folders=["*"])
    return {
        "pin": pin,
        "url": _public_base_url(),
        "expires_in": 300,
        "recovered": is_recovery,
    }


class InviteRequest(BaseModel):
    folders: List[str]
    name: Optional[str] = None
    expires_minutes: Optional[int] = 60
    user_id: Optional[str] = None


@app.post("/api/auth/invite")
async def create_invite(data: InviteRequest, x_device_token: Optional[str] = Header(None)):
    """Creates a P2P invite for a standard user to a specific folder (Admin only)."""
    _require_admin(x_device_token)
    try:
        invite = auth.create_invite(
            name=data.name,
            allowed_folders=data.folders,
            role="standard",
            expires_minutes=data.expires_minutes or 60,
            user_id=data.user_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if invite.get("private_folder"):
        (STORAGE_DIR / "uploaded_files" / invite["private_folder"]).mkdir(parents=True, exist_ok=True)
    url = _public_base_url()
    token = invite["invite_token"]
    return {
        "pin": invite["pin"],
        "url": url,
        "expires_in": invite["expires_in"],
        "folders": invite.get("allowed_folders", data.folders),
        "name": invite.get("name"),
        "invite_token": token,
        "invite_url": f"{url}/connect#invite={token}",
        "deep_link": f"vault-mobile://connect?url={quote(url, safe='')}&invite={token}",
        "user_id": invite.get("user_id"),
        "private_folder": invite.get("private_folder"),
    }


class ExchangeRequest(BaseModel):
    invite_token: str
    device_name: Optional[str] = None


@app.post("/api/auth/exchange")
async def exchange_invite(request: Request, data: ExchangeRequest):
    """Exchanges an invite token for a permanent device token."""
    _auth_rate_check(request)
    token = auth.redeem_invite(invite_token=data.invite_token, device_name=data.device_name)
    if not token:
        _auth_rate_fail(request, "/api/auth/exchange")
        raise HTTPException(status_code=401, detail="Invitación no válida")
    _auth_rate_ok(request)
    device = auth.get_device_info(token) or {}
    return {
        "token": token,
        "role": device.get("role", "standard"),
        "allowed_folders": device.get("allowed_folders", []),
        "name": device.get("name"),
        "user_id": device.get("user_id"),
        "private_folder": device.get("private_folder"),
    }


class VerifyRequest(BaseModel):
    pin: str
    device_name: Optional[str] = None


@app.post("/api/auth/verify")
async def verify_pairing(request: Request, data: VerifyRequest):
    """Verifies a PIN and returns a permanent device token."""
    _auth_rate_check(request)
    token = auth.redeem_invite(pin=data.pin, device_name=data.device_name) or auth.verify_pin(
        data.pin, device_name=data.device_name
    )
    if not token:
        _auth_rate_fail(request, "/api/auth/verify")
        raise HTTPException(status_code=401, detail="Invalid or expired PIN")
    _auth_rate_ok(request)
    return {"token": token}


@app.get("/api/auth/me")
async def get_me(x_device_token: Optional[str] = Header(None)):
    """Returns the current user role and allowed folders."""
    device = _require_device(x_device_token)
    return {
        "role": device.get("role", "standard"),
        "allowed_folders": device.get("allowed_folders", []),
        "name": device.get("name"),
        "id": device.get("id"),
        "user_id": device.get("user_id"),
        "private_folder": device.get("private_folder"),
    }


@app.get("/api/auth/devices")
async def list_devices(x_device_token: Optional[str] = Header(None)):
    _require_admin(x_device_token)
    return {"devices": auth.list_devices()}


@app.delete("/api/auth/devices/{device_id}")
async def delete_device(device_id: str, x_device_token: Optional[str] = Header(None)):
    _require_admin(x_device_token)
    if not auth.revoke_device(device_id):
        raise HTTPException(status_code=404, detail="Device not found")
    return {"revoked": True}


@app.post("/api/auth/devices/revoke-others")
async def revoke_other_devices(x_device_token: Optional[str] = Header(None)):
    device = _require_admin(x_device_token)
    revoked = auth.revoke_other_devices(x_device_token)
    return {"revoked": revoked, "kept_id": device.get("id")}


class DeviceFoldersRequest(BaseModel):
    folders: List[str]


@app.patch("/api/auth/devices/{device_id}/folders")
async def update_device_folders(
    device_id: str,
    data: DeviceFoldersRequest,
    x_device_token: Optional[str] = Header(None),
):
    _require_admin(x_device_token)
    res = auth.update_device_folders(device_id, data.folders)
    if res is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"device": res}


@app.get("/api/auth/users")
async def list_users(x_device_token: Optional[str] = Header(None)):
    _require_device(x_device_token)
    return {"users": auth.list_users()}


@app.delete("/api/auth/users/{user_id}/devices")
async def revoke_user_devices(user_id: str, x_device_token: Optional[str] = Header(None)):
    _require_admin(x_device_token)
    return {"revoked": auth.revoke_user_devices(user_id)}


@app.get("/api/auth/qr")
async def get_pairing_qr():
    """Returns a QR code image for mobile pairing."""
    import qrcode
    from fastapi.responses import Response

    # Request a new PIN/Session
    pin_data = await request_pairing()
    qr_content = json.dumps({
        "url": pin_data["url"],
        "pin": pin_data["pin"]
    })

    # Generate QR
    qr = qrcode.QRCode(version=1, box_size=10, border=1)
    qr.add_data(qr_content)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")

    img_byte_arr = io.BytesIO()
    img.save(img_byte_arr, format='PNG')
    img_byte_arr.seek(0)

    return Response(content=img_byte_arr.getvalue(), media_type="image/png")

# --- MEDIA & UPLOAD ---

_BLOCKED_MEDIA_NAMES = {"metadata.jsonl", "audit.log"}


def _resolve_media_path(path: str) -> Optional[Path]:
    """Ruta de media segura (tarea 31): solo dentro de SAFE_STORAGE_DIR,
    sin partes ocultas (.vault/.cache/.upload_chunks) ni ficheros
    internos. Antes también se aceptaba BASE_DIR, lo que permitía leer
    el .env o el código con cualquier token de dispositivo."""
    if not path or "\x00" in path:
        return None
    try:
        base = SAFE_STORAGE_DIR.resolve()
        target = (base / path).resolve()
        rel = target.relative_to(base)
    except (ValueError, OSError, RuntimeError):
        return None
    if not rel.parts or any(part.startswith(".") for part in rel.parts):
        return None
    if target.name in _BLOCKED_MEDIA_NAMES:
        return None
    if not target.is_file():
        return None
    return target


@app.get("/api/media/thumbnail/{item_id}")
async def get_thumbnail(
    item_id: str,
    background_tasks: BackgroundTasks,
    x_device_token: Optional[str] = Header(None),
    token: Optional[str] = Query(None)
):
    """Returns a cached or generated thumbnail for an image (optimized WebP)."""
    # Auth required (tarea 31): header or ?token= for <img>/<video>
    # clients that cannot set headers. Before, validation was
    # optional and its result ignored, so thumbnails were public.
    device = _require_device(x_device_token or token)
    item = metadata_cache.get_item(item_id)
    if item is not None:
        carpeta = _carpeta_item(item, item.get("saved_path", ""))
        if not _puede_ver_carpeta(device, carpeta):
            raise HTTPException(status_code=403,
                                detail="Acceso denegado")
    try:
        # 1. Instant RAM search
        saved_path_str = metadata_cache.get_path(item_id)
        if not saved_path_str:
            print(f"[THUMB_DEBUG] ID not found in RAM cache: {item_id}")
            raise HTTPException(status_code=404, detail="Item not in cache")

        orig_path = Path(saved_path_str)
        if not orig_path.exists():
            print(f"[THUMB_DEBUG] Original file no longer exists: {saved_path_str}")
            raise HTTPException(status_code=404, detail="Original file missing")

        # 2. Check if it already exists on disk (searching multiple extensions)
        thumb_path_webp = CACHE_DIR / f"{item_id}.webp"
        thumb_path_jpg = CACHE_DIR / f"{item_id}.jpg"

        if thumb_path_webp.exists():
            return FileResponse(thumb_path_webp, headers={"Cache-Control": "private, max-age=86400"})
        if thumb_path_jpg.exists():
            return FileResponse(thumb_path_jpg, headers={"Cache-Control": "private, max-age=86400"})

        # Generación reutilizable (tarea 32): la misma que usa la
        # pre-generación tras subida y el worker de arranque, en hilo
        # para no bloquear el bucle y con semáforo de CPU.
        async with thumb_semaphore:
            thumb_path = await asyncio.to_thread(
                _generate_thumbnail, item_id, orig_path)
        if thumb_path is not None:
            return FileResponse(
                thumb_path,
                headers={"Cache-Control": "private, max-age=86400"})
        raise HTTPException(status_code=404, detail="Thumbnail could not be generated")
    except HTTPException as he:
        raise he
    except Exception as e:
        print(f"Thumbnail error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/media/file/{path:path}")
async def get_media_file(path: str, x_device_token: Optional[str] = Header(None), token: Optional[str] = Query(None)):
    """Serves a media file with device token validation (via header
    or query parameter, for <img>/<video> compatibility). The path
    must resolve inside the storage directory (tarea 31)."""
    device = _require_device(x_device_token or token)
    target_file = _resolve_media_path(path)
    if not target_file:
        raise HTTPException(status_code=404,
                            detail="File not found or access denied")
    carpeta = _carpeta_de_ruta_media(target_file, SAFE_STORAGE_DIR.resolve())
    if not _puede_ver_carpeta(device, carpeta):
        raise HTTPException(status_code=403, detail="Acceso denegado")
    return FileResponse(target_file)

@app.post("/api/upload")
async def upload_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...), 
    context: str = Form("root"),
    original_date: Optional[str] = Form(None),
    filename: Optional[str] = Form(None),
    gps_lat: Optional[float] = Form(None), # Tarea 44
    gps_lon: Optional[float] = Form(None), # Tarea 44
    x_device_token: Optional[str] = Header(None)
):
    """Securely uploads a file from the mobile app."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    owner = _owner_de(device)
    
    # Check permission for the targeted folder
    if not _puede_ver_carpeta(device, context):
        raise HTTPException(status_code=403, detail="No permission to upload to this folder")
        
    try:
        import secrets
        import time
        from datetime import datetime
        
        # New structure: uploaded_files/
        base_upload = STORAGE_DIR / "uploaded_files"
        
        if context == "root":
            # Date based: uploaded_files/YYYY/MM
            now = datetime.now()
            save_folder = base_upload / str(now.year) / f"{now.month:02d}"
        else:
            # Named folder: uploaded_files/named_folder
            save_folder = base_upload / context
            
        save_folder.mkdir(parents=True, exist_ok=True)
        
        provided_name = filename or getattr(file, "filename", None)
        safe_filename = Path(provided_name).name if provided_name else None
        if not safe_filename:
            safe_filename = f"upload_{int(time.time())}.bin"
            
        file_path = save_folder / safe_filename
        if file_path.exists():
            file_path = save_folder / f"{int(time.time())}_{safe_filename}"
            
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        # Ingesta compartida con el bot (tarea 30): deduplicacion
        # SHA-256 contra el mismo HashIndex y misma fecha/GPS. Si ya
        # existia (p. ej. subido por Telegram), no se guarda de nuevo
        # ni se crea registro: se devuelve el item existente.
        result = register_saved_file(
            file_path, hash_index,
            content_type=file.content_type,
            original_date=original_date,
            filename_hint=safe_filename,
            gps_fallback={"lat": gps_lat, "lon": gps_lon} if gps_lat is not None and gps_lon is not None else None, # Tarea 44
            context=context,
            owner=owner,
        )
        if result.is_duplicate:
            existing = metadata_cache.find_by_path(result.existing_path)
            log_audit("UPLOAD_DUPLICATE", Path(result.existing_path), device)
            return {
                "status": "success",
                "id": existing.get("id") if existing else None,
                "duplicate": True,
                "fallback_used": False,
                "timestamp": existing.get("timestamp") if existing else None,
            }
        item = build_metadata_record(
            item_id=secrets.token_hex(8),
            name=file.filename,
            saved_path=file_path,
            source="mobile",
            context=context,
            result=result,
            owner=owner,
        )
        with open(META_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(item) + "\n")

        # Sync RAM Cache
        metadata_cache.update(item)
        background_tasks.add_task(_pre_generate_one, item["id"])

        update_folder_meta(context)
            
        # Log Audit
        log_audit("UPLOAD", file_path, device)
            
        return {"status": "success", "id": item["id"], "duplicate": False, "fallback_used": result.fallback_used, "timestamp": result.timestamp}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class ChunkInitRequest(BaseModel):
    filename: str
    total_size: int
    chunk_size: int
    total_chunks: int
    context: str = "root"
    original_date: Optional[str] = None
    gps_lat: Optional[float] = None # Tarea 44
    gps_lon: Optional[float] = None # Tarea 44

class ChunkCompleteRequest(BaseModel):
    upload_id: str

class ChunkCancelRequest(BaseModel):
    upload_id: str

def _verificar_sesion_chunk(device, session_data):
    sid = session_data.get("device_id")
    if sid and device.get("role") != "admin" and device.get("id") != sid:
        raise HTTPException(status_code=403, detail="La sesión de subida pertenece a otro dispositivo")

@app.post("/api/upload/chunk/init")
async def init_chunk_upload(
    req: ChunkInitRequest,
    x_device_token: Optional[str] = Header(None)
):
    """Initializes a chunked upload session for large files."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    
    if not _puede_ver_carpeta(device, req.context):
        raise HTTPException(status_code=403, detail="No permission to upload to this folder")

    if req.total_chunks <= 0 or req.total_size <= 0:
        raise HTTPException(status_code=400, detail="Invalid total_chunks or total_size")

    import secrets
    upload_id = secrets.token_hex(16)
    session_dir = CHUNKS_DIR / upload_id
    session_dir.mkdir(parents=True, exist_ok=True)
    
    now = time.time()
    session_data = {
        "upload_id": upload_id,
        "filename": req.filename,
        "total_size": req.total_size,
        "chunk_size": req.chunk_size,
        "total_chunks": req.total_chunks,
        "context": req.context,
        "original_date": req.original_date,
        "gps_lat": req.gps_lat, # Tarea 44
        "gps_lon": req.gps_lon, # Tarea 44
        "created_at": now,
        "last_activity": now,
        "user": device.get("name", "unknown_device"),
        "role": role,
        "device_id": device.get("id"),
        "owner": _owner_de(device)
    }
    with open(session_dir / "session.json", "w", encoding="utf-8") as f:
        json.dump(session_data, f)
        
    return {
        "status": "ok",
        "upload_id": upload_id,
        "total_chunks": req.total_chunks,
        "chunk_size": req.chunk_size
    }

@app.post("/api/upload/chunk")
async def upload_chunk(
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    chunk: UploadFile = File(...),
    x_device_token: Optional[str] = Header(None)
):
    """Receives and stores a single chunk of a chunked upload."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    session_dir = CHUNKS_DIR / upload_id
    session_file = session_dir / "session.json"
    if not session_dir.exists() or not session_file.exists():
        raise HTTPException(status_code=404, detail="Upload session not found or expired")
        
    try:
        with open(session_file, "r", encoding="utf-8") as f:
            session_data = json.load(f)

        _verificar_sesion_chunk(device, session_data)
            
        total_chunks = session_data.get("total_chunks", 0)
        if chunk_index < 0 or chunk_index >= total_chunks:
            raise HTTPException(status_code=400, detail=f"Chunk index {chunk_index} out of range (0-{total_chunks-1})")
            
        chunk_path = session_dir / f"chunk_{chunk_index}"
        with open(chunk_path, "wb") as buffer:
            shutil.copyfileobj(chunk.file, buffer)
            
        # Update last_activity
        session_data["last_activity"] = time.time()
        with open(session_file, "w", encoding="utf-8") as f:
            json.dump(session_data, f)
            
        return {"status": "ok", "chunk_index": chunk_index}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error saving chunk: {e}")

@app.post("/api/upload/chunk/status")
async def chunk_upload_status(
    req: ChunkCompleteRequest,
    x_device_token: Optional[str] = Header(None),
):
    """Tarea 43: trozos ya recibidos de una sesion, para reanudar un video
    grande sin empezar de cero. Solo cuentan trozos con el tamano esperado;
    uno truncado se vuelve a subir."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
    # upload_id es token_hex del servidor; nada de rutas arbitrarias.
    if not req.upload_id or any(c not in "0123456789abcdef" for c in req.upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload_id")
    session_dir = CHUNKS_DIR / req.upload_id
    session_file = session_dir / "session.json"
    if not session_dir.exists() or not session_file.exists():
        raise HTTPException(status_code=404, detail="Upload session not found or expired")
    with open(session_file, "r", encoding="utf-8") as f:
        session_data = json.load(f)
    _verificar_sesion_chunk(device, session_data)
    total_size = session_data.get("total_size", 0)
    chunk_size = session_data.get("chunk_size", 0)
    total_chunks = session_data.get("total_chunks", 0)
    received = []
    for i in range(total_chunks):
        chunk_file = session_dir / f"chunk_{i}"
        if not chunk_file.exists():
            continue
        esperado = min(chunk_size, total_size - i * chunk_size) if chunk_size else 0
        if esperado > 0 and chunk_file.stat().st_size == esperado:
            received.append(i)
    return {
        "status": "ok",
        "upload_id": req.upload_id,
        "filename": session_data.get("filename"),
        "total_size": total_size,
        "chunk_size": chunk_size,
        "total_chunks": total_chunks,
        "received_chunks": received,
    }

@app.post("/api/upload/chunk/complete")
async def complete_chunk_upload(
    req: ChunkCompleteRequest,
    background_tasks: BackgroundTasks,
    x_device_token: Optional[str] = Header(None)
):
    """Verifies and assembles all uploaded chunks into the final destination file."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    session_dir = CHUNKS_DIR / req.upload_id
    session_file = session_dir / "session.json"
    if not session_dir.exists() or not session_file.exists():
        raise HTTPException(status_code=404, detail="Upload session not found or expired")
        
    try:
        import secrets
        from datetime import datetime
        
        with open(session_file, "r", encoding="utf-8") as f:
            session_data = json.load(f)
            
        _verificar_sesion_chunk(device, session_data)
        
        total_chunks = session_data["total_chunks"]
        context = session_data.get("context", "root")
        allowed_folders = device.get("allowed_folders", [])
        if not _puede_ver_carpeta(device, context):
            raise HTTPException(status_code=403, detail="No permission to upload to this folder")
        owner = session_data.get("owner") or _owner_de(device)
        filename = session_data.get("filename", "upload.bin")
        original_date = session_data.get("original_date")
        gps_lat = session_data.get("gps_lat") # Tarea 44
        gps_lon = session_data.get("gps_lon") # Tarea 44
        
        # Verify all chunks are present
        for i in range(total_chunks):
            chunk_file = session_dir / f"chunk_{i}"
            if not chunk_file.exists():
                raise HTTPException(status_code=400, detail=f"Missing chunk {i} of {total_chunks}")
                
        # Determine target folder
        base_upload = STORAGE_DIR / "uploaded_files"
        if context == "root":
            now = datetime.now()
            save_folder = base_upload / str(now.year) / f"{now.month:02d}"
        else:
            save_folder = base_upload / context
        save_folder.mkdir(parents=True, exist_ok=True)
        
        safe_filename = Path(filename).name if filename else f"upload_{int(time.time())}.bin"
        file_path = save_folder / safe_filename
        if file_path.exists():
            file_path = save_folder / f"{int(time.time())}_{safe_filename}"
            
        # Assemble chunks sequentially into destination
        with open(file_path, "wb") as outfile:
            for i in range(total_chunks):
                chunk_file = session_dir / f"chunk_{i}"
                with open(chunk_file, "rb") as infile:
                    shutil.copyfileobj(infile, outfile, length=1024*1024)
                    
        # Ingesta compartida con el bot (tarea 30), igual que en
        # /api/upload: deduplicacion SHA-256 y fecha/GPS comunes.
        result = register_saved_file(
            file_path, hash_index,
            original_date=original_date,
            filename_hint=safe_filename,
            gps_fallback={"lat": gps_lat, "lon": gps_lon} if gps_lat is not None and gps_lon is not None else None, # Tarea 44
            context=context,
            owner=owner,
        )
        if result.is_duplicate:
            existing = metadata_cache.find_by_path(result.existing_path)
            log_audit("UPLOAD_DUPLICATE", Path(result.existing_path), device)
            shutil.rmtree(session_dir, ignore_errors=True)
            return {
                "status": "success",
                "id": existing.get("id") if existing else None,
                "duplicate": True,
                "fallback_used": False,
                "timestamp": existing.get("timestamp") if existing else None,
            }
        item = build_metadata_record(
            item_id=secrets.token_hex(8),
            name=Path(filename).name,
            saved_path=file_path,
            source="mobile_chunked",
            context=context,
            result=result,
            owner=owner,
        )
        with open(META_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(item) + "\n")

        metadata_cache.update(item)
        background_tasks.add_task(_pre_generate_one, item["id"])
        update_folder_meta(context)
        log_audit("UPLOAD_CHUNKED", file_path, device)
        
        # Clean up session directory immediately to free storage
        shutil.rmtree(session_dir, ignore_errors=True)
        
        return {"status": "success", "id": item["id"], "duplicate": False, "fallback_used": result.fallback_used, "timestamp": result.timestamp}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error completing chunked upload: {e}")

@app.post("/api/upload/chunk/cancel")
async def cancel_chunk_upload(
    req: ChunkCancelRequest,
    x_device_token: Optional[str] = Header(None)
):
    """Cancels a chunked upload and immediately cleans up all received chunks."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    # upload_id es token_hex del servidor; nada de rutas arbitrarias.
    if not req.upload_id or any(c not in "0123456789abcdef" for c in req.upload_id):
        raise HTTPException(status_code=400, detail="Invalid upload_id")
        
    session_dir = CHUNKS_DIR / req.upload_id
    if session_dir.exists():
        session_file = session_dir / "session.json"
        if session_file.exists():
            with open(session_file, "r", encoding="utf-8") as f:
                session_data = json.load(f)
            _verificar_sesion_chunk(device, session_data)
        shutil.rmtree(session_dir, ignore_errors=True)
        print(f"[CHUNKS] Upload session {req.upload_id} cancelled and cleaned up.")
    return {"status": "cancelled", "upload_id": req.upload_id}

@app.delete("/api/items/{item_id}")
async def delete_item(item_id: str, x_device_token: Optional[str] = Header(None)):
    """Deletes a file and its metadata (Admin o dueño)."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="No autorizado")

    if not META_LOG.exists():
        raise HTTPException(status_code=404, detail="Metadata log not found")

    target_item = None
    remaining_items = []
    
    try:
        # Read and find the item to delete
        with open(META_LOG, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    item = json.loads(line)
                    if item.get("id") == item_id:
                        target_item = item
                    else:
                        remaining_items.append(line)
        
        if not target_item:
            raise HTTPException(status_code=404, detail="Item not found")

        if not _puede_gestionar(device, target_item):
            raise HTTPException(status_code=403, detail="No permission to delete this item")

        # 1. Delete physical file
        p = Path(target_item["saved_path"])
        if p.exists():
            p.unlink()
            
        # 2. Delete thumbnails if they exist
        for ext in [".webp", ".jpg", ".jpeg"]:
            tp = CACHE_DIR / f"{item_id}{ext}"
            if tp.exists():
                tp.unlink()

        # 3. Rewrite metadata log
        with open(META_LOG, "w", encoding="utf-8") as f:
            f.writelines(remaining_items)

        # 4. Sync RAM Cache y olvidar el hash (resubida posible)
        metadata_cache.remove(item_id)
        hash_index.discard_path(p)
        
        if target_item.get("context"):
            update_folder_meta(target_item.get("context"))

        # Log Audit
        log_audit("DELETE_ITEM", Path(target_item["saved_path"]), device)

        return {"status": "success", "message": "Item deleted"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/folders/{folder_name}")
async def delete_folder(folder_name: str, x_device_token: Optional[str] = Header(None)):
    """Deletes a named folder and all its items (Admin only)."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="No autorizado")
    if device.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Only admins can delete folders")
    
    if folder_name == "root":
        raise HTTPException(status_code=400, detail="Cannot delete root/timeline folder")

    try:
        base_upload = STORAGE_DIR / "uploaded_files"
        folder_path = base_upload / folder_name
        
        # 1. Physically delete the folder and files
        if folder_path.exists():
            shutil.rmtree(folder_path)
            
        # 2. Clean up metadata log
        remaining_items = []
        if META_LOG.exists():
            with open(META_LOG, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        item = json.loads(line)
                        saved_path = Path(item["saved_path"])
                        try:
                            # If the path is inside the folder_path, skip it (delete from log)
                            saved_path.relative_to(folder_path)
                            # Delete thumbnails
                            item_id = item.get("id")
                            if item_id:
                                for ext in [".webp", ".jpg", ".jpeg"]:
                                    tp = CACHE_DIR / f"{item_id}{ext}"
                                    if tp.exists():
                                        tp.unlink()
                        except ValueError:
                            remaining_items.append(line)
                            
            with open(META_LOG, "w", encoding="utf-8") as f:
                f.writelines(remaining_items)
                
            # 3. Reload full RAM Cache after deleting folder
            metadata_cache.load()
                
        # Log Audit
        log_audit("DELETE_FOLDER", folder_path, device)
                
        return {"status": "success", "message": f"Folder {folder_name} deleted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def remove_temp_file(path_str: str):
    try:
        p = Path(path_str)
        if p.exists():
            p.unlink()
    except Exception as e:
        print(f"[CLEANUP_ERROR] Error removing temp file {path_str}: {e}")

@app.get("/api/folders/{folder_name}/download")
async def download_folder(
    folder_name: str,
    background_tasks: BackgroundTasks,
    x_device_token: Optional[str] = Header(None),
    token: Optional[str] = Query(None)
):
    """Compresses a named folder into a ZIP archive and returns it."""
    import tempfile
    import zipfile
    
    auth_token = x_device_token or token
    if not auth_token:
        raise HTTPException(status_code=401, detail="Token not provided")
        
    device = auth.get_device_info(auth_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    
    if not _puede_ver_carpeta(device, folder_name):
        raise HTTPException(status_code=403, detail="No permission to access this folder")
        
    if folder_name == "root":
        raise HTTPException(status_code=400, detail="Cannot download root/timeline folder")
        
    base_upload = STORAGE_DIR / "uploaded_files"
    folder_path = (base_upload / folder_name).resolve()
    
    # Security: assure folder_path is inside base_upload
    try:
        folder_path.relative_to(base_upload)
    except ValueError:
        raise HTTPException(status_code=403, detail="Access denied")
        
    if not folder_path.exists() or not folder_path.is_dir():
        raise HTTPException(status_code=404, detail="Folder not found")
        
    try:
        temp_dir = STORAGE_DIR / "_tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        
        zip_fd, zip_path_str = tempfile.mkstemp(suffix=".zip", dir=str(temp_dir))
        os.close(zip_fd)
        
        with zipfile.ZipFile(zip_path_str, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for root, _, files in os.walk(folder_path):
                for file in files:
                    if file.startswith("."):
                        continue
                    file_path = Path(root) / file
                    arcname = file_path.relative_to(folder_path)
                    zip_file.write(file_path, arcname)
                    
        background_tasks.add_task(remove_temp_file, zip_path_str)
        return FileResponse(
            zip_path_str,
            media_type="application/zip",
            filename=f"{folder_name}.zip"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class BatchDownloadRequest(BaseModel):
    ids: List[str]

class ZipStreamer:
    def __init__(self):
        import io
        self.buffer = io.BytesIO()
        self.offset = 0

    def write(self, data):
        self.buffer.write(data)
        self.offset += len(data)

    def tell(self):
        return self.offset

    def flush(self):
        pass

    def get_data(self):
        import io
        data = self.buffer.getvalue()
        self.buffer = io.BytesIO()
        return data

@app.post("/api/items/batch-download")
def batch_download(
    req: BatchDownloadRequest,
    x_device_token: Optional[str] = Header(None)
):
    """Zips selected items by ID and streams the consolidated archive."""
    import zipfile
    import io
    from fastapi.responses import StreamingResponse

    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="Invalid token")
        
    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    
    # Build a lookup of items by ID from metadata_cache
    metadata_cache.refresh_if_changed()
    requested_ids = set(req.ids)
    files_to_zip = []
    
    try:
        for item in list(metadata_cache._cache.values()):
            try:
                item_id = item.get("id")
                if not item_id:
                    item_id = hashlib.md5(item.get("saved_path", "unknown").encode()).hexdigest()
                
                if item_id not in requested_ids:
                    continue
                
                saved_path_str = item.get("saved_path")
                if not saved_path_str:
                    continue
                saved_path = Path(saved_path_str)
                if not saved_path.exists():
                    continue
                    
                # Verify access
                folder_name = _carpeta_item(item, saved_path)
                if not _puede_ver_carpeta(device, folder_name):
                    continue
                        
                files_to_zip.append((saved_path, item.get("name") or item.get("suggested_filename") or saved_path.name))
            except Exception:
                continue
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error reading metadata: {e}")
    
    if not files_to_zip:
        raise HTTPException(status_code=400, detail="No valid files selected for download")
        
    def zip_generator():
        stream = ZipStreamer()
        name_counts = {}
        with zipfile.ZipFile(stream, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path, name in files_to_zip:
                base, ext = os.path.splitext(name)
                if name in name_counts:
                    name_counts[name] += 1
                    arcname = f"{base}_{name_counts[name]}{ext}"
                else:
                    name_counts[name] = 0
                    arcname = name
                
                try:
                    with zf.open(arcname, "w") as dest_f:
                        with open(file_path, "rb") as src_f:
                            while True:
                                chunk = src_f.read(65536) # 64KB chunks
                                if not chunk:
                                    break
                                dest_f.write(chunk)
                                zip_data = stream.get_data()
                                if zip_data:
                                    yield zip_data
                    zip_data = stream.get_data()
                    if zip_data:
                        yield zip_data
                except Exception as file_err:
                    print(f"[ZIP_STREAM_ERROR] Failed to write {file_path.name} to zip: {file_err}")
                    continue
                    
        zip_data = stream.get_data()
        if zip_data:
            yield zip_data
            
    headers = {
        "Content-Disposition": 'attachment; filename="vault_selection.zip"'
    }
    return StreamingResponse(
        zip_generator(),
        media_type="application/zip",
        headers=headers
    )

class BatchDeleteRequest(BaseModel):
    ids: List[str]


@app.post("/api/items/batch-delete")
async def batch_delete(
    req: BatchDeleteRequest,
    x_device_token: Optional[str] = Header(None)
):
    """Deletes multiple assets and their metadata logs in bulk (admin or item owner, all-or-nothing)."""
    device = auth.get_device_info(x_device_token)
    if not device:
        raise HTTPException(status_code=401, detail="No autorizado")

    if not req.ids:
        return {"status": "success", "message": "No items to delete"}

    if not META_LOG.exists():
        raise HTTPException(status_code=404, detail="Metadata log not found")

    to_delete_set = set(req.ids)
    items_to_delete = []
    remaining_items = []
    deleted_count = 0

    try:
        # Primera pasada: leer META_LOG y validar permisos (todo o nada)
        with open(META_LOG, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    item = json.loads(line)
                    item_id = item.get("id")
                    if not item_id:
                        item_id = hashlib.md5(item.get("saved_path", "unknown").encode()).hexdigest()
                    if item_id in to_delete_set:
                        items_to_delete.append((item_id, item))
                    else:
                        remaining_items.append(line)

        if True:
            for _, item in items_to_delete:
                if not _puede_gestionar(device, item):
                    raise HTTPException(
                        status_code=403,
                        detail="No permission to delete some items",
                    )

        # Segunda pasada: borrar solo los items validados
        for item_id, item in items_to_delete:
            saved_path_str = item.get("saved_path")
            if saved_path_str:
                p = Path(saved_path_str)
                if p.exists():
                    p.unlink()
                hash_index.discard_path(p)

            for ext in [".webp", ".jpg", ".jpeg"]:
                tp = CACHE_DIR / f"{item_id}{ext}"
                if tp.exists():
                    tp.unlink()

            metadata_cache.remove(item_id)

            if item.get("context"):
                update_folder_meta(item.get("context"))

            log_audit("DELETE_ITEM", Path(saved_path_str or ""), device)
            deleted_count += 1

        with open(META_LOG, "w", encoding="utf-8") as f:
            f.writelines(remaining_items)

        return {"status": "success", "message": f"Successfully deleted {deleted_count} items"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class MoveItemsRequest(BaseModel):
    ids: List[str]
    folder: str


@app.post("/api/items/move")
async def move_items(
    req: MoveItemsRequest,
    x_device_token: Optional[str] = Header(None),
):
    device = _require_device(x_device_token)

    unique_ids = list(dict.fromkeys(req.ids))
    if not unique_ids:
        raise HTTPException(status_code=400, detail="Debe especificar al menos un item")

    folder = req.folder.strip()
    if not folder or "/" in folder or "\\" in folder or folder in (".", ".."):
        raise HTTPException(status_code=400, detail="Nombre de carpeta inválido")

    role = device.get("role", "standard")
    allowed_folders = device.get("allowed_folders", [])
    if not _puede_ver_carpeta(device, folder):
        raise HTTPException(status_code=403, detail="No autorizado para mover a esta carpeta")

    base_upload = STORAGE_DIR / "uploaded_files"
    if folder == "root":
        now = datetime.now()
        dest_dir = base_upload / str(now.year) / f"{now.month:02d}"
    else:
        dest_dir = base_upload / folder
        if not dest_dir.exists() or not dest_dir.is_dir():
            raise HTTPException(status_code=404, detail="Carpeta destino no encontrada")

    if not META_LOG.exists():
        raise HTTPException(status_code=404, detail="Metadata log not found")

    with open(META_LOG, "r", encoding="utf-8") as f:
        lines = f.readlines()

    requested_set = set(unique_ids)
    found = {}
    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        item = json.loads(line)
        item_id = item.get("id") or hashlib.md5(
            item.get("saved_path", "unknown").encode()
        ).hexdigest()
        if item_id in requested_set:
            found[item_id] = (idx, item)

    plan = []
    planned_dests = set()
    for item_id in unique_ids:
        if item_id not in found:
            raise HTTPException(status_code=404, detail=f"Item no encontrado: {item_id}")
        idx, item = found[item_id]
        if not _puede_gestionar(device, item):
            raise HTTPException(status_code=403, detail="No autorizado para mover este item")
        saved_path_str = item.get("saved_path")
        src_path = Path(saved_path_str) if saved_path_str else None
        if not src_path or not src_path.exists():
            raise HTTPException(status_code=404, detail=f"Archivo no encontrado: {item_id}")

        old_context = item.get("context") or "root"
        if old_context == folder:
            noop = True
            dst_path = src_path
        else:
            noop = False
            fname = src_path.name
            candidate = dest_dir / fname
            if candidate.exists() or str(candidate.resolve()) in planned_dests:
                candidate = dest_dir / f"{int(time.time())}_{fname}"
                if candidate.exists() or str(candidate.resolve()) in planned_dests:
                    candidate = dest_dir / f"{item_id}_{fname}"
            dst_path = candidate

        planned_dests.add(str(dst_path.resolve()))
        plan.append({
            "id": item_id,
            "line_idx": idx,
            "item": item,
            "old_context": old_context,
            "src": src_path,
            "dst": dst_path,
            "noop": noop,
        })

    dest_dir.mkdir(parents=True, exist_ok=True)

    moved_physical = []
    try:
        for entry in plan:
            if not entry["noop"]:
                shutil.move(str(entry["src"]), str(entry["dst"]))
                moved_physical.append((entry["src"], entry["dst"]))
    except Exception as e:
        for src, dst in reversed(moved_physical):
            try:
                shutil.move(str(dst), str(src))
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=f"Error moviendo archivos: {e}")

    new_lines = list(lines)
    for entry in plan:
        item = entry["item"]
        item["id"] = entry["id"]
        item["context"] = folder
        item["saved_path"] = str(entry["dst"])
        item["reported_path"] = str(entry["dst"])
        item.pop("web_path", None)
        new_lines[entry["line_idx"]] = json.dumps(item) + "\n"

    try:
        with open(META_LOG, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
    except Exception as e:
        for src, dst in reversed(moved_physical):
            try:
                shutil.move(str(dst), str(src))
            except Exception:
                pass
        raise HTTPException(status_code=500, detail=f"Error actualizando metadatos: {e}")

    affected_folders = {folder}
    for entry in plan:
        item = entry["item"]
        metadata_cache.update(item)
        if not entry["noop"]:
            hash_index.discard_path(entry["src"])
            sha256 = item.get("sha256")
            if sha256:
                owner = item.get("owner")
                dedup_key = (
                    f"{folder}|{owner}|{sha256}"
                    if owner and owner != "admin"
                    else sha256
                )
                hash_index.add(dedup_key, entry["dst"])
        if entry["old_context"]:
            affected_folders.add(entry["old_context"])
        log_audit("MOVE_ITEM", entry["dst"], device)

    for folder_name in affected_folders:
        update_folder_meta(folder_name)

    moved_ids = [entry["id"] for entry in plan]
    return {
        "status": "success",
        "moved": moved_ids,
        "folder": folder,
        "count": len(moved_ids),
    }


# No static mount under /api/media (tarea 31): it served the whole
# project directory (including .env) without authentication. Media is
# served only through the authenticated /api/media/file and
# /api/media/thumbnail endpoints above.

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("API_PORT", "8001"))
    uvicorn.run(app, host="0.0.0.0", port=port)
