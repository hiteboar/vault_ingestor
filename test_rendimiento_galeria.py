"""Pruebas de paginación y miniaturas, todo con temporales, nunca la galería real."""
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from core.dedup import HashIndex

@pytest.fixture
def api(tmp_path, monkeypatch):
    storage = tmp_path / 'storage'
    uploaded_files = storage / 'uploaded_files'
    uploaded_files.mkdir(parents=True, exist_ok=True)
    
    meta_log = storage / 'metadata.jsonl'
    cache_dir = storage / '.cache' / 'thumbnails'
    chunks_dir = storage / 'chunks'
    audit_log = storage / 'audit.log'
    dedup_dir = storage / 'dedup'
    
    import api.main as api_main
    monkeypatch.setattr(api_main, 'STORAGE_DIR', storage)
    monkeypatch.setattr(api_main, 'SAFE_STORAGE_DIR', storage)
    monkeypatch.setattr(api_main, 'META_LOG', meta_log)
    monkeypatch.setattr(api_main, 'CACHE_DIR', cache_dir)
    monkeypatch.setattr(api_main, 'CHUNKS_DIR', chunks_dir)
    monkeypatch.setattr(api_main, 'AUDIT_LOG', audit_log)
    
    hash_index = HashIndex(dedup_dir / 'hash_index.json')
    monkeypatch.setattr(api_main, 'hash_index', hash_index)
    
    metadata_cache = api_main.MetadataManager()
    monkeypatch.setattr(api_main, 'metadata_cache', metadata_cache)
    
    class FakeAuth:
        def get_device_info(self, token: str):
            if token == 'admin-token':
                return {'name': 'admin', 'role': 'admin', 'allowed_folders': ['*']}
            elif token == 'invitado-token':
                return {'name': 'invitado', 'role': 'standard', 'allowed_folders': ['root']}
            return None

    monkeypatch.setattr(api_main, 'auth', FakeAuth())
    
    client = TestClient(api_main.app, raise_server_exceptions=False)
    return client, api_main, storage

ADMIN = {'x-device-token': 'admin-token'}
INVITADO = {'x-device-token': 'invitado-token'}

def test_items_paginacion_y_orden(api):
    client, api_main, storage = api
    uploaded = storage / 'uploaded_files'
    
    for i in range(1, 5):
        p = uploaded / f'img{i}.jpg'
        img = Image.new('RGB', (100, 100), color='red')
        img.save(p)
        api_main.metadata_cache.update({
            'id': f'id-{i}',
            'name': f'img{i}.jpg',
            'saved_path': str(p),
            'timestamp': f'2026-02-0{i}T10:00:00',
            'context': 'root',
            'gps': None,
            'gps_scanned': True
        })
        
    r = client.get('/api/items', headers=ADMIN)
    assert r.status_code == 200
    assert r.headers.get('X-Total-Count') == '4'
    data = r.json()
    assert len(data) == 4
    assert data[0]['id'] == 'id-4'
    
    r_pag = client.get('/api/items?limit=2&offset=0', headers=ADMIN)
    assert r_pag.status_code == 200
    assert r_pag.headers.get('X-Total-Count') == '4'
    assert r_pag.headers.get('X-Offset') == '0'
    assert r_pag.headers.get('X-Limit') == '2'
    assert len(r_pag.json()) == 2
    assert r_pag.json()[0]['id'] == 'id-4'
    assert r_pag.json()[1]['id'] == 'id-3'

    r_pag2 = client.get('/api/items?limit=2&offset=2', headers=ADMIN)
    assert r_pag2.status_code == 200
    assert len(r_pag2.json()) == 2
    assert [i['id'] for i in r_pag2.json()] == ['id-2', 'id-1']
    assert not ({i['id'] for i in r_pag.json()}
                & {i['id'] for i in r_pag2.json()})
    
    r_bad1 = client.get('/api/items?limit=0', headers=ADMIN)
    assert r_bad1.status_code == 422
    r_bad2 = client.get('/api/items?limit=501', headers=ADMIN)
    assert r_bad2.status_code == 422

