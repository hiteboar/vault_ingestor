import asyncio
import os
import threading
import time
import pytest
from PIL import Image
from core.dedup import HashIndex
import api.main as api_main

def _esperar(condicion, timeout=3.0):
    inicio = time.time()
    while time.time() - inicio < timeout:
        if condicion():
            return True
        time.sleep(0.01)
    return condicion()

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
    
    monkeypatch.setattr(api_main, 'STORAGE_DIR', storage)
    monkeypatch.setattr(api_main, 'SAFE_STORAGE_DIR', storage)
    monkeypatch.setattr(api_main, 'META_LOG', meta_log)
    monkeypatch.setattr(api_main, 'CACHE_DIR', cache_dir)
    monkeypatch.setattr(api_main, 'CHUNKS_DIR', chunks_dir)
    monkeypatch.setattr(api_main, 'AUDIT_LOG', audit_log)
    monkeypatch.setattr(api_main, 'hash_index', HashIndex(dedup_dir / 'hash_index.json'))
    monkeypatch.setattr(api_main, 'metadata_cache', api_main.MetadataManager())
    
    with api_main._cache_lock:
        api_main._cache_cleanup_counter = 0
        api_main._cache_cleanup_running = False
        
    return api_main, storage

def test_umbral_cinco_miniaturas(api, monkeypatch):
    api_main, storage = api
    monkeypatch.setenv('THUMB_CACHE_CLEANUP_EVERY', '5')
    
    llamadas = 0
    def mock_maintain(cache_dir, max_size_mb):
        nonlocal llamadas
        llamadas += 1
        
    monkeypatch.setattr(api_main, 'maintain_cache', mock_maintain)
    
    orig_path = storage / 'uploaded_files' / 'orig.jpg'
    img = Image.new('RGB', (800, 600), color='red')
    img.save(orig_path)
    
    for i in range(4):
        api_main._generate_thumbnail(f'item-{i}', orig_path)
    
    assert llamadas == 0
    assert api_main._cache_cleanup_counter == 4
    
    api_main._generate_thumbnail('item-4', orig_path)
    assert _esperar(lambda: llamadas == 1 and not api_main._cache_cleanup_running)
    
    for i in range(5, 10):
        api_main._generate_thumbnail(f'item-{i}', orig_path)
        
    assert _esperar(lambda: llamadas == 2)
    assert llamadas == 2

def test_miniatura_existente_no_cuenta(api):
    api_main, storage = api
    orig_path = storage / 'uploaded_files' / 'orig.jpg'
    img = Image.new('RGB', (800, 600), color='blue')
    img.save(orig_path)
    
    api_main._generate_thumbnail('item-x', orig_path)
    assert api_main._cache_cleanup_counter == 1
    
    api_main._generate_thumbnail('item-x', orig_path)
    assert api_main._cache_cleanup_counter == 1

def test_cleanup_every_env(monkeypatch):
    monkeypatch.delenv('THUMB_CACHE_CLEANUP_EVERY', raising=False)
    assert api_main._thumb_cache_cleanup_every() == 50
    
    monkeypatch.setenv('THUMB_CACHE_CLEANUP_EVERY', '10')
    assert api_main._thumb_cache_cleanup_every() == 10
    
    monkeypatch.setenv('THUMB_CACHE_CLEANUP_EVERY', 'abc')
    assert api_main._thumb_cache_cleanup_every() == 50
    
    monkeypatch.setenv('THUMB_CACHE_CLEANUP_EVERY', '0')
    assert api_main._thumb_cache_cleanup_every() == 50
    
    monkeypatch.setenv('THUMB_CACHE_CLEANUP_EVERY', '-5')
    assert api_main._thumb_cache_cleanup_every() == 50

def test_guarda_anticoncurrencia(api, monkeypatch):
    api_main, storage = api
    entra_evento = threading.Event()
    libera_evento = threading.Event()
    
    def mock_maintain(cache_dir, max_size_mb):
        entra_evento.set()
        libera_evento.wait(timeout=3.0)
        
    monkeypatch.setattr(api_main, 'maintain_cache', mock_maintain)
    
    assert api_main._maybe_schedule_cache_maintenance(force=True) is True
    assert entra_evento.wait(timeout=3.0) is True
    assert api_main._cache_cleanup_running is True
    
    assert api_main._maybe_schedule_cache_maintenance(force=True) is False
    
    libera_evento.set()
    assert _esperar(lambda: not api_main._cache_cleanup_running)

def test_worker_dispara_al_finalizar(api, monkeypatch):
    api_main, storage = api
    llamadas = 0
    
    def mock_maintain(cache_dir, max_size_mb):
        nonlocal llamadas
        llamadas += 1
        
    monkeypatch.setattr(api_main, 'maintain_cache', mock_maintain)
    
    asyncio.run(api_main.pre_generate_thumbnails_worker())
    assert _esperar(lambda: llamadas == 1)

def test_limite_respetado(api, monkeypatch):
    api_main, storage = api
    cache_dir = api_main.CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    
    base_time = 1000000.0
    for i in range(10):
        p = cache_dir / f'viejo-{i}.webp'
        p.write_bytes(b'0' * (200 * 1024))
        os.utime(p, (base_time + i * 10, base_time + i * 10))
        
    monkeypatch.setenv('THUMB_CACHE_MAX_MB', '1')
    
    assert api_main._maybe_schedule_cache_maintenance(force=True) is True
    assert _esperar(lambda: not api_main._cache_cleanup_running)
    
    ficheros = list(cache_dir.glob('*.webp'))
    assert len(ficheros) == 8
    assert not (cache_dir / 'viejo-0.webp').exists()
    assert not (cache_dir / 'viejo-1.webp').exists()
    assert (cache_dir / 'viejo-2.webp').exists()

def test_sin_limpieza_bajo_umbral(api, monkeypatch):
    api_main, storage = api
    monkeypatch.setenv('THUMB_CACHE_CLEANUP_EVERY', '50')
    
    llamadas = 0
    def mock_maintain(cache_dir, max_size_mb):
        nonlocal llamadas
        llamadas += 1
        
    monkeypatch.setattr(api_main, 'maintain_cache', mock_maintain)
    
    orig_path = storage / 'uploaded_files' / 'orig.jpg'
    img = Image.new('RGB', (800, 600), color='green')
    img.save(orig_path)
    
    for i in range(3):
        api_main._generate_thumbnail(f'item-{i}', orig_path)
        
    assert llamadas == 0
    assert api_main._cache_cleanup_counter == 3
