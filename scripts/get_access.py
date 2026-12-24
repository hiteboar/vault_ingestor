# scripts/get_access.py
import os
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
import json
from pathlib import Path

def parse_env(texto: str) -> dict:
    env_dict = {}
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith('#'):
            continue
        if '=' in linea:
            key, value = linea.split('=', 1)
            env_dict[key.strip()] = value.strip().strip('"\'')
    return env_dict

def es_url_local(url: str) -> bool:
    if not url:
        return True
    # Si contiene ts.net, explícitamente se considera no local según el enunciado
    if "ts.net" in url:
        return False
    if "localhost" in url or "127.0.0.1" in url or "192.168." in url or "10." in url:
        return True
    # Si empieza con http:// o https:// y no encaja en lo anterior, analizamos dominios básicos
    if not (url.startswith("http://") or url.startswith("https://")):
        # Si es solo IP o localhost implícito
        if "localhost" in url or "127.0.0.1" in url:
            return True
    return False

def ejecutar(env: dict, fetch, sleep) -> tuple[int, list[str]]:
    api_port = env.get('API_PORT', '8001')
    url_api = f"http://localhost:{api_port}/api/auth/request"
    
    recovery_token = env.get('RECOVERY_TOKEN')
    if recovery_token:
        url_api += "?recovery=" + urllib.parse.quote(recovery_token)

    public_url = env.get('PUBLIC_URL', '')
    enable_remote = env.get('ENABLE_REMOTE_ACCESS', '').lower() == 'true'

    # Intentos de conexión (hasta 10 veces si hay error de conexión)
    max_conn_attempts = 10
    conn_attempts = 0
    data = None
    status = 0

    while conn_attempts < max_conn_attempts:
        try:
            status, data = fetch(url_api)
            break
        except (ConnectionError, urllib.error.URLError, OSError):
            conn_attempts += 1
            if conn_attempts >= max_conn_attempts:
                return (1, ["Error de conexión con la API"])
            sleep(1)

    if status == 403:
        return (0, ["ADMIN DEVICE ALREADY LINKED", "El dispositivo administrador ya está vinculado o requiere token de recuperación."])

    if status != 200:
        return (1, [f"Error HTTP {status} al solicitar acceso a la API"])

    # Manejo de URL y reintentos si aplica
    # Caso: Si PUBLIC_URL no vacía -> sin esperas
    if public_url:
        return (0, [f"URL: {data.get('url', '')}", f"PIN: {data.get('pin', '')}"])

    # Si no hay PUBLIC_URL y ENABLE_REMOTE_ACCESS != "true" -> sin esperas
    if not enable_remote:
        return (0, [f"URL: {data.get('url', '')}", f"PIN: {data.get('pin', '')}"])

    # Si no hay PUBLIC_URL y ENABLE_REMOTE_ACCESS == "true" y data['url'] es local -> reintenta fetch hasta 5 veces con sleep(3) buscando url no local
    if enable_remote and es_url_local(data.get('url', '')):
        attempts = 0
        while attempts < 5:
            if not es_url_local(data.get('url', '')):
                break
            sleep(3)
            attempts += 1
            try:
                status, data = fetch(url_api)
                if status != 200:
                    break
            except (ConnectionError, urllib.error.URLError, OSError):
                pass

    return (0, [f"URL: {data.get('url', '')}", f"PIN: {data.get('pin', '')}"])

def main():
    env_path = Path(__file__).resolve().parent.parent / ".env"
    env_text = ""
    if env_path.exists():
        env_text = env_path.read_text(encoding='utf-8')
    
    env = parse_env(env_text)

    recovery_path = Path(__file__).resolve().parent.parent / "vault_internal" / ".recovery_token"
    if recovery_path.exists():
        env['RECOVERY_TOKEN'] = recovery_path.read_text(encoding='utf-8').strip()

    def real_fetch(url):
        try:
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=5) as response:
                status = response.getcode()
                body = json.loads(response.read().decode('utf-8'))
                return status, body
        except urllib.error.HTTPError as e:
            return e.code, {}

    code, lines = ejecutar(env, real_fetch, time.sleep)
    for line in lines:
        print(line)
    sys.exit(code)

if __name__ == '__main__':
    main()