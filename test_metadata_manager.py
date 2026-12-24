import json
from pathlib import Path
from api.metadata_manager import MetadataManager

def test_load_and_queries(tmp_path):
    storage_dir = tmp_path / "storage"
    upload_dir = storage_dir / "uploaded_files"
    upload_dir.mkdir(parents=True)
    
    dummy_file = upload_dir / "test.txt"
    dummy_file.write_text("hello", encoding="utf-8")
    
    meta_log = tmp_path / "metadata.jsonl"
    item = {
        "id": "123",
        "name": "test.txt",
        "saved_path": str(dummy_file.resolve()),
        "source": "manual_scan"
    }
    meta_log.write_text(json.dumps(item) + "\n", encoding="utf-8")
    
    manager = MetadataManager(meta_log=meta_log, storage_dir=storage_dir)
    manager.load()
    
    assert manager.get_item("123") == item
    assert manager.find_by_path(str(dummy_file.resolve())) == item
    assert manager.get_path("123") == str(dummy_file.resolve())
    
    # Probar update
    item_updated = dict(item, name="updated.txt")
    manager.update(item_updated)
    assert manager.get_item("123")["name"] == "updated.txt"
    
    # Probar remove
    manager.remove("123")
    assert manager.get_item("123") is None

def test_refresh_if_changed(tmp_path):
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True)
    meta_log = tmp_path / "metadata.jsonl"
    meta_log.write_text("", encoding="utf-8")
    
    manager = MetadataManager(meta_log=meta_log, storage_dir=storage_dir)
    manager.load()
    assert manager.get_item("456") is None
    
    # Añadir línea nueva al JSONL sin reiniciar
    dummy_file = storage_dir / "new.txt"
    dummy_file.write_text("world", encoding="utf-8")
    new_item = {
        "id": "456",
        "name": "new.txt",
        "saved_path": str(dummy_file.resolve())
    }
    with open(meta_log, "a", encoding="utf-8") as f:
        f.write(json.dumps(new_item) + "\n")
        
    fetched = manager.get_item("456")
    assert fetched is not None
    assert fetched["name"] == "new.txt"

def test_callable_meta_log_dynamic(tmp_path):
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True)
    
    meta_log_1 = tmp_path / "meta1.jsonl"
    meta_log_2 = tmp_path / "meta2.jsonl"
    
    file1 = storage_dir / "f1.txt"
    file1.write_text("1", encoding="utf-8")
    item1 = {"id": "i1", "name": "f1.txt", "saved_path": str(file1.resolve())}
    meta_log_1.write_text(json.dumps(item1) + "\n", encoding="utf-8")
    
    file2 = storage_dir / "f2.txt"
    file2.write_text("2", encoding="utf-8")
    item2 = {"id": "i2", "name": "f2.txt", "saved_path": str(file2.resolve())}
    meta_log_2.write_text(json.dumps(item2) + "\n", encoding="utf-8")
    
    current_meta = meta_log_1
    manager = MetadataManager(meta_log=lambda: current_meta, storage_dir=storage_dir)
    
    manager.load()
    assert manager.get_item("i1") == item1
    assert manager.get_item("i2") is None
    
    # Cambiar dinámicamente la ruta devuelta por el callable (simulando reinitialize_config/monkeypatch)
    current_meta = meta_log_2
    manager.load()
    assert manager.get_item("i1") is None
    assert manager.get_item("i2") == item2
