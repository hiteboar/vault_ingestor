import os
import threading
import time
import sys
import json
from pathlib import Path
from datetime import datetime, timezone

# Ensure core is importable from the subfolder
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

import webview
import uvicorn
import pystray
from PIL import Image, ImageDraw
import requests

try:
    import exifread
except ImportError:
    exifread = None

from api.main import app as fastapi_app
from api.main import auth as fastapi_auth
from app import bootstrap # Import startup logic from app.py


# Basic configuration
API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8001"))
API_URL = f"http://{API_HOST}:{API_PORT}"
UI_TITLE = "Vault Ingestor - Management Console & Client"

CLIENT_SETTINGS_FILE = BASE_DIR / "vault_internal" / "client_settings.json"

server_started = False
server_thread = None

def load_client_settings():
    """Loads active client connection or defaults to local server."""
    if CLIENT_SETTINGS_FILE.exists():
        try:
            data = json.loads(CLIENT_SETTINGS_FILE.read_text(encoding="utf-8"))
            # Ensure basic fields
            if "url" in data and "token" in data:
                return data
        except:
            pass
    return {
        "url": f"http://127.0.0.1:{API_PORT}",
        "token": "desktop_local_admin_token",
        "is_local": True,
        "role": "admin"
    }

def save_client_settings(settings):
    """Saves client connection credentials to disk."""
    try:
        CLIENT_SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        CLIENT_SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[CLIENT_CONFIG_ERROR] Could not save: {e}")

def run_server():
    """Launches the FastAPI server in a separate thread."""
    global server_started
    bootstrap()
    server_started = True
    uvicorn.run(fastapi_app, host=API_HOST, port=API_PORT)

class Api:
    """Bridge class between Python and JavaScript."""
    def __init__(self):
        self.upload_state = {
            "active": False,
            "total": 0,
            "current": 0,
            "current_name": "",
            "percent": 0,
            "error": ""
        }

    def is_local_server_running(self):
        """Returns True if the local server is running."""
        global server_started
        return server_started

    def get_local_server_config(self):
        """Reads .env configuration and returns current settings."""
        env_file = BASE_DIR / ".env"
        config = {
            "configured": False,
            "STORAGE_DIR": "",
            "API_PORT": "8001",
            "ENABLE_REMOTE_ACCESS": "true"
        }
        from dotenv import dotenv_values
        if env_file.exists():
            try:
                env_vars = dotenv_values(env_file)
                if env_vars.get("STORAGE_DIR"):
                    config["configured"] = True
                    config["STORAGE_DIR"] = env_vars["STORAGE_DIR"]
                if env_vars.get("API_PORT"):
                    config["API_PORT"] = env_vars["API_PORT"]
                if env_vars.get("ENABLE_REMOTE_ACCESS"):
                    config["ENABLE_REMOTE_ACCESS"] = env_vars["ENABLE_REMOTE_ACCESS"]
            except Exception as e:
                print(f"[CONFIG_ERROR] Error reading dotenv: {e}")
        return config

    def select_storage_folder(self):
        """Opens a native folder chooser dialog and returns the selected path."""
        if not webview.windows:
            return ""
        window = webview.windows[0]
        res = window.create_file_dialog(webview.FOLDER_DIALOG)
        if res:
            if isinstance(res, list):
                return res[0]
            return res
        return ""

    def activate_local_server(self, port, storage_dir, enable_remote):
        """Saves configuration to .env, updates modules, and launches the uvicorn server thread."""
        global server_started, server_thread, API_PORT
        
        if server_started:
            return {"success": True, "message": "Server is already running."}
            
        port = str(port).strip() or "8001"
        storage_dir = str(storage_dir).strip()
        if not storage_dir:
            return {"success": False, "message": "Storage Directory is required."}
            
        storage_path = Path(storage_dir).resolve()
        
        # Validate storage path
        from app import is_storage_ready
        ready, err_msg = is_storage_ready(storage_path)
        if not ready:
            return {"success": False, "message": f"Storage validation error: {err_msg}"}
            
        # Write keys to .env
        env_file = BASE_DIR / ".env"
        from dotenv import set_key
        try:
            if not env_file.exists():
                env_file.touch()
            set_key(str(env_file), "STORAGE_DIR", str(storage_path))
            set_key(str(env_file), "META_LOG", str(storage_path / "metadata.jsonl"))
            set_key(str(env_file), "API_PORT", port)
            set_key(str(env_file), "ENABLE_REMOTE_ACCESS", "true" if enable_remote else "false")
        except Exception as e:
            return {"success": False, "message": f"Failed to write to .env: {e}"}
            
        # Dynamic reinitialization of api.main module level globals
        try:
            import api.main as api_main
            api_main.reinitialize_config()
            
            # Auto-register token transparently in auth manager
            local_token = "desktop_local_admin_token"
            if local_token not in api_main.auth.linked_devices:
                api_main.auth.linked_devices[local_token] = {
                    "role": "admin",
                    "allowed_folders": ["*"],
                    "linked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "last_seen": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                }
                api_main.auth._save(api_main.auth.state_file, api_main.auth.linked_devices)
                print("[AUTH] registered local token during activation.")
        except Exception as e:
            return {"success": False, "message": f"Failed to reinitialize modules: {e}"}
            
        # Start server thread
        try:
            API_PORT = int(port)
            server_started = True
            server_thread = threading.Thread(target=run_server, daemon=True)
            server_thread.start()
            
            # Sleep a bit to allow uvicorn thread to bind/start
            time.sleep(1.2)
            
            # Auto-connect client settings to local server if not already remote
            current_settings = load_client_settings()
            if current_settings.get("is_local", True):
                new_settings = {
                    "url": f"http://127.0.0.1:{port}",
                    "token": "desktop_local_admin_token",
                    "is_local": True,
                    "role": "admin"
                }
                save_client_settings(new_settings)
                
            return {"success": True}
        except Exception as e:
            server_started = False
            return {"success": False, "message": f"Failed to start server thread: {e}"}


    def get_status(self):
        return {"status": "ok", "message": "Console Bridge Active"}

    def open_folder(self, path):
        """Opens a folder in Windows explorer."""
        if os.name == "nt":
            os.startfile(path)
        return True

    def create_folder(self, name):
        """Creates a new empty folder on the active vault server (admin only)."""
        try:
            settings = load_client_settings()
            url = f"{settings['url']}/api/folders"
            headers = {
                "x-device-token": settings["token"],
                "Content-Type": "application/json"
            }
            res = requests.post(url, headers=headers, json={"name": name}, timeout=10)
            if res.status_code in (200, 201):
                return {"success": True}
            else:
                try:
                    detail = res.json().get("detail", res.text[:300])
                except Exception:
                    detail = res.text[:300]
                return {"success": False, "message": str(detail)}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def get_client_connection(self):
        """Retrieves the active client configuration."""
        return load_client_settings()

    def disconnect_vault(self):
        """Resets the client connection to the default local server."""
        settings = {
            "url": f"http://127.0.0.1:{API_PORT}",
            "token": "desktop_local_admin_token",
            "is_local": True,
            "role": "admin"
        }
        save_client_settings(settings)
        return settings

    def link_remote_vault(self, url, pin):
        """Connects and pairs with a remote Vault server using a PIN."""
        url = url.strip().rstrip('/')
        if not url:
            return {"success": False, "message": "Invalid Server URL"}
        
        try:
            verify_url = f"{url}/api/auth/verify"
            print(f"[CLIENT] Linking to {verify_url}...")
            res = requests.post(verify_url, json={"pin": pin}, timeout=10)
            if res.status_code != 200:
                detail = res.json().get("detail", "Failed to link PIN")
                return {"success": False, "message": f"Server returned error: {detail}"}
                
            data = res.json()
            token = data.get("token")
            if not token:
                return {"success": False, "message": "Failed to retrieve connection token."}
                
            # Verify token and fetch metadata role
            me_res = requests.get(f"{url}/api/auth/me", headers={"x-device-token": token}, timeout=10)
            if me_res.status_code != 200:
                return {"success": False, "message": "Verify failed. Token could not be authenticated."}
                
            me_data = me_res.json()
            settings = {
                "url": url,
                "token": token,
                "is_local": False,
                "role": me_data.get("role", "standard")
            }
            save_client_settings(settings)
            return {"success": True, "settings": settings}
        except Exception as e:
            return {"success": False, "message": f"Connection error: {str(e)}"}

    def get_upload_status(self):
        """Returns the active file uploading progress."""
        return self.upload_state

    def open_file_locally(self, item_id):
        """Opens a vault file locally on the PC using the OS default application."""
        from api.main import metadata_cache
        item_meta = metadata_cache.get_item(item_id)
        if item_meta:
            saved_path = item_meta.get("saved_path")
            if saved_path and os.path.exists(saved_path):
                if os.name == "nt":
                    os.startfile(saved_path)
                    return True
        return False

    def download_url_to_file(self, url, filename, is_post=False, post_data_str=None):
        """Downloads a URL using requests and prompts save file dialog (works for local/remote, GET/POST)."""
        print(f"[DEBUG] download_url_to_file called: url={url}, filename={filename}, is_post={is_post}, post_data_str={post_data_str}")
        if not webview.windows:
            return {"success": False, "message": "No active window"}
            
        window = webview.windows[0]
        save_path = window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory="",
            save_filename=filename
        )
        
        if not save_path:
            return {"success": False, "message": "Cancelled"}
            
        if isinstance(save_path, list):
            if not save_path:
                return {"success": False, "message": "Cancelled"}
            save_path = save_path[0]
            
        try:
            settings = load_client_settings()
            token = settings.get("token", "desktop_local_admin_token")
            headers = {
                "x-device-token": token
            }
            
            full_url = url
            if not url.startswith("http"):
                base_url = settings.get("url", API_URL).rstrip('/')
                rel_path = url.lstrip('/')
                full_url = f"{base_url}/{rel_path}"
                
            is_post_bool = False
            if is_post in (True, 'true', 'True', 1, '1'):
                is_post_bool = True
                
            print(f"[DEBUG] Requesting URL: {full_url} (method={'POST' if is_post_bool else 'GET'})")
                
            if is_post_bool:
                headers["Content-Type"] = "application/json"
                post_data = json.loads(post_data_str) if post_data_str else {}
                res = requests.post(full_url, headers=headers, json=post_data, stream=True, timeout=120)
            else:
                res = requests.get(full_url, headers=headers, stream=True, timeout=120)
                
            print(f"[DEBUG] Response status: {res.status_code}, redirect history: {res.history}")
                
            if res.status_code != 200:
                try:
                    err_msg = res.text[:200]
                except:
                    err_msg = "Unknown error"
                return {"success": False, "message": f"Server error ({res.status_code}): {err_msg}"}
                
            with open(save_path, 'wb') as f:
                for chunk in res.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        
            return {"success": True, "path": save_path}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def download_post_to_file(self, url, filename, post_data_str):
        """Downloads via POST request and prompts save file dialog. Dedicated method to avoid pywebview bool coercion issues."""
        print(f"[DEBUG] download_post_to_file called: url={url}, filename={filename}, post_data_str={post_data_str}")
        if not webview.windows:
            return {"success": False, "message": "No active window"}
            
        window = webview.windows[0]
        save_path = window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory="",
            save_filename=filename
        )
        
        if not save_path:
            return {"success": False, "message": "Cancelled"}
            
        if isinstance(save_path, list):
            if not save_path:
                return {"success": False, "message": "Cancelled"}
            save_path = save_path[0]
            
        try:
            settings = load_client_settings()
            token = settings.get("token", "desktop_local_admin_token")
            headers = {
                "x-device-token": token,
                "Content-Type": "application/json"
            }
            
            full_url = url
            if not url.startswith("http"):
                base_url = settings.get("url", API_URL).rstrip('/')
                rel_path = url.lstrip('/')
                full_url = f"{base_url}/{rel_path}"
                
            post_data = json.loads(post_data_str) if post_data_str else {}
            print(f"[DEBUG] POST {full_url} with data: {post_data}")
            
            res = requests.post(full_url, headers=headers, json=post_data, stream=True, timeout=120)
            print(f"[DEBUG] Response status: {res.status_code}")
                
            if res.status_code != 200:
                try:
                    err_msg = res.text[:200]
                except:
                    err_msg = "Unknown error"
                return {"success": False, "message": f"Server error ({res.status_code}): {err_msg}"}
                
            with open(save_path, 'wb') as f:
                for chunk in res.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        
            return {"success": True, "path": save_path}
        except Exception as e:
            return {"success": False, "message": str(e)}

    def select_and_upload_files(self, folder):
        """Launches the OS native file chooser and uploads in background."""
        if not webview.windows:
            return {"success": False, "message": "No active window"}
            
        window = webview.windows[0]
        # Open native OS multi-file dialog
        file_paths = window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True)
        
        if not file_paths:
            return {"success": False, "message": "No files selected"}
            
        # Start background uploading thread
        threading.Thread(
            target=self._select_and_upload_worker,
            args=(file_paths, folder),
            daemon=True
        ).start()
        
        return {"success": True, "count": len(file_paths)}

    def _extract_creation_date(self, path_str):
        # Try to get EXIF
        try:
            if exifread:
                with open(path_str, 'rb') as f:
                    tags = exifread.process_file(f, stop_at_track_only=True)
                    if 'Image DateTimeOriginal' in tags:
                        dt_str = str(tags['Image DateTimeOriginal'])
                        parts = dt_str.split(' ')
                        if len(parts) == 2:
                            return f"{parts[0].replace(':', '-')}T{parts[1]}Z"
        except Exception:
            pass
        # Fallback: file creation or modification date
        try:
            mtime = os.path.getmtime(path_str)
            return datetime.fromtimestamp(mtime, timezone.utc).isoformat().replace('+00:00', 'Z')
        except:
            pass
        return None

    def _select_and_upload_worker(self, file_paths, folder):
        self.upload_state.update({
            "active": True,
            "total": len(file_paths),
            "current": 0,
            "current_name": "",
            "percent": 0,
            "error": ""
        })
        
        settings = load_client_settings()
        upload_url = f"{settings['url']}/api/upload"
        headers = {"x-device-token": settings["token"]}
        
        success_count = 0
        for idx, path in enumerate(file_paths):
            if not os.path.exists(path):
                continue
                
            filename = os.path.basename(path)
            self.upload_state.update({
                "current": idx + 1,
                "current_name": filename,
                "percent": 0
            })
            
            # Map MIME type
            ext = os.path.splitext(filename)[1].lower()
            mime_types = {
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.png': 'image/png',
                '.webp': 'image/webp',
                '.heic': 'image/heic',
                '.heif': 'image/heif',
                '.gif': 'image/gif',
                '.mp4': 'video/mp4',
                '.mov': 'video/quicktime',
                '.mkv': 'video/x-matroska',
                '.pdf': 'application/pdf'
            }
            content_type = mime_types.get(ext, 'application/octet-stream')
            
            original_date = self._extract_creation_date(path)
            
            try:
                total_size = os.path.getsize(path)
                with open(path, 'rb') as f:
                    class ProgressFileWrapper:
                        def __init__(self, file_obj, progress_callback):
                            self.file_obj = file_obj
                            self.progress_callback = progress_callback
                            self.bytes_read = 0
                        
                        def read(self, size=-1):
                            chunk = self.file_obj.read(size)
                            if chunk:
                                self.bytes_read += len(chunk)
                                pct = int((self.bytes_read / total_size) * 100)
                                self.progress_callback(pct)
                            return chunk
                            
                        def seek(self, offset, whence=0):
                            return self.file_obj.seek(offset, whence)
                            
                        def tell(self):
                            return self.file_obj.tell()

                    def progress_cb(pct):
                        self.upload_state["percent"] = pct
                        # Send live JS call
                        try:
                            if webview.windows:
                                win = webview.windows[0]
                                escaped_name = filename.replace("'", "\\'")
                                win.evaluate_js(f"if(typeof updateUploadProgress === 'function') updateUploadProgress({idx + 1}, {len(file_paths)}, '{escaped_name}', {pct});")
                        except Exception:
                            pass

                    wrapped_file = ProgressFileWrapper(f, progress_cb)
                    files = {'file': (filename, wrapped_file, content_type)}
                    data = {'context': folder}
                    if original_date:
                        data['original_date'] = original_date
                        
                    response = requests.post(upload_url, headers=headers, files=files, data=data, timeout=300)
                    if response.status_code == 200:
                        success_count += 1
                    else:
                        print(f"[CLIENT_UPLOAD_ERROR] {filename}: {response.text}")
            except Exception as e:
                print(f"[CLIENT_UPLOAD_EXCEPTION] {filename}: {e}")
                
        self.upload_state.update({
            "active": False,
            "current": 0,
            "percent": 0
        })
        
        # Trigger reload in JS
        try:
            if webview.windows:
                webview.windows[0].evaluate_js("if(typeof onNativeUploadFinished === 'function') onNativeUploadFinished();")
        except:
            pass