def test_items_gps_solo_en_pagina(api):
    client, api_main, storage = api
    uploaded = storage / 'uploaded_files'
    
    p_nuevo = uploaded / 'nuevo.jpg'
    Image.new('RGB', (100, 100)).save(p_nuevo)
    api_main.metadata_cache.update({
        'id': 'nuevo',
        'name': 'nuevo.jpg',
        'saved_path': str(p_nuevo),
        'timestamp': '2026-02-02T10:00:00',
        'context': 'root',
        'gps': None,
        'gps_scanned': True
    })

    p_viejo = uploaded / 'viejo.jpg'
    Image.new('RGB', (100, 100)).save(p_viejo)
    api_main.metadata_cache.update({
        'id': 'viejo',
        'name': 'viejo.jpg',
        'saved_path': str(p_viejo),
        'timestamp': '2026-01-01T10:00:00',
        'context': 'root'
    })

    r = client.get('/api/items?limit=1', headers=ADMIN)
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]['id'] == 'nuevo'

    item_viejo = api_main.metadata_cache.get_item('viejo')
    assert 'gps_scanned' not in item_viejo or not item_viejo.get('gps_scanned')

def test_items_filtrado_fechas(api):
    client, api_main, storage = api
    uploaded = storage / 'uploaded_files'
    p = uploaded / 'img_f.jpg'
    Image.new('RGB', (100, 100)).save(p)
    api_main.metadata_cache.update({
        'id': 'id-fecha',
        'name': 'img_f.jpg',
        'saved_path': str(p),
        'timestamp': '2026-02-15T12:00:00',
        'context': 'root',
        'gps': None,
        'gps_scanned': True
    })
    
    r = client.get('/api/items?desde=2026-02-01&hasta=2026-03-01', headers=ADMIN)
    assert r.status_code == 200
    assert len(r.json()) == 1
    
    r_fuera = client.get('/api/items?desde=2026-03-01&hasta=2026-04-01', headers=ADMIN)
    assert r_fuera.status_code == 200
    assert len(r_fuera.json()) == 0

def test_items_sin_token(api):
    client, _, _ = api
    r = client.get('/api/items')
    assert r.status_code == 401

def test_miniaturas_generacion_y_cache(api):
    _, api_main, storage = api
    cache_dir = api_main.CACHE_DIR
    p = storage / 'uploaded_files' / 'test.jpg'
    img = Image.new('RGB', (800, 600), color='blue')
    img.save(p)
    
    path1 = api_main._generate_thumbnail('item-99', p)
    assert path1 is not None
    assert Path(path1).exists()
    
    path2 = api_main._generate_thumbnail('item-99', p)
    assert path1 == path2

def test_thumb_cache_max_mb(api, monkeypatch):
    _, api_main, _ = api
    assert api_main._thumb_cache_max_mb() == 500
    
    monkeypatch.setenv('THUMB_CACHE_MAX_MB', '123')
    assert api_main._thumb_cache_max_mb() == 123
    
    monkeypatch.setenv('THUMB_CACHE_MAX_MB', 'abc')
    assert api_main._thumb_cache_max_mb() == 500
    
    monkeypatch.setenv('THUMB_CACHE_MAX_MB', '-5')
    assert api_main._thumb_cache_max_mb() == 500

def test_upload_genera_miniatura(api):
    client, api_main, storage = api
    p = storage / 'uploaded_files' / 'subida.jpg'
    Image.new('RGB', (800, 600)).save(p)
    
    with open(p, 'rb') as f:
        r = client.post('/api/upload', files={'file': ('subida.jpg', f, 'image/jpeg')}, headers=ADMIN)
    assert r.status_code == 200
    item_id = r.json().get('id')
    assert item_id is not None
    
    thumb_webp = api_main.CACHE_DIR / f'{item_id}.webp'
    thumb_jpg = api_main.CACHE_DIR / f'{item_id}.jpg'
    assert thumb_webp.exists() or thumb_jpg.exists()


def test_items_cabeceras_expuestas_cors(api):
    cliente, api_main, storage = api
    respuesta = cliente.get('/api/items', headers={**ADMIN, 'Origin': 'http://localhost'})
    assert respuesta.status_code == 200
    expose_headers = respuesta.headers.get('access-control-expose-headers', '').lower()
    assert 'x-total-count' in expose_headers