def run_tray(window):
    """Runs the icon in the system tray in the background."""
    def create_image():
        image = Image.new('RGBA', (64, 64), color=(0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(15, 23, 42))
        draw.ellipse((20, 20, 44, 44), fill=(59, 130, 246))
        return image

    def on_open(icon, item):
        window.show()

    def on_exit(icon, item):
        icon.stop()
        os._exit(0)

    menu = pystray.Menu(
        pystray.MenuItem('Open Dashboard', on_open, default=True),
        pystray.MenuItem('Stop and Exit', on_exit)
    )
    
    icon = pystray.Icon("Vault Ingestor", create_image(), "Vault Ingestor", menu)
    icon.run()

# HTML with elegant responsive gallery, drag & drop, lightbox and statistics
HTML_CONTENT = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Vault Ingestor - Desktop UI</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
    <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
    <link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.4.1/dist/MarkerCluster.css" />
    <link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.4.1/dist/MarkerCluster.Default.css" />
    <script src="https://unpkg.com/leaflet.markercluster@1.4.1/dist/leaflet.markercluster.js"></script>
    <style>
        body { font-family: 'Outfit', sans-serif; background: #0b0f19; color: #f8fafc; overflow: hidden; display: flex !important; }
        .glass { background: rgba(17, 24, 39, 0.7); backdrop-filter: blur(16px); border: 1px solid rgba(255,255,255,0.06); }
        .sidebar { width: 280px; height: 100vh; border-right: 1px solid rgba(255,255,255,0.05); display: flex !important; flex-direction: column !important; justify-content: space-between !important; }
        .main-content { height: 100vh; overflow-y: auto; display: flex !important; flex-direction: column !important; }
        .hidden { display: none; }
        .radial-bg { background: radial-gradient(circle at 50% 50%, #111827 0%, #070a13 100%); }
        .nav-btn { cursor: pointer; transition: all 0.2s ease-in-out; }
        .nav-active { background: rgba(59, 130, 246, 0.12); color: #60a5fa; font-weight: 600; border-left: 3px solid #3b82f6; }
        .card-hover:hover { transform: translateY(-2px); border-color: rgba(59, 130, 246, 0.3); }
        .custom-scrollbar::-webkit-scrollbar { width: 6px; }
        .custom-scrollbar::-webkit-scrollbar-track { background: transparent; }
        .custom-scrollbar::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 9px; }
        .custom-scrollbar::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.25); }
        .leaflet-container { background: #0b0f19 !important; }
        .custom-cluster-icon { background: transparent !important; border: none !important; }
        .custom-marker-icon { background: transparent !important; border: none !important; }
    </style>
</head>
<body class="radial-bg flex select-none">

    <!-- Sidebar -->
    <div class="sidebar glass p-6 flex flex-col justify-between flex-shrink-0">
        <div>
            <div class="flex items-center gap-3 mb-8">
                <div class="w-10 h-10 bg-gradient-to-tr from-blue-600 to-cyan-500 rounded-xl flex items-center justify-center shadow-lg shadow-blue-500/30">
                    <svg class="w-6 h-6 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z" />
                    </svg>
                </div>
                <div>
                    <span class="text-lg font-bold tracking-tight block">Vault Ingestor</span>
                    <span class="text-[10px] text-slate-400 font-medium tracking-wide uppercase">Desktop Hub</span>
                </div>
            </div>
            
            <div class="mb-4">
                <span class="text-[10px] text-slate-500 font-bold uppercase tracking-wider block mb-2 px-3">Local Engine (Server)</span>
                <nav class="space-y-1">
                    <a id="btn-nav-dashboard" onclick="switchView('view-dashboard')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 002 2h2a2 2 0 002-2"/></svg>
                        Dashboard
                    </a>
                    
                    <a id="btn-nav-config" onclick="switchView('view-config')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37a1.724 1.724 0 002.572-1.065z"/><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 12a3 3 0 11-6 0 3 3 0 016 0z"/></svg>
                        Configuration
                    </a>

                    <a id="btn-nav-mobile" onclick="switchView('view-mobile')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 18h.01M8 21h8a2 2 0 002-2V5a2 2 0 00-2-2H8a2 2 0 00-2 2v14a2 2 0 002 2z" /></svg>
                        Link Mobile
                    </a>
                </nav>
            </div>

            <div>
                <span class="text-[10px] text-slate-500 font-bold uppercase tracking-wider block mb-2 px-3">Vault Client</span>
                <nav class="space-y-1">
                    <a id="btn-nav-gallery" onclick="switchView('view-gallery')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm nav-active">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"/></svg>
                        Gallery Explorer
                    </a>
                    
                    <a id="btn-nav-map" onclick="switchView('view-map')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 20l-5.447-2.724A1 1 0 013 16.382V5.618a1 1 0 011.447-.894L9 7m0 13l6-3m-6 3V7m6 10l4.553 2.276A1 1 0 0021 18.382V7.618a1 1 0 00-.553-.894L15 4m0 13V4m0 0L9 7" /></svg>
                        Map Explorer
                    </a>
                    
                    <a id="btn-nav-uploader" onclick="switchView('view-uploader')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12"/></svg>
                        Native Uploader
                    </a>

                    <a id="btn-nav-remote" onclick="switchView('view-remote')" class="nav-btn flex items-center gap-3 text-slate-400 hover:text-white px-4 py-2.5 rounded-xl text-sm">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1"/></svg>
                        Connect Remote
                    </a>
                </nav>
            </div>
        </div>

        <div class="space-y-4">
            <div class="p-4 bg-slate-900/50 rounded-2xl border border-white/5">
                <div class="text-[10px] text-slate-500 uppercase font-bold tracking-wide mb-1">Target Vault</div>
                <div class="flex items-center gap-2 mb-1.5 overflow-hidden">
                    <span id="indicator-client-url" class="text-xs text-blue-400 font-medium truncate block">Checking...</span>
                </div>
                <div class="flex items-center gap-1.5">
                    <div id="indicator-client-status" class="w-2 h-2 bg-yellow-500 rounded-full animate-pulse"></div>
                    <span id="indicator-client-status-txt" class="text-[11px] text-slate-400">Loading...</span>
                </div>
            </div>
        </div>
    </div>

    <!-- Main Content Panel -->
    <div class="main-content flex-1 flex flex-col h-screen custom-scrollbar relative">
        
        <!-- ====== VIEW: SERVER INACTIVE ====== -->
        <div id="view-server-inactive" class="p-10 flex flex-col h-full justify-center items-center space-y-6 hidden">
            <div class="glass max-w-xl w-full p-8 rounded-3xl border border-white/5 space-y-6 text-center">
                <div class="w-16 h-16 bg-blue-600/10 border border-blue-500/20 rounded-2xl flex items-center justify-center text-blue-400 mx-auto">
                    <svg class="w-8 h-8" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 11H5m14 0a2 2 0 012 2v6a2 2 0 01-2 2H5a2 2 0 01-2-2v-6a2 2 0 012-2m14 0V9a2 2 0 00-2-2M5 11V9a2 2 0 012-2m0 0V5a2 2 0 012-2h6a2 2 0 012 2v2M7 7h10" />
                    </svg>
                </div>
                
                <!-- Stopped State -->
                <div id="server-stopped-state" class="space-y-4">
                    <h2 class="text-2xl font-bold tracking-tight">Local Server is Inactive</h2>
                    <p class="text-sm text-slate-400">This application is running in Client Mode. You can connect to a remote Vault server or activate the local server on this PC to store files locally.</p>
                    
                    <div id="server-current-config" class="p-4 bg-slate-900/50 rounded-2xl border border-white/5 text-left space-y-2 hidden">
                        <div class="text-xs text-slate-500 uppercase font-bold tracking-wide">Current Configuration</div>
                        <div class="text-xs text-slate-300"><strong class="text-blue-400">Storage:</strong> <span id="lbl-stopped-storage">--</span></div>
                        <div class="text-xs text-slate-300"><strong class="text-blue-400">Port:</strong> <span id="lbl-stopped-port">--</span></div>
                    </div>
                    
                    <div class="flex gap-3 justify-center pt-2">
                        <button onclick="startConfiguredServer()" id="btn-start-server" class="bg-blue-600 hover:bg-blue-500 text-white text-xs px-6 py-3 rounded-xl font-semibold transition-colors shadow-lg shadow-blue-500/20">Activate Local Server</button>
                        <button onclick="showServerSetupForm()" id="btn-edit-server-setup" class="bg-slate-900 border border-white/10 hover:border-white/20 text-slate-300 hover:text-white text-xs px-6 py-3 rounded-xl font-semibold transition-all">Configure Server</button>
                    </div>
                </div>

                <!-- Setup Form State -->
                <div id="server-setup-state" class="space-y-4 text-left hidden">
                    <h2 class="text-xl font-bold tracking-tight text-center">Local Server Configuration</h2>
                    <p class="text-xs text-slate-400 text-center mb-4">Set up the local server options. Click Browse to select a folder on your computer.</p>
                    
                    <div class="space-y-4">
                        <div class="space-y-1.5">
                            <label class="block text-xs font-semibold text-blue-300">Central Storage Directory</label>
                            <div class="flex gap-2">
                                <input type="text" id="setup-STORAGE_DIR" placeholder="e.g. C:/vault_storage" class="flex-1 bg-slate-900/50 border border-white/10 rounded-xl px-4 py-2.5 text-white text-xs focus:outline-none focus:border-blue-500 transition-colors">
                                <button type="button" onclick="browseStorageFolder()" class="bg-slate-900 border border-white/10 hover:border-white/20 text-xs text-slate-300 hover:text-white px-4 rounded-xl font-medium transition-all">Browse...</button>
                            </div>
                        </div>
                        
                        <div class="space-y-1.5">
                            <label class="block text-xs font-semibold text-blue-300">Local API Port</label>
                            <input type="text" id="setup-API_PORT" placeholder="8001" class="w-full bg-slate-900/50 border border-white/10 rounded-xl px-4 py-2.5 text-white text-xs focus:outline-none focus:border-blue-500 transition-colors">
                        </div>

                        <div class="p-4 bg-white/5 rounded-xl border border-white/5 flex items-center justify-between">
                            <div>
                                <span class="text-xs font-semibold text-blue-300 block">Enable WAN Tunnel Access</span>
                                <span class="text-[10px] text-slate-500 block">Expose central services securely over internet (temp Cloudflare address).</span>
                            </div>
                            <label class="relative inline-flex items-center cursor-pointer">
                                <input type="checkbox" id="setup-ENABLE_REMOTE_ACCESS" checked class="sr-only peer">
                                <div class="w-9 h-5 bg-slate-800 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-4 after:w-4 after:transition-all peer-checked:bg-blue-600"></div>
                            </label>
                        </div>
                        
                        <div id="setup-error-msg" class="text-xs text-rose-400 font-medium hidden"></div>

                        <div class="flex gap-2 justify-end pt-2">
                            <button type="button" onclick="cancelServerSetup()" id="btn-cancel-setup" class="bg-slate-900 border border-white/10 hover:border-white/20 text-slate-300 hover:text-white text-xs px-5 py-2.5 rounded-xl font-semibold transition-all">Cancel</button>
                            <button type="button" onclick="submitServerSetup()" id="btn-submit-setup" class="bg-blue-600 hover:bg-blue-500 text-white text-xs px-5 py-2.5 rounded-xl font-semibold transition-colors shadow-lg shadow-blue-500/20">Save & Start Server</button>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- ====== VIEW: DASHBOARD ====== -->
        <div id="view-dashboard" class="p-10 flex flex-col h-full space-y-6 hidden">
            <header class="flex justify-between items-center">
                <div>
                    <h1 class="text-3xl font-bold tracking-tight">System Monitor</h1>
                    <p class="text-sm text-slate-400 mt-1">Real-time status of your Vault central engine.</p>
                </div>
                <button onclick="updateStats()" class="p-2.5 glass rounded-xl hover:bg-white/10 transition-all text-blue-400 shadow-md">
                    <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
                </button>
            </header>

            <div class="grid grid-cols-3 gap-6">
                <div class="glass p-6 rounded-3xl card-hover border border-white/5 transition-all">
                    <div class="text-slate-400 text-xs uppercase font-bold tracking-wider mb-1">Disk Storage</div>
                    <div id="disk-text" class="text-4xl font-extrabold tracking-tight">-- %</div>
                    <div class="w-full bg-white/5 h-2 rounded-full mt-4 overflow-hidden">
                        <div id="disk-bar" class="bg-blue-500 h-full transition-all duration-1000" style="width: 0%"></div>
                    </div>
                </div>

                <div class="glass p-6 rounded-3xl card-hover border border-white/5 transition-all">
                    <div class="text-slate-400 text-xs uppercase font-bold tracking-wider mb-1">CPU Load</div>
                    <div id="cpu-text" class="text-4xl font-extrabold tracking-tight">-- %</div>
                    <div class="w-full bg-white/5 h-2 rounded-full mt-4 overflow-hidden">
                        <div id="cpu-bar" class="bg-indigo-500 h-full transition-all duration-1000" style="width: 0%"></div>
                    </div>
                </div>

                <div class="glass p-6 rounded-3xl card-hover border border-white/5 transition-all">
                    <div class="text-slate-400 text-xs uppercase font-bold tracking-wider mb-1">RAM Usage</div>
                    <div id="ram-text" class="text-4xl font-extrabold tracking-tight">-- %</div>
                    <div class="w-full bg-white/5 h-2 rounded-full mt-4 overflow-hidden">
                        <div id="ram-bar" class="bg-cyan-500 h-full transition-all duration-1000" style="width: 0%"></div>
                    </div>
                </div>
            </div>

            <div class="glass rounded-3xl p-6 flex-1 flex flex-col overflow-hidden min-h-[300px] border border-white/5">
                <div class="flex justify-between items-center mb-4">
                    <h2 class="text-lg font-bold">Activity Logs</h2>
                    <span class="text-[10px] text-slate-500 uppercase tracking-widest font-bold">Live Stream</span>
                </div>
                <div id="log-container" class="flex-1 overflow-y-auto font-mono text-xs text-slate-400 space-y-1.5 pr-2 custom-scrollbar">
                    <div class="text-slate-600">[System] Shell interface loaded successfully.</div>
                </div>
            </div>
        </div>

        <!-- ====== VIEW: CONFIGURATION ====== -->
        <div id="view-config" class="p-10 space-y-6 hidden">
            <header>
                <h1 class="text-3xl font-bold tracking-tight">Local Server Configuration</h1>
                <p class="text-sm text-slate-400 mt-1">Configure your Central Ingestor Engine preferences.</p>
            </header>

            <div class="glass rounded-3xl p-8 max-w-3xl border border-white/5 space-y-6">
                <form id="config-form" class="space-y-6" onsubmit="event.preventDefault(); saveConfig();">
                    <div class="space-y-2">
                        <label class="block text-sm font-semibold text-blue-300">Central Storage Directory</label>
                        <p class="text-xs text-slate-500">Absolute path where the processed database files and physical assets are physically saved.</p>
                        <input type="text" id="input-STORAGE_DIR" placeholder="e.g.: vault_storage" class="w-full bg-slate-900/50 border border-white/10 rounded-xl px-4 py-3 text-white text-sm focus:outline-none focus:border-blue-500 transition-colors">
                    </div>

                    <div class="p-5 bg-white/5 rounded-2xl border border-white/5 flex items-center justify-between">
                        <div>
                            <span class="text-sm font-semibold text-blue-300 block">Enable Remote WAN Tunnel Access</span>
                            <span class="text-xs text-slate-500 mt-0.5 block">Expose central services securely over internet (temp Cloudflare address) without local WiFi coupling.</span>
                        </div>
                        <label class="relative inline-flex items-center cursor-pointer">
                            <input type="checkbox" id="input-ENABLE_REMOTE_ACCESS" class="sr-only peer">
                            <div class="w-11 h-6 bg-slate-800 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-blue-600"></div>
                        </label>
                    </div>
                    
                    <div class="pt-4 flex items-center justify-between">
                        <div id="save-message" class="text-sm text-emerald-400 font-medium hidden">Configuration updated successfully.</div>
                        <button type="submit" id="save-btn" class="bg-blue-600 hover:bg-blue-500 text-white text-sm px-8 py-3 rounded-xl font-semibold transition-colors shadow-lg shadow-blue-500/20 ml-auto">Save Changes</button>
                    </div>
                </form>
            </div>
        </div>

        <!-- ====== VIEW: MOBILE LINKING ====== -->
        <div id="view-mobile" class="p-10 space-y-6 hidden">
            <header>
                <h1 class="text-3xl font-bold tracking-tight">Link Android Device</h1>
                <p class="text-sm text-slate-400 mt-1">Connect your smartphone to upload and navigate files easily.</p>
            </header>

            <div class="grid grid-cols-2 gap-10 max-w-5xl">
                <div class="glass rounded-3xl p-8 flex flex-col items-center border border-white/5">
                    <h2 class="text-base font-bold text-center mb-1">Scan the QR code</h2>
                    <p class="text-xs text-slate-500 text-center mb-6">Open the Vault Mobile App and point the scanner here.</p>
                    
                    <div class="bg-white p-4 rounded-3xl shadow-xl shadow-blue-500/5 mb-6">
                        <img id="pairing-qr" src="" alt="Pairing QR" class="w-60 h-60">
                    </div>
                    
                    <button onclick="generatePairing()" class="text-xs text-blue-400 hover:text-blue-300 font-semibold flex items-center gap-1.5">
                         <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
                         Renew pin & token
                    </button>
                </div>

                <div class="space-y-6">
                    <div class="glass rounded-3xl p-8 border border-white/5">
                        <h2 class="text-base font-bold mb-1">Manually enter the PIN</h2>
                        <p class="text-xs text-slate-500 mb-6">If scanner fails, manually link by typing the PIN below.</p>
                        
                        <div id="pairing-pin" class="text-5xl font-black tracking-widest text-center py-6 bg-slate-950/40 rounded-2xl text-blue-400 border border-blue-500/10 font-mono shadow-inner">
                            ------
                        </div>
                        
                        <div class="mt-4 text-center">
                            <span class="text-[10px] text-slate-600 font-bold uppercase tracking-wider">PIN session valid for 5 minutes</span>
                        </div>
                    </div>

                    <div class="bg-blue-600/5 border border-blue-500/10 rounded-3xl p-6">
                        <h3 class="font-bold text-sm text-blue-400 mb-2 flex items-center gap-2">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" /></svg>
                            Linked Capabilities
                        </h3>
                        <ul class="text-xs text-slate-400 space-y-2 list-disc list-inside">
                            <li>Fast client synchronization over Local WiFi or Cloud tunnel.</li>
                            <li>Real-time image previewing and video streaming.</li>
                            <li>Preserves original metadata (EXIF/GPS) during picking.</li>
                        </ul>
                    </div>
                </div>
            </div>
        </div>

        <!-- ====== VIEW: VAULT GALLERY ====== -->
        <div id="view-gallery" class="p-10 flex flex-col h-full space-y-6">
            <header class="flex justify-between items-end flex-wrap gap-4">
                <div>
                    <h1 class="text-3xl font-bold tracking-tight">Vault Explorer</h1>
                    <p class="text-sm text-slate-400 mt-1">Navigate processed resources from your active Vault server.</p>
                </div>
                
                <div class="flex items-center gap-3">
                    <button id="btn-download-folder" onclick="downloadFolder()" style="display: none;" class="inline-flex items-center gap-1.5 px-3 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-semibold transition-all shadow-md shadow-blue-500/10">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4"/></svg>
                        Download Folder
                    </button>

                    <button id="btn-delete-folder" onclick="deleteFolder()" style="display: none;" class="inline-flex items-center gap-1.5 px-3 py-2 bg-rose-600/10 hover:bg-rose-600 text-rose-500 hover:text-white rounded-xl text-xs font-semibold transition-all border border-rose-500/20">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                        Delete Folder
                    </button>

                    <button id="btn-toggle-select" onclick="toggleSelectMode()" class="inline-flex items-center gap-1.5 px-3 py-2 bg-slate-900 border border-white/10 rounded-xl text-xs text-slate-300 hover:text-white transition-all">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4"/></svg>
                        Select
                    </button>

                    <!-- New Folder Button -->
                    <button id="btn-new-folder" onclick="promptCreateFolder()" class="inline-flex items-center gap-1.5 px-3 py-2 bg-slate-900 border border-white/10 hover:border-blue-500/40 hover:text-blue-400 rounded-xl text-xs text-slate-300 transition-all">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 13h6m-3-3v6m-9 1V7a2 2 0 012-2h6l2 2h6a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/></svg>
                        New Folder
                    </button>

                    <select id="select-folder" onchange="onFolderChanged()" class="bg-slate-900 border border-white/10 rounded-xl px-3 py-2 text-xs text-slate-300 focus:outline-none focus:border-blue-500">
                        <option value="root">Timeline (All)</option>
                    </select>

                    <!-- Grouped / Expanded Toggle — only visible in Timeline (All) -->
                    <div id="toggle-group-container" class="flex items-center gap-2 px-3 py-2 bg-slate-900 border border-white/10 rounded-xl select-none">
                        <svg class="w-3.5 h-3.5 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 7a2 2 0 012-2h3.586a1 1 0 01.707.293L10.414 6.5A1 1 0 0011.121 7H19a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/></svg>
                        <span class="text-[10px] text-slate-400 font-semibold uppercase tracking-wide">Grouped</span>
                        <label class="relative inline-flex items-center cursor-pointer">
                            <input type="checkbox" id="toggle-expand-all" onchange="onToggleChanged()" class="sr-only peer">
                            <div class="w-8 h-4 bg-slate-700 peer-focus:outline-none rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border after:rounded-full after:h-3 after:w-3 after:transition-all peer-checked:bg-blue-600"></div>
                        </label>
                        <span class="text-[10px] text-slate-400 font-semibold uppercase tracking-wide">All</span>
                    </div>

                    <select id="select-sort" onchange="loadGalleryData()" class="bg-slate-900 border border-white/10 rounded-xl px-3 py-2 text-xs text-slate-300 focus:outline-none focus:border-blue-500">
                        <option value="time-desc">Newest First</option>
                        <option value="time-asc">Oldest First</option>
                        <option value="name-asc">Name (A-Z)</option>
                        <option value="size-desc">Largest First</option>
                    </select>

                    <button onclick="loadGalleryData()" class="p-2 bg-slate-900 border border-white/10 rounded-xl text-slate-400 hover:text-white transition-colors">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
                    </button>
                </div>

            </header>

            <!-- Timeline Filter Bar -->
            <div class="flex items-center gap-3 py-2 border-y border-white/5 overflow-x-auto custom-scrollbar">
                <span class="text-xs text-slate-500 font-bold uppercase tracking-wider mr-2">Timeline:</span>
                <div id="timeline-filters-container" class="flex items-center gap-2">
                    <button class="px-3 py-1.5 rounded-lg text-xs bg-blue-600 text-white font-medium">All</button>
                </div>
            </div>

            <!-- Batch Action Bar (Top) -->
            <div id="batch-action-bar" style="display: none;" class="flex items-center justify-between p-4 bg-slate-900/80 backdrop-blur-md border border-blue-500/20 rounded-2xl mb-4 transition-all duration-300">
                <div class="flex items-center gap-3">
                    <span id="batch-count-txt" class="text-sm font-bold text-white">0 files selected</span>
                    <span class="text-xs text-slate-400">| Perform batch operations</span>
                </div>
                <div class="flex items-center gap-2">
                    <button onclick="downloadSelected()" class="inline-flex items-center gap-1.5 px-3 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl text-xs font-semibold transition-all">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4"/></svg>
                        Download Selected
                    </button>
                    <button id="btn-batch-delete" onclick="deleteSelected()" class="inline-flex items-center gap-1.5 px-3 py-2 bg-rose-600/10 hover:bg-rose-600 text-rose-500 hover:text-white rounded-xl text-xs font-semibold transition-all border border-rose-500/20">
                        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                        Delete Selected
                    </button>
                </div>
            </div>

            <!-- Grid Gallery -->
            <div class="flex-1 overflow-y-auto pr-2 custom-scrollbar min-h-[300px]">
                <div id="gallery-grid" class="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-4">
                    <!-- Dynamic Items -->
                </div>
                <div id="gallery-empty" class="hidden flex-col items-center justify-center py-20 text-slate-500">
                    <svg class="w-12 h-12 text-slate-600 mb-3" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M5 8h14M5 8a2 2 0 110-4h14a2 2 0 110 4M5 8v10a2 2 0 002 2h10a2 2 0 002-2V8m-9 4h4"/></svg>
                    <span>No matching vault items found</span>
                </div>
            </div>
        </div>

        <!-- ====== VIEW: NATIVE UPLOADER ====== -->
        <div id="view-uploader" class="p-10 flex flex-col h-full space-y-6 hidden">
            <header>
                <h1 class="text-3xl font-bold tracking-tight">Native Multi-file Uploader</h1>
                <p class="text-sm text-slate-400 mt-1">Upload high-res files directly with background performance and date preservation.</p>
            </header>

            <div class="grid grid-cols-3 gap-8 flex-1 overflow-hidden min-h-[300px]">
                <!-- Upload Drop Zone -->
                <div class="col-span-2 glass rounded-3xl border-2 border-dashed border-white/10 hover:border-blue-500/40 transition-all p-8 flex flex-col items-center justify-center text-center group cursor-pointer" onclick="triggerNativeUpload()">
                    <div class="w-16 h-16 bg-blue-600/10 border border-blue-500/20 group-hover:border-blue-500/40 rounded-2xl flex items-center justify-center text-blue-400 mb-4 transition-colors">
                        <svg class="w-8 h-8" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"/></svg>
                    </div>
                    <h2 class="text-lg font-bold mb-1">Click to select files</h2>
                    <p class="text-xs text-slate-500 max-w-sm mb-4">Opens the native OS file picker. EXIF creation dates will be fully preserved in the backend.</p>
                    
                    <div class="flex items-center gap-3">
                        <span class="text-xs text-slate-400">Destination Context:</span>
                        <select id="uploader-context" onclick="event.stopPropagation()" class="bg-slate-900 border border-white/10 rounded-xl px-3 py-1.5 text-xs text-slate-300 focus:outline-none">
                            <option value="root">root (Timeline)</option>
                        </select>
                    </div>
                </div>

                <!-- Progress Monitor -->
                <div class="glass rounded-3xl p-6 border border-white/5 flex flex-col h-full overflow-hidden">
                    <h3 class="font-bold text-sm mb-4 text-slate-300 border-b border-white/5 pb-3">Background Status</h3>
                    
                    <div id="uploader-idle-state" class="flex-1 flex flex-col items-center justify-center text-center text-slate-500">
                        <svg class="w-10 h-10 text-slate-600 mb-2" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M9 12l2 2 4-4M7.835 4.697a3.42 3.42 0 001.946-.806 3.42 3.42 0 014.438 0 3.42 3.42 0 001.946.806 3.42 3.42 0 013.138 3.138 3.42 3.42 0 00.806 1.946 3.42 3.42 0 010 4.438 3.42 3.42 0 00-.806 1.946 3.42 3.42 0 01-3.138 3.138 3.42 3.42 0 00-1.946.806 3.42 3.42 0 01-4.438 0 3.42 3.42 0 00-1.946-.806 3.42 3.42 0 01-3.138-3.138 3.42 3.42 0 00-.806-1.946 3.42 3.42 0 010-4.438 3.42 3.42 0 00.806-1.946 3.42 3.42 0 013.138-3.138z"/></svg>
                        <span class="text-xs">No active uploads</span>
                    </div>

                    <div id="uploader-active-state" class="hidden flex-1 flex flex-col justify-between py-4">
                        <div class="space-y-4">
                            <div>
                                <span class="text-[10px] text-slate-500 uppercase font-bold tracking-wider block mb-1">Current File</span>
                                <span id="txt-upload-filename" class="text-xs font-semibold truncate block">file_name.jpg</span>
                            </div>

                            <div>
                                <span class="text-[10px] text-slate-500 uppercase font-bold tracking-wider block mb-1">Queue Progress</span>
                                <span id="txt-upload-queue" class="text-xs font-bold text-blue-400">1 of 10 completed</span>
                            </div>

                            <div class="space-y-1">
                                <div class="flex justify-between items-center text-[10px] text-slate-400">
                                    <span>Progress</span>
                                    <span id="txt-upload-percent">0%</span>
                                </div>
                                <div class="w-full bg-white/5 h-2 rounded-full overflow-hidden">
                                    <div id="bar-upload-percent" class="bg-blue-500 h-full transition-all duration-300" style="width: 0%"></div>
                                </div>
                            </div>
                        </div>

                        <div class="p-4 bg-blue-500/5 border border-blue-500/10 rounded-2xl flex items-center gap-3">
                            <div class="w-2 h-2 bg-blue-500 rounded-full animate-ping"></div>
                            <span class="text-xs text-slate-400">Streaming background upload...</span>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- ====== VIEW: CONNECT REMOTE ====== -->
        <div id="view-remote" class="p-10 space-y-6 hidden">
            <header>
                <h1 class="text-3xl font-bold tracking-tight">Connect to Remote Vault</h1>
                <p class="text-sm text-slate-400 mt-1">Link your desktop application client to a remote central storage (like a Raspberry Pi).</p>
            </header>

            <div class="glass rounded-3xl p-8 max-w-2xl border border-white/5 space-y-6">
                <form id="remote-form" class="space-y-5" onsubmit="event.preventDefault(); linkRemoteVault();">
                    <div class="space-y-2">
                        <label class="block text-sm font-semibold text-blue-300">Server API URL</label>
                        <p class="text-xs text-slate-500">Address of your remote Vault Ingestor server.</p>
                        <input type="text" id="input-remote-url" placeholder="e.g.: http://192.168.1.148:8001" class="w-full bg-slate-900/50 border border-white/10 rounded-xl px-4 py-3 text-white text-sm focus:outline-none focus:border-blue-500 transition-colors">
                    </div>

                    <div class="space-y-2">
                        <label class="block text-sm font-semibold text-blue-300">Linking PIN (6 digits)</label>
                        <p class="text-xs text-slate-500">The temporary PIN generated on your server's local console screen.</p>
                        <input type="text" id="input-remote-pin" placeholder="e.g.: 123456" class="w-full bg-slate-900/50 border border-white/10 rounded-xl px-4 py-3 text-white text-sm tracking-widest font-mono text-center focus:outline-none focus:border-blue-500 transition-colors">
                    </div>

                    <div id="remote-error-msg" class="text-sm text-rose-400 font-medium hidden"></div>

                    <div class="pt-4 flex items-center justify-between border-t border-white/5">
                        <button type="button" onclick="disconnectRemoteVault()" class="text-xs text-slate-400 hover:text-white font-medium">Reset connection to Local Host</button>
                        <button type="submit" id="remote-btn" class="bg-blue-600 hover:bg-blue-500 text-white text-sm px-8 py-3 rounded-xl font-semibold transition-colors shadow-lg shadow-blue-500/20">Link Server</button>
                    </div>
                </form>
            </div>
        </div>

        <!-- ====== VIEW: MAP EXPLORER ====== -->
        <div id="view-map" class="p-10 flex flex-col h-full space-y-6 hidden">
            <header class="flex justify-between items-center">
                <div>
                    <h1 class="text-3xl font-bold tracking-tight">Map Explorer</h1>
                    <p class="text-sm text-slate-400 mt-1">Explore your vault items placed on a world map.</p>
                </div>
                <button onclick="loadMapData()" class="p-2.5 glass rounded-xl hover:bg-white/10 transition-all text-blue-400 shadow-md">
                    <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
                </button>
            </header>

            <div class="glass rounded-3xl p-2 flex-1 flex flex-col overflow-hidden min-h-[450px] border border-white/5 relative">
                <div id="main-map" class="w-full h-full rounded-2xl overflow-hidden z-10" style="min-height: 450px;"></div>
            </div>
        </div>

    </div>

    <!-- ====== MEDIA PREVIEWER LIGHTBOX MODAL ====== -->
    <div id="lightbox-modal" class="fixed inset-0 bg-slate-950/90 z-50 flex items-center justify-center p-6 hidden">
        <div class="glass w-full max-w-5xl h-[85vh] rounded-3xl overflow-hidden border border-white/10 flex shadow-2xl relative">
            
            <!-- Close Button -->
            <button onclick="closeLightbox()" class="absolute top-4 right-4 z-20 p-2.5 bg-black/60 hover:bg-black/90 rounded-full text-slate-300 hover:text-white transition-all">
                <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M6 18L18 6M6 6l12 12"/></svg>
            </button>

            <!-- Left Container: Asset Display -->
            <div class="flex-1 bg-black/40 flex items-center justify-center p-4 relative overflow-hidden">
                <div id="lightbox-loading" class="absolute flex flex-col items-center justify-center text-slate-500">
                    <div class="w-8 h-8 border-4 border-blue-500 border-t-transparent rounded-full animate-spin mb-2"></div>
                    <span class="text-xs">Loading media...</span>
                </div>
                
                <img id="lightbox-img" src="" alt="Lightbox asset" class="max-h-full max-w-full object-contain select-none shadow-2xl hidden">
                <video id="lightbox-video" controls class="max-h-full max-w-full hidden"></video>
                
                <!-- Document Placeholder -->
                <div id="lightbox-doc-placeholder" class="hidden flex-col items-center justify-center text-slate-500">
                    <svg class="w-20 h-20 text-slate-700 mb-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/></svg>
                    <span id="lightbox-doc-name" class="text-sm font-semibold mb-2">document_file.pdf</span>
                    <span class="text-xs text-slate-600">Preview not supported inside layout</span>
                </div>
            </div>

            <!-- Right Container: Metadata & Control Pane -->
            <div class="w-[320px] border-l border-white/5 p-6 flex flex-col justify-between flex-shrink-0 h-full">
                <div class="space-y-6 overflow-y-auto pr-1 custom-scrollbar">
                    <div>
                        <span id="lbl-lightbox-context" class="inline-block text-[9px] bg-blue-500/10 text-blue-400 font-bold px-2 py-0.5 rounded-full uppercase tracking-wider mb-2">Folder: root</span>
                        <h2 id="lbl-lightbox-filename" class="text-base font-bold break-all leading-snug">asset_name_placeholder.jpg</h2>
                    </div>

                    <div class="space-y-4 border-t border-white/5 pt-4">
                        <div>
                            <span class="text-[10px] text-slate-500 uppercase font-bold tracking-wider block mb-1">Creation Date</span>
                            <span id="lbl-lightbox-date" class="text-xs text-slate-300 font-medium">YYYY-MM-DD HH:MM:SS</span>
                        </div>

                        <div>
                            <span class="text-[10px] text-slate-500 uppercase font-bold tracking-wider block mb-1">File Size</span>
                            <span id="lbl-lightbox-size" class="text-xs text-slate-300 font-medium">0.00 MB</span>
                        </div>

                        <div id="row-lightbox-gps" class="hidden space-y-2">
                            <div>
                                <span class="text-[10px] text-slate-500 uppercase font-bold tracking-wider block mb-1">GPS Coordinates</span>
                                <span id="lbl-lightbox-gps" class="text-xs text-blue-400 font-medium">--,--</span>
                            </div>
                            <div id="row-lightbox-address" style="display: none;">
                                <span class="text-[10px] text-slate-500 uppercase font-bold tracking-wider block mb-1">Location</span>
                                <span id="lbl-lightbox-address" class="text-xs text-slate-300 font-medium block">--</span>
                            </div>
                            <div id="lightbox-minimap" class="h-32 w-full rounded-xl border border-white/10 overflow-hidden mt-2 z-10" style="display: none;"></div>
                        </div>
                    </div>
                </div>

                <div class="space-y-3 pt-6 border-t border-white/5">
                    <button onclick="triggerLocalOpen()" class="w-full bg-blue-600 hover:bg-blue-500 text-white font-semibold text-xs py-2.5 rounded-xl transition-colors flex items-center justify-center gap-1.5 shadow-lg shadow-blue-500/10">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14"/></svg>
                        Open Locally on PC
                    </button>

                    <button id="btn-lightbox-edit-gps" onclick="openGPSEditModal()" class="w-full bg-slate-900 border border-white/10 hover:border-white/20 text-slate-300 hover:text-white font-semibold text-xs py-2.5 rounded-xl transition-all flex items-center justify-center gap-1.5">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"/><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 11a3 3 0 11-6 0 3 3 0 016 0z"/></svg>
                        Edit Location
                    </button>
                    
                    <button id="btn-lightbox-download" onclick="downloadLightboxAsset()" class="w-full bg-slate-900 border border-white/10 hover:border-white/20 text-slate-300 hover:text-white font-semibold text-xs py-2.5 rounded-xl transition-all flex items-center justify-center gap-1.5">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4"/></svg>
                        Download File
                    </button>

                    <button id="btn-lightbox-delete" onclick="triggerDeleteAsset()" class="w-full bg-rose-600/10 hover:bg-rose-600 text-rose-500 hover:text-white font-semibold text-xs py-2.5 rounded-xl transition-all flex items-center justify-center gap-1.5">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"/></svg>
                        Delete Permanently
                    </button>
                </div>
            </div>
        </div>
    </div>

    <!-- ====== GPS EDIT MODAL ====== -->
    <div id="gps-edit-modal" class="fixed inset-0 bg-slate-950/90 z-[60] flex items-center justify-center p-6 hidden">
        <div class="glass w-full max-w-2xl rounded-3xl p-6 border border-white/10 shadow-2xl relative flex flex-col max-h-[90vh]">
            <h2 class="text-xl font-bold mb-1">Edit Location</h2>
            <p class="text-xs text-slate-400 mb-4">Search or click on the map to set coordinates.</p>
            
            <div class="flex gap-2 mb-4">
                <input type="text" id="input-gps-search" placeholder="Search location (e.g. Madrid, Central Park)..." class="flex-1 bg-slate-900/50 border border-white/10 rounded-xl px-4 py-2 text-white text-sm focus:outline-none focus:border-blue-500 transition-colors">
                <button onclick="searchLocationGPS()" class="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-white text-xs font-bold rounded-xl transition-colors">Search</button>
            </div>

            <div id="gps-picker-map" class="w-full h-64 bg-slate-800 rounded-xl mb-4 z-10 border border-white/10"></div>

            <div class="grid grid-cols-2 gap-4 mb-2">
                <div>
                    <label class="block text-xs font-semibold text-blue-300 mb-1">Latitude</label>
                    <input type="text" id="input-gps-lat" placeholder="e.g. 40.4168" onchange="updateGpsPickerFromInputs()" class="w-full bg-slate-900/50 border border-white/10 rounded-xl px-4 py-2 text-white text-sm focus:outline-none focus:border-blue-500 transition-colors">
                </div>
                <div>
                    <label class="block text-xs font-semibold text-blue-300 mb-1">Longitude</label>
                    <input type="text" id="input-gps-lon" placeholder="e.g. -3.7038" onchange="updateGpsPickerFromInputs()" class="w-full bg-slate-900/50 border border-white/10 rounded-xl px-4 py-2 text-white text-sm focus:outline-none focus:border-blue-500 transition-colors">
                </div>
            </div>
            <div id="gps-edit-error" class="text-xs text-rose-400 font-medium hidden"></div>

            <div class="mt-auto pt-4 flex items-center justify-end gap-2 border-t border-white/10">
                <button onclick="closeGPSEditModal()" class="px-4 py-2 text-xs font-semibold text-slate-300 hover:text-white transition-colors">Cancel</button>
                <button onclick="saveGPSData()" id="btn-save-gps" class="px-5 py-2.5 bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold rounded-xl shadow-lg shadow-blue-500/20 transition-all">Save Location</button>
            </div>
        </div>
    </div>

    <!-- Script Block -->
    <script>
        let activeConnection = null;
        let activeGalleryItems = [];
        let activePreviewItem = null;
        let activeTimelineFilter = 'All';
        let selectModeActive = false;
        let selectedItemIds = new Set();
        let gpsPickerMap = null;
        let gpsPickerMarker = null;

        async function downloadFileFromUrl(url, filename, isPost = false, bodyData = null) {
            try {
                let relativeUrl = url;
                if (url.startsWith(activeConnection.url)) {
                    relativeUrl = url.substring(activeConnection.url.length);
                }
                
                const postDataStr = bodyData ? JSON.stringify(bodyData) : null;
                const res = await window.pywebview.api.download_url_to_file(relativeUrl, filename, isPost, postDataStr);
                if (res.success) {
                    // Downloaded successfully
                } else if (res.message !== "Cancelled") {
                    alert("Download failed: " + res.message);
                }
            } catch (e) {
                alert("Error downloading file: " + e.message);
            }
        }

        function openGPSEditModal() {
            if (!activePreviewItem) return;
            
            if (activeConnection && activeConnection.role !== 'admin') {
                alert("You don't have permission to edit locations.");
                return;
            }
            
            document.getElementById('gps-edit-error').style.display = 'none';
            document.getElementById('gps-edit-error').innerText = '';
            document.getElementById('input-gps-search').value = '';
            
            let currentLat = "";
            let currentLon = "";
            if (activePreviewItem.gps && typeof activePreviewItem.gps.lat === 'number') {
                currentLat = activePreviewItem.gps.lat;
                currentLon = activePreviewItem.gps.lon;
            }
            
            document.getElementById('input-gps-lat').value = currentLat;
            document.getElementById('input-gps-lon').value = currentLon;
            
            document.getElementById('gps-edit-modal').classList.remove('hidden');
            
            // Give the browser a moment to render the modal before initializing the map
            setTimeout(() => {
                initGpsPickerMap(currentLat, currentLon);
            }, 100);
        }

        function initGpsPickerMap(lat, lon) {
            if (!gpsPickerMap) {
                gpsPickerMap = L.map('gps-picker-map').setView([0, 0], 2);
                L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                    maxZoom: 19,
                    attribution: '© OpenStreetMap'
                }).addTo(gpsPickerMap);
                
                gpsPickerMap.on('click', function(e) {
                    document.getElementById('input-gps-lat').value = e.latlng.lat.toFixed(6);
                    document.getElementById('input-gps-lon').value = e.latlng.lng.toFixed(6);
                    updateGpsPickerMarker(e.latlng.lat, e.latlng.lng);
                });
            }

            // Force map to recalculate its size since it was hidden
            gpsPickerMap.invalidateSize();

            let initialLat = 0;
            let initialLon = 0;
            let zoomLevel = 2;

            if (lat !== "" && lon !== "") {
                initialLat = parseFloat(lat);
                initialLon = parseFloat(lon);
                zoomLevel = 13;
            }

            gpsPickerMap.setView([initialLat, initialLon], zoomLevel);
            updateGpsPickerMarker(initialLat, initialLon);
        }

        function updateGpsPickerMarker(lat, lon) {
            if (lat === 0 && lon === 0) {
                if (gpsPickerMarker) {
                    gpsPickerMap.removeLayer(gpsPickerMarker);
                    gpsPickerMarker = null;
                }
                return;
            }
            
            if (gpsPickerMarker) {
                gpsPickerMarker.setLatLng([lat, lon]);
            } else {
                gpsPickerMarker = L.marker([lat, lon]).addTo(gpsPickerMap);
            }
        }

        function updateGpsPickerFromInputs() {
            const lat = parseFloat(document.getElementById('input-gps-lat').value);
            const lon = parseFloat(document.getElementById('input-gps-lon').value);
            
            if (!isNaN(lat) && !isNaN(lon)) {
                gpsPickerMap.setView([lat, lon], 13);
                updateGpsPickerMarker(lat, lon);
            }
        }

        async function searchLocationGPS() {
            const query = document.getElementById('input-gps-search').value.trim();
            if (!query) return;

            try {
                const response = await fetch(`https://nominatim.openstreetmap.org/search?format=json&q=${encodeURIComponent(query)}`);
                const data = await response.json();

                if (data && data.length > 0) {
                    const result = data[0];
                    const lat = parseFloat(result.lat);
                    const lon = parseFloat(result.lon);

                    document.getElementById('input-gps-lat').value = lat.toFixed(6);
                    document.getElementById('input-gps-lon').value = lon.toFixed(6);
                    
                    gpsPickerMap.setView([lat, lon], 13);
                    updateGpsPickerMarker(lat, lon);
                } else {
                    alert("Location not found.");
                }
            } catch (err) {
                console.error("Error searching location:", err);
                alert("Failed to search location. Check your internet connection.");
            }
        }

        function closeGPSEditModal() {
            document.getElementById('gps-edit-modal').classList.add('hidden');
        }

        async function saveGPSData() {
            if (!activePreviewItem) return;
            
            const errDiv = document.getElementById('gps-edit-error');
            const btn = document.getElementById('btn-save-gps');
            
            // Auto replace commas with dots
            let latStr = document.getElementById('input-gps-lat').value.replace(',', '.').trim();
            let lonStr = document.getElementById('input-gps-lon').value.replace(',', '.').trim();
            
            if (!latStr || !lonStr) {
                errDiv.innerText = "Both Latitude and Longitude are required.";
                errDiv.style.display = 'block';
                return;
            }
            
            const lat = parseFloat(latStr);
            const lon = parseFloat(lonStr);
            
            if (isNaN(lat) || lat < -90 || lat > 90) {
                errDiv.innerText = "Invalid Latitude. Must be a number between -90 and 90.";
                errDiv.style.display = 'block';
                return;
            }
            if (isNaN(lon) || lon < -180 || lon > 180) {
                errDiv.innerText = "Invalid Longitude. Must be a number between -180 and 180.";
                errDiv.style.display = 'block';
                return;
            }
            
            errDiv.style.display = 'none';
            btn.innerText = "Saving...";
            btn.disabled = true;
            
            try {
                const res = await fetch(`${activeConnection.url}/api/items/${activePreviewItem.id}/gps`, {
                    method: 'PUT',
                    headers: {
                        'Content-Type': 'application/json',
                        'x-device-token': activeConnection.token
                    },
                    body: JSON.stringify({ lat: lat, lon: lon })
                });
                
                if (res.ok) {
                    const data = await res.json();
                    activePreviewItem.gps = data.gps;
                    
                    document.getElementById('row-lightbox-gps').style.display = "block";
                    document.getElementById('lbl-lightbox-gps').innerText = `${data.gps.lat.toFixed(5)}, ${data.gps.lon.toFixed(5)}`;
                    
                    if (typeof updateLightboxMinimap === 'function') {
                        updateLightboxMinimap(data.gps.lat, data.gps.lon);
                    }
                    if (typeof getAddressFromCoords === 'function') {
                        getAddressFromCoords(data.gps.lat, data.gps.lon);
                    }
                    
                    loadGalleryData();
                    closeGPSEditModal();
                } else {
                    const err = await res.json();
                    errDiv.innerText = "Error: " + (err.detail || res.statusText);
                    errDiv.style.display = 'block';
                }
            } catch (e) {
                errDiv.innerText = "Connection error while updating location.";
                errDiv.style.display = 'block';
            } finally {
                btn.innerText = "Save Location";
                btn.disabled = false;
            }
        }

        async function downloadLightboxAsset() {
            if (!activePreviewItem) return;
            const item = activePreviewItem;
            const itemName = item.name || item.suggested_filename || (item.saved_path ? item.saved_path.split('/').pop().split(String.fromCharCode(92)).pop() : 'unnamed');
            await downloadFileFromUrl(`/api/media/file/${item.web_path}`, itemName, false);
        }

        function toggleSelectMode() {
            selectModeActive = !selectModeActive;
            selectedItemIds.clear();
            const btn = document.getElementById('btn-toggle-select');
            if (selectModeActive) {
                btn.innerHTML = `
                    <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>
                    Cancel
                `;
                btn.className = "inline-flex items-center gap-1.5 px-3 py-2 bg-blue-600/20 border border-blue-500/40 rounded-xl text-xs text-blue-400 font-semibold transition-all";
            } else {
                btn.innerHTML = `
                    <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-6 9l2 2 4-4"/></svg>
                    Select
                `;
                btn.className = "inline-flex items-center gap-1.5 px-3 py-2 bg-slate-900 border border-white/10 rounded-xl text-xs text-slate-300 hover:text-white transition-all";
            }
            updateBatchActionBar();
            renderFilteredGallery();
        }

        function toggleItemSelection(itemId) {
            if (selectedItemIds.has(itemId)) {
                selectedItemIds.delete(itemId);
            } else {
                selectedItemIds.add(itemId);
            }
            
            const checkbox = document.getElementById(`chk-${itemId}`);
            const card = document.getElementById(`card-${itemId}`);
            if (checkbox && card) {
                checkbox.checked = selectedItemIds.has(itemId);
                if (checkbox.checked) {
                    card.classList.add('border-blue-500', 'bg-blue-600/5');
                    card.classList.remove('border-white/5');
                } else {
                    card.classList.remove('border-blue-500', 'bg-blue-600/5');
                    card.classList.add('border-white/5');
                }
            }
            updateBatchActionBar();
        }

        function updateBatchActionBar() {
            const bar = document.getElementById('batch-action-bar');
            const countTxt = document.getElementById('batch-count-txt');
            const delBtn = document.getElementById('btn-batch-delete');
            
            if (selectModeActive && selectedItemIds.size > 0) {
                countTxt.innerText = `${selectedItemIds.size} file${selectedItemIds.size > 1 ? 's' : ''} selected`;
                if (activeConnection && activeConnection.role === 'admin') {
                    delBtn.style.display = 'inline-flex';
                } else {
                    delBtn.style.display = 'none';
                }
                bar.style.display = 'flex';
            } else {
                bar.style.display = 'none';
            }
        }

        function updateFolderActionButtons() {
            const selectedFolder = document.getElementById('select-folder').value;
            const dlFolderBtn = document.getElementById('btn-download-folder');
            const delFolderBtn = document.getElementById('btn-delete-folder');
            
            if (!dlFolderBtn || !delFolderBtn) return;
            
            if (selectedFolder === 'root') {
                dlFolderBtn.style.display = 'none';
                delFolderBtn.style.display = 'none';
            } else {
                dlFolderBtn.style.display = 'inline-flex';
                if (activeConnection && activeConnection.role === 'admin') {
                    delFolderBtn.style.display = 'inline-flex';
                } else {
                    delFolderBtn.style.display = 'none';
                }
            }
        }

        function onFolderChanged() {
            if (selectModeActive) {
                toggleSelectMode();
            }
            updateToggleVisibility();
            loadGalleryData();
        }

        async function downloadFolder() {
            const selectedFolder = document.getElementById('select-folder').value;
            if (selectedFolder === 'root') return;
            
            const url = `${activeConnection.url}/api/folders/${selectedFolder}/download`;
            const filename = `${selectedFolder}.zip`;
            
            await downloadFileFromUrl(url, filename, false);
        }

        async function deleteFolder() {
            const selectedFolder = document.getElementById('select-folder').value;
            if (selectedFolder === 'root') return;
            
            if (confirm(`Are you sure you want to permanently delete the folder "${selectedFolder}" and all its contents?`)) {
                try {
                    const res = await fetch(`${activeConnection.url}/api/folders/${selectedFolder}`, {
                        method: 'DELETE',
                        headers: {
                            'x-device-token': activeConnection.token
                        }
                    });
                    if (res.ok) {
                        document.getElementById('select-folder').value = 'root';
                        onFolderChanged();
                        alert(`Folder "${selectedFolder}" deleted successfully.`);
                    } else {
                        const err = await res.json();
                        alert("Error deleting folder: " + err.detail);
                    }
                } catch (e) {
                    alert("Error connecting to server to delete folder.");
                }
            }
        }

        async function downloadSelected() {
            if (selectedItemIds.size === 0) return;
            
            const ids = Array.from(selectedItemIds);
            const postDataStr = JSON.stringify({ ids: ids });
            
            try {
                const res = await window.pywebview.api.download_post_to_file(
                    '/api/items/batch-download',
                    'vault_selection.zip',
                    postDataStr
                );
                if (res.success) {
                    // Downloaded successfully
                } else if (res.message !== "Cancelled") {
                    alert("Download failed: " + res.message);
                }
            } catch (e) {
                alert("Error downloading file: " + e.message);
            }
        }

        async function deleteSelected() {
            if (selectedItemIds.size === 0) return;
            
            if (confirm(`¿Estás seguro de que deseas eliminar permanentemente los ${selectedItemIds.size} elementos seleccionados?`)) {
                try {
                    const ids = Array.from(selectedItemIds);
                    const res = await fetch(`${activeConnection.url}/api/items/batch-delete`, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                            'x-device-token': activeConnection.token
                        },
                        body: JSON.stringify({ ids: ids })
                    });
                    if (res.ok) {
                        toggleSelectMode();
                        loadGalleryData();
                    } else {
                        const err = await res.json();
                        alert("Delete selection failed: " + err.detail);
                    }
                } catch (e) {
                    alert("Error connecting to server to delete selection.");
                }
            }
        }

        function formatBytes(bytes, decimals = 2) {
            if (!bytes || bytes === 0) return '0 Bytes';
            const k = 1024;
            const dm = decimals < 0 ? 0 : decimals;
            const sizes = ['Bytes', 'KB', 'MB', 'GB', 'TB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
        }

        let localServerActive = false;

        function switchView(viewId) {
            // Intercept server tabs if local server is inactive
            const serverViews = ['view-dashboard', 'view-config', 'view-mobile'];
            let activeViewId = viewId;
            if (!localServerActive && serverViews.includes(viewId)) {
                activeViewId = 'view-server-inactive';
            }

            document.getElementById('view-dashboard').style.display = 'none';
            document.getElementById('view-config').style.display = 'none';
            document.getElementById('view-mobile').style.display = 'none';
            document.getElementById('view-gallery').style.display = 'none';
            document.getElementById('view-uploader').style.display = 'none';
            document.getElementById('view-remote').style.display = 'none';
            document.getElementById('view-server-inactive').style.display = 'none';
            document.getElementById('view-map').style.display = 'none';
            
            document.getElementById('btn-nav-dashboard').classList.remove('nav-active');
            document.getElementById('btn-nav-config').classList.remove('nav-active');
            document.getElementById('btn-nav-mobile').classList.remove('nav-active');
            document.getElementById('btn-nav-gallery').classList.remove('nav-active');
            document.getElementById('btn-nav-map').classList.remove('nav-active');
            document.getElementById('btn-nav-uploader').classList.remove('nav-active');
            document.getElementById('btn-nav-remote').classList.remove('nav-active');
            
            document.getElementById(activeViewId).style.display = 'flex';
            
            // Still highlight the button they clicked in the sidebar
            const navBtnId = 'btn-nav-' + viewId.replace('view-', '');
            const navBtn = document.getElementById(navBtnId);
            if (navBtn) navBtn.classList.add('nav-active');
            
            if (activeViewId === 'view-server-inactive') {
                updateServerSetupUI();
            } else {
                if(viewId === 'view-config') loadConfig();
                if(viewId === 'view-mobile') generatePairing();
                if(viewId === 'view-gallery') loadGalleryData();
                if(viewId === 'view-uploader') populateContextDropdowns();
                if(viewId === 'view-map') initMapExplorer();
            }
        }

        async function fetchWithTimeout(resource, options = {}) {
            const { timeout = 3000 } = options;
            const controller = new AbortController();
            const id = setTimeout(() => controller.abort(), timeout);
            try {
                const response = await fetch(resource, {
                    ...options,
                    signal: controller.signal
                });
                clearTimeout(id);
                return response;
            } catch (e) {
                clearTimeout(id);
                throw e;
            }
        }

        async function verifyConnection() {
            try {
                if (!window.pywebview || !window.pywebview.api) {
                    setTimeout(verifyConnection, 50);
                    return false;
                }
                const conn = await window.pywebview.api.get_client_connection();
                activeConnection = conn;
                
                document.getElementById('indicator-client-url').innerText = conn.url;
                
                // Fetch stats as ping (Timeout of 2 seconds)
                const response = await fetchWithTimeout(`${conn.url}/api/auth/me`, {
                    headers: { 'x-device-token': conn.token },
                    timeout: 2000
                });
                
                if (response.ok) {
                    const data = await response.json();
                    document.getElementById('indicator-client-status').className = "w-2 h-2 bg-emerald-500 rounded-full animate-pulse";
                    document.getElementById('indicator-client-status-txt').innerText = `Connected (${data.role})`;
                    return true;
                } else {
                    throw new Error("Auth failed");
                }
            } catch (e) {
                document.getElementById('indicator-client-status').className = "w-2 h-2 bg-rose-500 rounded-full";
                document.getElementById('indicator-client-status-txt').innerText = "Offline / Connection lost";
                return false;
            }
        }

        async function generatePairing() {
            try {
                const response = await fetch('/api/auth/request');
                const data = await response.json();
                document.getElementById('pairing-pin').innerText = data.pin;
                document.getElementById('pairing-qr').src = '/api/auth/qr?t=' + Date.now();
            } catch (e) {
                console.error(e);
            }
        }

        async function authHeaders() {
            return {
                'Content-Type': 'application/json',
                'x-device-token': (typeof activeConnection !== 'undefined' && activeConnection && activeConnection.token) ? activeConnection.token : ''
            };
        }

        async function loadConfig() {
            try {
                const headers = await authHeaders();
                const response = await fetch('/api/config', { headers });
                if (!response.ok) return;
                const data = await response.json();
                const storageInput = document.getElementById('input-STORAGE_DIR');
                const remoteInput = document.getElementById('input-ENABLE_REMOTE_ACCESS');
                if (storageInput && data.STORAGE_DIR !== undefined) storageInput.value = data.STORAGE_DIR;
                if (remoteInput && data.ENABLE_REMOTE_ACCESS !== undefined) remoteInput.checked = String(data.ENABLE_REMOTE_ACCESS).toLowerCase() === 'true';
            } catch (err) {
                console.error(err);
            }
        }

        async function saveConfig() {
            const saveBtn = document.getElementById('save-btn');
            const saveMsg = document.getElementById('save-message');
            const storageInput = document.getElementById('input-STORAGE_DIR');
            const remoteInput = document.getElementById('input-ENABLE_REMOTE_ACCESS');

            if (saveBtn) { saveBtn.innerText = 'Saving...'; saveBtn.disabled = true; }

            try {
                const headers = await authHeaders();
                const storageVal = storageInput ? storageInput.value.trim() : '';
                const remoteVal = remoteInput && remoteInput.checked ? 'true' : 'false';

                const res1 = await fetch('/api/config', {
                    method: 'POST',
                    headers: headers,
                    body: JSON.stringify({ key: 'STORAGE_DIR', value: storageVal })
                });

                const res2 = await fetch('/api/config', {
                    method: 'POST',
                    headers: headers,
                    body: JSON.stringify({ key: 'ENABLE_REMOTE_ACCESS', value: remoteVal })
                });

                if (res1.ok && res2.ok) {
                    addLog('[Config] Server config updated. Restart local server to apply some parameters.');
                    if (saveMsg) saveMsg.style.display = 'block';
                    setTimeout(() => { if (saveMsg) saveMsg.style.display = 'none'; }, 3000);
                } else {
                    addLog('[Config] No se pudo actualizar la configuración (se requiere token de administrador).');
                }
            } catch (err) {
                console.error(err);
                addLog('[Config] Error de conexión al guardar la configuración.');
            } finally {
                if (saveBtn) { saveBtn.innerText = 'Save Changes'; saveBtn.disabled = false; }
            }
        }

        async function updateStats() {
            try {
                const headers = await authHeaders();
                const response = await fetch('/api/system/status', { headers });
                if (!response.ok) return;
                const data = await response.json();

                if (data.disk) {
                    const diskText = document.getElementById('disk-text');
                    const diskBar = document.getElementById('disk-bar');
                    if (diskText) diskText.innerText = Math.round(data.disk.percent) + '%';
                    if (diskBar) diskBar.style.width = `${data.disk.percent}%`;
                }

                if (data.cpu) {
                    const cpuText = document.getElementById('cpu-text');
                    const cpuBar = document.getElementById('cpu-bar');
                    if (cpuText) cpuText.innerText = Math.round(data.cpu.percent) + '%';
                    if (cpuBar) cpuBar.style.width = `${data.cpu.percent}%`;
                }

                if (data.ram) {
                    const ramText = document.getElementById('ram-text');
                    const ramBar = document.getElementById('ram-bar');
                    if (ramText) ramText.innerText = Math.round(data.ram.percent) + '%';
                    if (ramBar) ramBar.style.width = `${data.ram.percent}%`;
                }
            } catch (err) {
                console.error(err);
            }
        }

        async function fetchLogs() {
            try {
                const headers = await authHeaders();
                const response = await fetch('/api/system/logs', { headers });
                if (!response.ok) return;
                const data = await response.json();

                let logsArray = [];
                if (Array.isArray(data)) {
                    logsArray = data;
                } else if (data && Array.isArray(data.logs)) {
                    logsArray = data.logs;
                }

                const logContainer = document.getElementById('log-container');
                if (!logContainer) return;

                logContainer.innerHTML = '';
                logsArray.forEach(item => {
                    const div = document.createElement('div');
                    div.innerText = typeof item === 'object' ? JSON.stringify(item) : String(item);
                    logContainer.appendChild(div);
                });

                logContainer.scrollTop = logContainer.scrollHeight;
            } catch (err) {
                console.error(err);
            }
        }
        // Vault Client Gallery explorer functions
        async function loadGalleryData() {
            if (!activeConnection) return;
            const grid = document.getElementById('gallery-grid');
            const empty = document.getElementById('gallery-empty');
            grid.innerHTML = "";
            empty.style.display = "none";

            try {
                // Fetch items list with 4s timeout
                const resItems = await fetchWithTimeout(`${activeConnection.url}/api/items`, {
                    headers: { 'x-device-token': activeConnection.token },
                    timeout: 4000
                });
                if (!resItems.ok) throw new Error("Could not load gallery");
                const list = await resItems.json();
                const uniqueMap = new Map();
                list.forEach(item => {
                    uniqueMap.set(item.id, item);
                });
                activeGalleryItems = Array.from(uniqueMap.values());
                
                // Fetch folders list with 4s timeout
                const resFolders = await fetchWithTimeout(`${activeConnection.url}/api/folders`, {
                    headers: { 'x-device-token': activeConnection.token },
                    timeout: 4000
                });
                if (resFolders.ok) {
                    const fList = await resFolders.json();
                    const selector = document.getElementById('select-folder');
                    const uploaderSelector = document.getElementById('uploader-context');
                    
                    const savedFVal = selector.value;
                    const savedUVal = uploaderSelector.value;
                    
                    selector.innerHTML = '<option value="root">Timeline (All)</option>';
                    uploaderSelector.innerHTML = '<option value="root">root (Timeline)</option>';
                    
                    fList.forEach(folder => {
                        if (folder !== 'root' && !/^\\d{4}$/.test(folder)) {
                            selector.innerHTML += `<option value="${folder}">${folder}</option>`;
                            uploaderSelector.innerHTML += `<option value="${folder}">${folder}</option>`;
                        }
                    });
                    selector.value = savedFVal;
                    uploaderSelector.value = savedUVal;
                }

                renderFilteredGallery();
            } catch (e) {
                console.error(e);
            }
        }

        function populateContextDropdowns() {
            loadGalleryData();
        }

        // ── Toggle visibility helper ────────────────────────────────────────
        function updateToggleVisibility() {
            const selectedFolder = document.getElementById('select-folder').value;
            const toggleContainer = document.getElementById('toggle-group-container');
            if (!toggleContainer) return;
            toggleContainer.style.display = selectedFolder === 'root' ? 'flex' : 'none';
        }

        function onToggleChanged() {
            renderFilteredGallery();
        }

        // ── New folder helper ───────────────────────────────────────────────
        async function promptCreateFolder() {
            const name = prompt('Nombre de la nueva carpeta:', '');
            if (!name || !name.trim()) return;
            const trimmed = name.trim();
            if (trimmed.toLowerCase() === 'root') {
                alert('"root" es un nombre reservado. Elige otro.');
                return;
            }
            try {
                const res = await window.pywebview.api.create_folder(trimmed);
                if (res.success) {
                    await loadGalleryData();
                    // Select the newly created folder
                    const sel = document.getElementById('select-folder');
                    if (sel) {
                        sel.value = trimmed;
                        onFolderChanged();
                    }
                } else {
                    alert('Error al crear la carpeta: ' + (res.message || 'Error desconocido'));
                }
            } catch (e) {
                alert('Error al crear la carpeta: ' + e.message);
            }
        }

        // ── Gallery render helpers ──────────────────────────────────────────
        function buildItemCard(item, selectedFolder) {
            const itemName = item.name || item.suggested_filename || (item.saved_path ? item.saved_path.split('/').pop().split(String.fromCharCode(92)).pop() : 'unnamed');
            const lastDot = itemName.lastIndexOf('.');
            const ext = lastDot !== -1 ? itemName.substring(lastDot).toLowerCase() : '';
            const isImage = ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic', '.heif'].includes(ext);
            const isVideo = ['.mp4', '.mov', '.avi', '.mkv'].includes(ext);

            let thumbSrc = "";
            if (isImage || isVideo) {
                thumbSrc = `${activeConnection.url}/api/media/thumbnail/${item.id}?token=${activeConnection.token}`;
            }

            const itemDiv = document.createElement('div');
            itemDiv.id = `card-${item.id}`;

            const isSelected = selectModeActive && selectedItemIds.has(item.id);
            itemDiv.className = `glass rounded-2xl overflow-hidden card-hover border cursor-pointer relative group flex flex-col justify-between aspect-square transition-all duration-300 ${
                isSelected ? 'border-blue-500 bg-blue-600/5' : 'border-white/5'
            }`;

            itemDiv.onclick = (e) => {
                if (selectModeActive) {
                    e.stopPropagation();
                    toggleItemSelection(item.id);
                } else {
                    openLightbox(item);
                }
            };

            let mediaBlock = "";
            if (thumbSrc) {
                mediaBlock = `<img src="${thumbSrc}" class="w-full h-full object-cover select-none group-hover:scale-105 transition-all duration-500" loading="lazy">`;
            } else {
                mediaBlock = `
                <div class="w-full h-full bg-slate-900/50 flex flex-col items-center justify-center p-3 text-slate-500">
                    <svg class="w-10 h-10 mb-1" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/></svg>
                    <span class="text-[10px] uppercase font-bold text-slate-600 truncate max-w-full">${ext.replace('.', '')}</span>
                </div>`;
            }

            let checkboxHtml = "";
            if (selectModeActive) {
                checkboxHtml = `
                    <div class="absolute top-3 left-3 z-10" onclick="event.stopPropagation(); toggleItemSelection('${item.id}');">
                        <input type="checkbox" id="chk-${item.id}" ${isSelected ? 'checked' : ''} class="w-4 h-4 rounded text-blue-600 focus:ring-blue-500 bg-slate-900 border-white/10 pointer-events-none">
                    </div>
                `;
            }

            const hasGps = isImage && item.gps && Number.isFinite(item.gps.lat) && Number.isFinite(item.gps.lon) && item.gps.lat >= -90 && item.gps.lat <= 90 && item.gps.lon >= -180 && item.gps.lon <= 180;
            const gpsBadgeHtml = hasGps ? '<div class="absolute top-3 right-3 z-10 pointer-events-none bg-slate-950/75 rounded-full p-1 text-sky-400 shadow" title="Con ubicación GPS"><svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M17.657 16.657L13.414 20.9a1.998 1.998 0 01-2.827 0l-4.244-4.243a8 8 0 1111.314 0z"></path><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 11a3 3 0 11-6 0 3 3 0 016 0z"></path></svg></div>' : '';

            let contextBadgeHtml = "";
            if (selectedFolder === 'root' && item.context && item.context !== 'root' && item.context !== 'default') {
                contextBadgeHtml = `
                    <div class="absolute ${hasGps ? 'top-11' : 'top-3'} right-3 z-10 px-2 py-0.5 bg-slate-950/80 backdrop-blur-md border border-white/10 rounded-full text-[9px] font-bold text-blue-400 tracking-wide uppercase select-none pointer-events-none shadow-md">
                        ${item.context}
                    </div>
                `;
            }

            itemDiv.innerHTML = `
                <div class="w-full flex-1 overflow-hidden relative bg-black/20">
                    ${checkboxHtml}
                    ${gpsBadgeHtml}
                    ${contextBadgeHtml}
                    ${mediaBlock}
                </div>
                <div class="p-3 bg-slate-950/80 border-t border-white/5 flex flex-col">
                    <span class="text-xs font-semibold truncate text-slate-200 block">${itemName}</span>
                    <span class="text-[10px] text-slate-500 mt-0.5 block">${item.timestamp ? item.timestamp.substring(0, 10) : 'No Date'}</span>
                </div>
            `;

            return itemDiv;
        }

        function renderFolderCard(folderName, items) {
            const folderDiv = document.createElement('div');
            folderDiv.className = `glass rounded-2xl overflow-hidden card-hover border border-white/5 hover:border-blue-500/40 cursor-pointer relative group flex flex-col aspect-square transition-all duration-300`;

            folderDiv.onclick = () => {
                const sel = document.getElementById('select-folder');
                if (sel) {
                    sel.value = folderName;
                    onFolderChanged();
                }
            };

            // Up to 4 thumbnails for the collage
            const previewItems = items.slice(0, 4);
            let thumbsHtml = '';
            previewItems.forEach(item => {
                const iName = item.name || item.suggested_filename || 'unnamed';
                const ld = iName.lastIndexOf('.');
                const ex = ld !== -1 ? iName.substring(ld).toLowerCase() : '';
                const isImg = ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic', '.heif'].includes(ex);
                const isVid = ['.mp4', '.mov', '.avi', '.mkv'].includes(ex);
                if (isImg || isVid) {
                    const tSrc = `${activeConnection.url}/api/media/thumbnail/${item.id}?token=${activeConnection.token}`;
                    thumbsHtml += `<div class="overflow-hidden bg-black/20 relative">
                        <img src="${tSrc}" class="w-full h-full object-cover group-hover:scale-105 transition-all duration-500 select-none" loading="lazy">
                        ${isVid ? '<div class="absolute inset-0 flex items-center justify-center bg-black/30"><svg class="w-5 h-5 text-white fill-current" viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg></div>' : ''}
                    </div>`;
                } else {
                    thumbsHtml += `<div class="bg-slate-900/50 flex items-center justify-center">
                        <svg class="w-6 h-6 text-slate-600" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/></svg>
                    </div>`;
                }
            });
            // Fill remaining slots
            for (let i = previewItems.length; i < 4; i++) {
                thumbsHtml += `<div class="bg-slate-900/20"></div>`;
            }

            folderDiv.innerHTML = `
                <div class="flex-1 overflow-hidden relative">
                    <div class="absolute top-2.5 left-2.5 z-10 p-1.5 bg-slate-950/80 backdrop-blur-md border border-white/10 rounded-lg shadow">
                        <svg class="w-3.5 h-3.5 text-blue-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M3 7a2 2 0 012-2h3.586a1 1 0 01.707.293L10.414 6.5A1 1 0 0011.121 7H19a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z"/></svg>
                    </div>
                    <div class="absolute top-2.5 right-2.5 z-10 px-2 py-0.5 bg-slate-950/80 backdrop-blur-md border border-white/10 rounded-full text-[9px] font-bold text-slate-300 tracking-wide select-none pointer-events-none">
                        ${items.length} items
                    </div>
                    <div class="grid grid-cols-2 w-full h-full" style="grid-template-rows: 1fr 1fr;">
                        ${thumbsHtml}
                    </div>
                </div>
                <div class="p-3 bg-slate-950/80 border-t border-white/5 flex-shrink-0">
                    <span class="text-xs font-semibold truncate text-slate-200 block">${folderName}</span>
                    <span class="text-[10px] text-blue-400 mt-0.5 block font-medium">${items.length} elemento${items.length !== 1 ? 's' : ''}</span>
                </div>
            `;

            return folderDiv;
        }

        function renderFilteredGallery() {
            const grid = document.getElementById('gallery-grid');
            const empty = document.getElementById('gallery-empty');
            grid.innerHTML = "";

            const selectedFolder = document.getElementById('select-folder').value;
            const sortMode = document.getElementById('select-sort').value;
            const expandToggle = document.getElementById('toggle-expand-all');
            // Grouped mode: in root view and toggle is OFF (unchecked = grouped)
            const isGrouped = selectedFolder === 'root' && expandToggle && !expandToggle.checked;

            // Update UI controls
            updateFolderActionButtons();
            updateToggleVisibility();

            let filtered = [...activeGalleryItems];

            // 1. Filter by Folder
            if (selectedFolder !== 'root') {
                filtered = filtered.filter(item => item.context === selectedFolder);
            }

            // 2. Extract years for timeline filters
            const yearsMap = new Set();
            filtered.forEach(item => {
                if (item.timestamp) {
                    const year = item.timestamp.substring(0, 4);
                    if (year && !isNaN(year)) yearsMap.add(year);
                }
            });

            // Render timeline buttons
            const timelineContainer = document.getElementById('timeline-filters-container');
            timelineContainer.innerHTML = `<button onclick="filterTimeline('All')" class="px-3 py-1.5 rounded-lg text-xs font-medium ${activeTimelineFilter === 'All' ? 'bg-blue-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-white'}">All</button>`;
            Array.from(yearsMap).sort().reverse().forEach(year => {
                timelineContainer.innerHTML += `<button onclick="filterTimeline('${year}')" class="px-3 py-1.5 rounded-lg text-xs font-medium ${activeTimelineFilter === year ? 'bg-blue-600 text-white' : 'bg-slate-900 text-slate-400 hover:text-white'}">${year}</button>`;
            });

            // 3. Filter by Timeline year
            if (activeTimelineFilter !== 'All') {
                filtered = filtered.filter(item => item.timestamp && item.timestamp.startsWith(activeTimelineFilter));
            }

            if (filtered.length === 0) {
                empty.style.display = "flex";
                updateBatchActionBar();
                return;
            }
            empty.style.display = "none";

            // ── GROUPED MODE (root + toggle OFF) ───────────────────────────
            if (isGrouped) {
                // Separate items: those without a real folder vs those with one
                const soloItems = filtered.filter(item =>
                    !item.context || item.context === 'root' || item.context === 'default' || /^\\d{4}$/.test(item.context)
                );
                const folderItems = filtered.filter(item =>
                    item.context && item.context !== 'root' && item.context !== 'default' && !/^\\d{4}$/.test(item.context)
                );

                // Group folder items by context name
                const folderGroups = {};
                folderItems.forEach(item => {
                    if (!folderGroups[item.context]) folderGroups[item.context] = [];
                    folderGroups[item.context].push(item);
                });

                // Sort helper
                function sortArr(arr) {
                    if (sortMode === 'time-desc') arr.sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || ''));
                    else if (sortMode === 'time-asc') arr.sort((a, b) => (a.timestamp || '').localeCompare(b.timestamp || ''));
                    else if (sortMode === 'name-asc') arr.sort((a, b) => (a.name || '').localeCompare(b.name || ''));
                    else if (sortMode === 'size-desc') arr.sort((a, b) => (b.size || 0) - (a.size || 0));
                    return arr;
                }

                sortArr(soloItems);

                // Sort items within each folder group too
                Object.values(folderGroups).forEach(arr => sortArr(arr));

                // Build a unified render list mixing solo items and folder representatives
                const renderList = [];

                soloItems.forEach(item => {
                    const sk = sortMode === 'name-asc' ? (item.name || '') :
                               sortMode === 'size-desc' ? (item.size || 0) :
                               (item.timestamp || '');
                    renderList.push({ type: 'item', item, sortKey: sk });
                });

                Object.entries(folderGroups).forEach(([fName, fItems]) => {
                    // Use the "best" representative value for sorting
                    let sk;
                    if (sortMode === 'time-desc') sk = fItems[0].timestamp || '';
                    else if (sortMode === 'time-asc') sk = fItems[fItems.length - 1].timestamp || '';
                    else if (sortMode === 'name-asc') sk = fName;
                    else sk = fItems.reduce((acc, i) => acc + (i.size || 0), 0);
                    renderList.push({ type: 'folder', folderName: fName, folderItems: fItems, sortKey: sk });
                });

                // Sort the unified list
                if (sortMode === 'time-desc') renderList.sort((a, b) => String(b.sortKey).localeCompare(String(a.sortKey)));
                else if (sortMode === 'time-asc') renderList.sort((a, b) => String(a.sortKey).localeCompare(String(b.sortKey)));
                else if (sortMode === 'name-asc') renderList.sort((a, b) => String(a.sortKey).localeCompare(String(b.sortKey)));
                else if (sortMode === 'size-desc') renderList.sort((a, b) => Number(b.sortKey) - Number(a.sortKey));

                renderList.forEach(entry => {
                    if (entry.type === 'item') {
                        grid.appendChild(buildItemCard(entry.item, selectedFolder));
                    } else {
                        grid.appendChild(renderFolderCard(entry.folderName, entry.folderItems));
                    }
                });

                updateBatchActionBar();
                return;
            }

            // ── EXPANDED MODE (toggle ON or viewing a specific folder) ──────
            // 4. Sort
            if (sortMode === 'time-desc') {
                filtered.sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || ''));
            } else if (sortMode === 'time-asc') {
                filtered.sort((a, b) => (a.timestamp || '').localeCompare(b.timestamp || ''));
            } else if (sortMode === 'name-asc') {
                filtered.sort((a, b) => (a.name || '').localeCompare(b.name || ''));
            } else if (sortMode === 'size-desc') {
                filtered.sort((a, b) => (b.size || 0) - (a.size || 0));
            }

            filtered.forEach(item => {
                grid.appendChild(buildItemCard(item, selectedFolder));
            });

            updateBatchActionBar();
        }

        function filterTimeline(year) {
            activeTimelineFilter = year;
            renderFilteredGallery();
        }

        let lightboxMap = null;
        let lightboxMarker = null;

        function updateLightboxMinimap(lat, lon) {
            const mapDiv = document.getElementById('lightbox-minimap');
            if (!mapDiv) return;
            mapDiv.style.display = 'block';

            setTimeout(() => {
                try {
                    if (!lightboxMap) {
                        lightboxMap = L.map('lightbox-minimap', {
                            zoomControl: false,
                            attributionControl: false
                        }).setView([lat, lon], 13);
                        
                        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png').addTo(lightboxMap);
                        
                        lightboxMarker = L.marker([lat, lon]).addTo(lightboxMap);
                    } else {
                        lightboxMap.setView([lat, lon], 13);
                        lightboxMarker.setLatLng([lat, lon]);
                        lightboxMap.invalidateSize();
                    }
                } catch (e) {
                    console.error("Error updating lightbox minimap:", e);
                }
            }, 200);
        }

        function hideLightboxMinimap() {
            const mapDiv = document.getElementById('lightbox-minimap');
            if (mapDiv) mapDiv.style.display = 'none';
        }

        async function getAddressFromCoords(lat, lon) {
            const addrRow = document.getElementById('row-lightbox-address');
            const addrLbl = document.getElementById('lbl-lightbox-address');
            if (!addrLbl || !addrRow) return;
            addrRow.style.display = 'block';
            addrLbl.innerText = "Loading address...";
            try {
                const res = await fetch(`https://nominatim.openstreetmap.org/reverse?lat=${lat}&lon=${lon}&format=json&accept-language=es`, {
                    headers: {
                        'User-Agent': 'VaultIngestor/1.0'
                    }
                });
                if (res.ok) {
                    const data = await res.json();
                    if (data && data.display_name) {
                        const address = data.address;
                        const city = address.city || address.town || address.village || address.suburb || "";
                        const country = address.country || "";
                        let shortAddress = data.display_name;
                        if (city && country) {
                            shortAddress = `${city}, ${country}`;
                        }
                        addrLbl.innerText = shortAddress;
                    } else {
                        addrRow.style.display = 'none';
                    }
                } else {
                    addrRow.style.display = 'none';
                }
            } catch (e) {
                addrRow.style.display = 'none';
            }
        }

        // Lightbox Media Previewer
        async function openLightbox(item) {
            activePreviewItem = item;
            const modal = document.getElementById('lightbox-modal');
            const loading = document.getElementById('lightbox-loading');
            const img = document.getElementById('lightbox-img');
            const video = document.getElementById('lightbox-video');
            const doc = document.getElementById('lightbox-doc-placeholder');
            
            modal.style.display = "flex";
            loading.style.display = "flex";
            img.style.display = "none";
            video.style.display = "none";
            doc.style.display = "none";
            
            document.getElementById('lbl-lightbox-context').innerText = `Folder: ${item.context || 'root'}`;
            const itemName = item.name || item.suggested_filename || (item.saved_path ? item.saved_path.split('/').pop().split(String.fromCharCode(92)).pop() : 'unnamed');
            document.getElementById('lbl-lightbox-filename').innerText = itemName;
            document.getElementById('lbl-lightbox-date').innerText = item.timestamp ? item.timestamp.replace('T', ' ').substring(0, 19) : '--';
            document.getElementById('lbl-lightbox-size').innerText = 'Loading...';
            
            // Clear location details
            document.getElementById('row-lightbox-gps').style.display = "none";
            document.getElementById('row-lightbox-address').style.display = "none";
            document.getElementById('lightbox-minimap').style.display = "none";
            document.getElementById('lbl-lightbox-address').innerText = "--";
            
            // Download button configuration
            const dlBtn = document.getElementById('btn-lightbox-download');
            
            // Delete button authorization
            const delBtn = document.getElementById('btn-lightbox-delete');
            delBtn.style.display = activeConnection.role === 'admin' ? 'flex' : 'none';

            // Query complete info metadata from server
            try {
                const infoRes = await fetch(`${activeConnection.url}/api/items/${item.id}/info`, {
                    headers: { 'x-device-token': activeConnection.token }
                });
                if (infoRes.ok) {
                    const info = await infoRes.json();
                    document.getElementById('lbl-lightbox-size').innerText = formatBytes(info.size);
                    if (info.gps) {
                        document.getElementById('row-lightbox-gps').style.display = "block";
                        document.getElementById('lbl-lightbox-gps').innerText = `${info.gps.lat.toFixed(5)}, ${info.gps.lon.toFixed(5)}`;
                        updateLightboxMinimap(info.gps.lat, info.gps.lon);
                        getAddressFromCoords(info.gps.lat, info.gps.lon);
                    } else {
                        hideLightboxMinimap();
                    }
                }
            } catch (err) {}

            // Load media correctly based on type
            const lastDot = itemName.lastIndexOf('.');
            const ext = lastDot !== -1 ? itemName.substring(lastDot).toLowerCase() : '';
            const isImage = ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic', '.heif'].includes(ext);
            const isVideo = ['.mp4', '.mov', '.avi', '.mkv'].includes(ext);

            if (isImage) {
                img.src = `${activeConnection.url}/api/media/file/${item.web_path}?token=${activeConnection.token}`;
                img.onload = () => {
                    loading.style.display = "none";
                    img.style.display = "block";
                };
            } else if (isVideo) {
                video.src = `${activeConnection.url}/api/media/file/${item.web_path}?token=${activeConnection.token}`;
                loading.style.display = "none";
                video.style.display = "block";
                video.play();
            } else {
                loading.style.display = "none";
                document.getElementById('lightbox-doc-name').innerText = itemName;
                doc.style.display = "flex";
            }
        }

        function closeLightbox() {
            document.getElementById('lightbox-modal').style.display = "none";
            const video = document.getElementById('lightbox-video');
            video.pause();
            video.src = "";
            activePreviewItem = null;
            hideLightboxMinimap();
        }

        async function triggerLocalOpen() {
            if (!activePreviewItem) return;
            const res = await window.pywebview.api.open_file_locally(activePreviewItem.id);
            if (!res) {
                alert("This option is only available for files stored locally in the server directory.");
            }
        }

        async function triggerDeleteAsset() {
            if (!activePreviewItem) return;
            if (confirm(`Are you sure you want to permanently delete "${activePreviewItem.name}"?`)) {
                try {
                    const res = await fetch(`${activeConnection.url}/api/items/${activePreviewItem.id}`, {
                        method: 'DELETE',
                        headers: { 'x-device-token': activeConnection.token }
                    });
                    if (res.ok) {
                        closeLightbox();
                        loadGalleryData();
                    } else {
                        const err = await res.json();
                        alert("Delete error: " + err.detail);
                    }
                } catch (e) {
                    alert("Connection error deleting file.");
                }
            }
        }

        // Native Background uploader callbacks and actions
        async function triggerNativeUpload() {
            const folder = document.getElementById('uploader-context').value;
            const result = await window.pywebview.api.select_and_upload_files(folder);
            if (result.success) {
                document.getElementById('uploader-idle-state').style.display = "none";
                document.getElementById('uploader-active-state').style.display = "flex";
                pollUploadStatus();
            }
        }

        function updateUploadProgress(current, total, filename, percent) {
            document.getElementById('uploader-idle-state').style.display = "none";
            document.getElementById('uploader-active-state').style.display = "flex";
            
            document.getElementById('txt-upload-filename').innerText = filename;
            document.getElementById('txt-upload-queue').innerText = `Uploading file ${current} of ${total}`;
            document.getElementById('txt-upload-percent').innerText = `${percent}%`;
            document.getElementById('bar-upload-percent').style.width = `${percent}%`;
        }

        async function pollUploadStatus() {
            try {
                const status = await window.pywebview.api.get_upload_status();
                if (status.active) {
                    updateUploadProgress(status.current, status.total, status.current_name, status.percent);
                    setTimeout(pollUploadStatus, 300);
                } else {
                    onNativeUploadFinished();
                }
            } catch (e) {}
        }

        function onNativeUploadFinished() {
            document.getElementById('uploader-active-state').style.display = "none";
            document.getElementById('uploader-idle-state').style.display = "flex";
            loadGalleryData();
        }

        // Remote Vault connection
        async function linkRemoteVault() {
            const urlInput = document.getElementById('input-remote-url').value.trim();
            const pinInput = document.getElementById('input-remote-pin').value.trim();
            const btn = document.getElementById('remote-btn');
            const err = document.getElementById('remote-error-msg');
            
            btn.disabled = true;
            btn.innerText = "Linking...";
            err.style.display = "none";

            try {
                const res = await window.pywebview.api.link_remote_vault(urlInput, pinInput);
                if (res.success) {
                    document.getElementById('input-remote-url').value = "";
                    document.getElementById('input-remote-pin').value = "";
                    
                    addLog(`[Client] Remote linked successfully: ${res.settings.url}`);
                    alert("Successfully linked to remote Vault server!");
                    
                    await verifyConnection();
                    switchView('view-gallery');
                } else {
                    err.innerText = res.message;
                    err.style.display = "block";
                }
            } catch(e) {
                err.innerText = "Internal error connecting.";
                err.style.display = "block";
            } finally {
                btn.disabled = false;
                btn.innerText = "Link Server";
            }
        }

        async function disconnectRemoteVault() {
            if (confirm("Disconnect remote server and return to the Local Server?")) {
                const settings = await window.pywebview.api.disconnect_vault();
                addLog("[Client] Reverted connection to local engine.");
                await verifyConnection();
                switchView('view-gallery');
            }
        }

        function addLog(msg) {
            const container = document.getElementById('log-container');
            if (!container) return;
            const div = document.createElement('div');
            const time = new Date().toLocaleTimeString();
            div.innerHTML = `<span class="text-slate-600">[${time}]</span> ${msg}`;
            container.appendChild(div);
            container.scrollTop = container.scrollHeight;
        }

        async function updateServerSetupUI() {
            try {
                const config = await window.pywebview.api.get_local_server_config();
                const stoppedState = document.getElementById('server-stopped-state');
                const setupState = document.getElementById('server-setup-state');
                const configDisplay = document.getElementById('server-current-config');
                
                if (config.configured) {
                    stoppedState.classList.remove('hidden');
                    setupState.classList.add('hidden');
                    configDisplay.classList.remove('hidden');
                    document.getElementById('lbl-stopped-storage').innerText = config.STORAGE_DIR;
                    document.getElementById('lbl-stopped-port').innerText = config.API_PORT;
                    document.getElementById('btn-start-server').innerText = "Activate Local Server";
                } else {
                    stoppedState.classList.add('hidden');
                    setupState.classList.remove('hidden');
                    document.getElementById('setup-STORAGE_DIR').value = config.STORAGE_DIR || "";
                    document.getElementById('setup-API_PORT').value = config.API_PORT || "8001";
                    document.getElementById('setup-ENABLE_REMOTE_ACCESS').checked = config.ENABLE_REMOTE_ACCESS === 'true';
                }
            } catch (e) {
                console.error("Error updating server setup UI", e);
            }
        }

        function showServerSetupForm() {
            document.getElementById('server-stopped-state').classList.add('hidden');
            document.getElementById('server-setup-state').classList.remove('hidden');
            window.pywebview.api.get_local_server_config().then(config => {
                document.getElementById('setup-STORAGE_DIR').value = config.STORAGE_DIR || "";
                document.getElementById('setup-API_PORT').value = config.API_PORT || "8001";
                document.getElementById('setup-ENABLE_REMOTE_ACCESS').checked = config.ENABLE_REMOTE_ACCESS === 'true';
            });
        }

        async function browseStorageFolder() {
            const path = await window.pywebview.api.select_storage_folder();
            if (path) {
                document.getElementById('setup-STORAGE_DIR').value = path;
            }
        }

        function cancelServerSetup() {
            window.pywebview.api.get_local_server_config().then(config => {
                if (config.configured) {
                    updateServerSetupUI();
                } else {
                    switchView('view-gallery');
                }
            });
        }

        async function submitServerSetup() {
            const storageDir = document.getElementById('setup-STORAGE_DIR').value.trim();
            const port = document.getElementById('setup-API_PORT').value.trim();
            const enableRemote = document.getElementById('setup-ENABLE_REMOTE_ACCESS').checked;
            const err = document.getElementById('setup-error-msg');
            const submitBtn = document.getElementById('btn-submit-setup');
            
            if (!storageDir) {
                err.innerText = "Storage Directory is required.";
                err.classList.remove('hidden');
                return;
            }
            
            err.classList.add('hidden');
            submitBtn.disabled = true;
            submitBtn.innerText = "Activating...";
            
            try {
                const res = await window.pywebview.api.activate_local_server(port, storageDir, enableRemote);
                if (res.success) {
                    localServerActive = true;
                    addLog("[System] Local server activated and started successfully.");
                    alert("Local server activated and started successfully!");
                    await verifyConnection();
                    switchView('view-dashboard');
                } else {
                    err.innerText = res.message;
                    err.classList.remove('hidden');
                }
            } catch (e) {
                err.innerText = "Internal error activating local server: " + e.message;
                err.classList.remove('hidden');
            } finally {
                submitBtn.disabled = false;
                submitBtn.innerText = "Save & Start Server";
            }
        }

        async function startConfiguredServer() {
            const btn = document.getElementById('btn-start-server');
            btn.disabled = true;
            btn.innerText = "Starting...";
            
            try {
                const config = await window.pywebview.api.get_local_server_config();
                const res = await window.pywebview.api.activate_local_server(
                    config.API_PORT,
                    config.STORAGE_DIR,
                    config.ENABLE_REMOTE_ACCESS === 'true'
                );
                if (res.success) {
                    localServerActive = true;
                    addLog("[System] Local server started successfully.");
                    await verifyConnection();
                    switchView('view-dashboard');
                } else {
                    alert("Error starting server: " + res.message);
                }
            } catch (e) {
                alert("Error starting server: " + e.message);
            } finally {
                btn.disabled = false;
                btn.innerText = "Activate Local Server";
            }
        }

        setInterval(() => {
            if (localServerActive) updateStats();
        }, 5000);
        
        let explorerMap = null;
        let explorerMarkerCluster = null;

        function initMapExplorer() {
            const mapContainer = document.getElementById('main-map');
            if (!mapContainer) return;
            
            setTimeout(() => {
                try {
                    if (!explorerMap) {
                        // Create Leaflet map centered at world center
                        explorerMap = L.map('main-map', {
                            zoomControl: true,
                            attributionControl: true
                        }).setView([20, 0], 2);
                        
                        // CartoDB Dark Matter tile layer for premium dark mode aesthetics
                        L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
                            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors &copy; <a href="https://carto.com/attributions">CARTO</a>',
                            subdomains: 'abcd',
                            maxZoom: 20
                        }).addTo(explorerMap);
                    }
                    
                    explorerMap.invalidateSize();
                    loadMapData();
                } catch (e) {
                    console.error("Error initializing Map Explorer:", e);
                }
            }, 100);
        }

        async function loadMapData() {
            if (!activeConnection || !explorerMap) return;
            
            // Clean existing markers
            if (explorerMarkerCluster) {
                explorerMap.removeLayer(explorerMarkerCluster);
            }
            
            // Initialize cluster group with beautiful styled numbers
            explorerMarkerCluster = L.markerClusterGroup({
                showCoverageOnHover: false,
                iconCreateFunction: function (cluster) {
                    const childCount = cluster.getChildCount();
                    return L.divIcon({
                        html: `<div class="bg-blue-600 text-white rounded-full flex items-center justify-center font-bold border-2 border-blue-400 shadow-lg shadow-blue-500/30" style="width: 44px; height: 44px; line-height: 40px; text-align: center; font-size: 14px;">${childCount}</div>`,
                        className: 'custom-cluster-icon',
                        iconSize: L.point(44, 44)
                    });
                }
            });
            
            try {
                // Fetch items list
                const response = await fetchWithTimeout(`${activeConnection.url}/api/items`, {
                    headers: { 'x-device-token': activeConnection.token },
                    timeout: 5000
                });
                
                if (!response.ok) throw new Error("Could not fetch items");
                
                const items = await response.json();
                
                // Add geo-tagged markers
                let hasGeoItems = false;
                let latSum = 0;
                let lonSum = 0;
                let geoCount = 0;
                
                items.forEach(item => {
                    if (item.gps && typeof item.gps.lat === 'number' && typeof item.gps.lon === 'number') {
                        hasGeoItems = true;
                        latSum += item.gps.lat;
                        lonSum += item.gps.lon;
                        geoCount++;
                        
                        const thumbUrl = `${activeConnection.url}/api/media/thumbnail/${item.id}?token=${activeConnection.token}`;
                        const lastDot = item.name.lastIndexOf('.');
                        const ext = lastDot !== -1 ? item.name.substring(lastDot).toLowerCase() : '';
                        const isImage = ['.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic', '.heif'].includes(ext);
                        const isVideo = ['.mp4', '.mov', '.avi', '.mkv'].includes(ext);
                        
                        let markerIcon;
                        if (isImage || isVideo) {
                            markerIcon = L.divIcon({
                                html: `
                                    <div class="relative w-12 h-12 rounded-full border-2 border-blue-500 shadow-lg shadow-blue-500/20 overflow-hidden bg-slate-900 flex items-center justify-center hover:scale-110 transition-transform duration-200">
                                        <img src="${thumbUrl}" class="w-full h-full object-cover select-none">
                                        ${isVideo ? `
                                            <div class="absolute inset-0 flex items-center justify-center bg-black/40">
                                                <svg class="w-5 h-5 text-white fill-current" viewBox="0 0 24 24"><path d="M8 5v14l11-7z"/></svg>
                                            </div>
                                        ` : ''}
                                    </div>
                                `,
                                className: 'custom-marker-icon',
                                iconSize: L.point(48, 48),
                                iconAnchor: L.point(24, 24)
                            });
                        } else {
                            markerIcon = L.divIcon({
                                html: `
                                    <div class="w-12 h-12 rounded-full bg-slate-800 border-2 border-slate-600 flex items-center justify-center shadow-lg hover:scale-110 transition-transform duration-200">
                                        <svg class="w-6 h-6 text-slate-400" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.5" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"/></svg>
                                    </div>
                                `,
                                className: 'custom-marker-icon',
                                iconSize: L.point(48, 48),
                                iconAnchor: L.point(24, 24)
                            });
                        }
                        
                        const marker = L.marker([item.gps.lat, item.gps.lon], { icon: markerIcon });
                        marker.on('click', () => {
                            openLightbox(item);
                        });
                        
                        explorerMarkerCluster.addLayer(marker);
                    }
                });
                
                explorerMap.addLayer(explorerMarkerCluster);
                
                // Adjust map bounds if there are geo-tagged items
                if (hasGeoItems && geoCount > 0) {
                    const bounds = explorerMarkerCluster.getBounds();
                    explorerMap.fitBounds(bounds, { padding: [50, 50], maxZoom: 15 });
                }
            } catch (e) {
                console.error("Error loading map data:", e);
            }
        }

        setInterval(() => {
            if (localServerActive) fetchLogs();
        }, 5000);

        window.onload = async () => {
             addLog("Initializing Vault Ingestor Desktop Hub...");
             
             // 1. Check if local server is running
             try {
                 localServerActive = await window.pywebview.api.is_local_server_running();
             } catch (e) {
                 localServerActive = false;
             }
             
             // 2. Verify connection
             addLog("Verifying client credentials...");
             await verifyConnection();
             
             // 3. Switch to default client view (Gallery Explorer)
             switchView('view-gallery');
             
             // 4. Fetch initial stats and logs if local server is active
             if (localServerActive) {
                 updateStats();
                 fetchLogs();
             }
        };
    </script>
</body>
</html>
"""

if __name__ == "__main__":
    # Launch the desktop window directly in client mode
    api = Api()
    win = webview.create_window(UI_TITLE, html=HTML_CONTENT, width=1280, height=800, js_api=api)
    
    # Intercept closing: instead of destroying, hide the window (background mode)
    def on_closing():
        def hide_window_async():
            time.sleep(0.1)
            win.hide()
        
        threading.Thread(target=hide_window_async, daemon=True).start()
        # Returns False to prevent pywebview from closing/destroying the window
        return False
        
    win.events.closing += on_closing
    
    # Start secondary thread for the System Tray
    threading.Thread(target=run_tray, args=(win,), daemon=True).start()

    # Start main UI loop
    webview.start(debug=True)
