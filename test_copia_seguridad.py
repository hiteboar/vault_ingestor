import json
import os
import pytest
from datetime import datetime
from pathlib import Path

# Importación dinámica desde scripts/copia_seguridad.py según requerimiento
import importlib.util

spec = importlib.util.spec_from_file_location(
    "copia_seguridad",
    Path(__file__).resolve().parent / "scripts" / "copia_seguridad.py"
)
copia_seguridad = importlib.util.module_from_spec(spec)
spec.loader.exec_module(copia_seguridad)

crear_copia = copia_seguridad.crear_copia
verificar_copia = copia_seguridad.verificar_copia
restaurar_copia = copia_seguridad.restaurar_copia
podar = copia_seguridad.podar
listar_copias = copia_seguridad.listar_copias


def _inicializar_vault(storage: Path):
    """Auxiliar para crear la estructura real exacta del vault."""
    uploaded_files = storage / "uploaded_files" / "2026"
    uploaded_files.mkdir(parents=True, exist_ok=True)
    
    vault_dir = storage / ".vault"
    vault_dir.mkdir(parents=True, exist_ok=True)
    
    linked_devices_path = vault_dir / "linked_devices.json"
    linked_devices_path.write_text(json.dumps({"device_1": "active"}))
    
    # Archivo real en storage/uploaded_files/2026/a.jpg
    archivo_a = uploaded_files / "a.jpg"
    archivo_a.write_bytes(b"contenido_a")
    
    # metadata.jsonl con ruta absoluta literal
    metadata_path = storage / "metadata.jsonl"
    reg = {
        "id": "1",
        "name": "a.jpg",
        "saved_path": str(archivo_a.resolve())
    }
    metadata_path.write_text(json.dumps(reg) + "\n")
    
    # Añadir un archivo en .cache para verificar que NO se copia
    cache_dir = storage / ".cache"
    cache_dir.mkdir(exist_ok=True)
    (cache_dir / "temp.cache").write_text("basura")


def test_crear_y_verificar_ok(tmp_path: Path):
    storage = tmp_path / "storage"
    _inicializar_vault(storage)
    
    destino = tmp_path / "backups"
    destino.mkdir(exist_ok=True)
    
    copia_dir = crear_copia(storage, destino)
    assert copia_dir.exists()
    assert copia_dir.name.startswith("vault-backup-")
    
    # Verificar que .cache no fue copiada
    assert not (copia_dir / ".cache").exists()
    
    # Verificar manifiesto y sha256
    manifiesto_path = copia_dir / "manifiesto.json"
    assert manifiesto_path.exists()
    manifiesto = json.loads(manifiesto_path.read_text())
    assert "sha256" in manifiesto or any("sha256" in str(v) for v in manifiesto.values())
    
    errores = verificar_copia(copia_dir)
    assert errores == []


def test_crear_copia_destino_dentro_de_storage(tmp_path: Path):
    storage = tmp_path / "storage"
    _inicializar_vault(storage)
    
    destino_invalido = storage / "backups_internos"
    
    with pytest.raises(ValueError):
        crear_copia(storage, destino_invalido)


def test_crear_copia_sin_metadata_jsonl(tmp_path: Path):
    storage = tmp_path / "storage"
    uploaded_files = storage / "uploaded_files"
    uploaded_files.mkdir(parents=True, exist_ok=True)
    
    destino = tmp_path / "backups"
    destino.mkdir(exist_ok=True)
    
    with pytest.raises(ValueError):
        crear_copia(storage, destino)


def test_verificar_detecta_corrupto_borrado_y_faltante_en_copia(tmp_path: Path):
    storage = tmp_path / "storage"
    _inicializar_vault(storage)
    
    destino = tmp_path / "backups"
    destino.mkdir(exist_ok=True)
    
    copia_dir = crear_copia(storage, destino)
    
    # 1. Corrupto (sha256 distinto)
    archivo_copia_a = copia_dir / "uploaded_files" / "2026" / "a.jpg"
    archivo_copia_a.write_bytes(b"contenido_modificado")
    
    errores = verificar_copia(copia_dir)
    assert any("sha256 distinto" in e for e in errores)
    
    # Restaurar archivo para probar siguientes fallos
    archivo_copia_a.write_bytes(b"contenido_a")
    
    # 2. Borrado (falta archivo en copia)
    archivo_copia_a.unlink()
    errores = verificar_copia(copia_dir)
    assert any("falta archivo en copia" in e or "falta archivo" in e for e in errores)
    
    # 3. saved_path sin archivo en copia (añadir registro fantasma a metadata.jsonl de la copia)
    meta_copia = copia_dir / "metadata.jsonl"
    fantasma = {"id": "2", "name": "b.jpg", "saved_path": str(copia_dir / "uploaded_files" / "2026" / "b.jpg")}
    with open(meta_copia, "a") as f:
        f.write(json.dumps(fantasma) + "\n")
        
    errores = verificar_copia(copia_dir)
    assert any("falta archivo" in e for e in errores)


def test_restaurar_copia_nuevo_y_linked_devices(tmp_path: Path):
    storage_origen = tmp_path / "storage_origen"
    _inicializar_vault(storage_origen)
    
    destino_respaldos = tmp_path / "backups"
    destino_respaldos.mkdir(exist_ok=True)
    
    copia_dir = crear_copia(storage_origen, destino_respaldos)
    
    nuevo_storage = tmp_path / "storage_restaurado"
    
    restaurar_copia(copia_dir, nuevo_storage, confirmar=True)
    
    # Comprobar linked_devices conservado
    linked_devs = json.loads((nuevo_storage / ".vault" / "linked_devices.json").read_text())
    assert linked_devs == {"device_1": "active"}
    
    # Comprobar que saved_path en metadata.jsonl fue reescrito al nuevo destino
    meta_lines = (nuevo_storage / "metadata.jsonl").read_text().splitlines()
    reg = json.loads(meta_lines[0])
    assert str(nuevo_storage) in reg["saved_path"]
    assert Path(reg["saved_path"]).exists()


def test_restaurar_copia_no_vacio_sin_confirmar_y_con_confirmar(tmp_path: Path):
    storage_origen = tmp_path / "storage_origen"
    _inicializar_vault(storage_origen)
    
    destino_respaldos = tmp_path / "backups"
    destino_respaldos.mkdir(exist_ok=True)
    
    copia_dir = crear_copia(storage_origen, destino_respaldos)
    
    storage_existente = tmp_path / "storage_existente"
    storage_existente.mkdir()
    (storage_existente / "archivo_previo.txt").write_text("no borrar")
    
    # Sin confirmar en directorio no vacío -> ValueError y no toca
    with pytest.raises(ValueError):
        restaurar_copia(copia_dir, storage_existente, confirmar=False)
        
    assert (storage_existente / "archivo_previo.txt").exists()
    
    # Con confirmar en directorio no vacío -> aparta a *.apartado-* y restaura
    restaurar_copia(copia_dir, storage_existente, confirmar=True)
    
    assert not (storage_existente / "archivo_previo.txt").exists()
    apartados = list(tmp_path.glob("storage_existente.apartado-*"))
    assert len(apartados) == 1
    assert (apartados[0] / "archivo_previo.txt").exists()
    assert (storage_existente / ".vault" / "linked_devices.json").exists()


def test_podar_simulacion_y_confirmacion(tmp_path: Path):
    destino = tmp_path / "backups"
    destino.mkdir(exist_ok=True)
    
    # Crear directorios vault-backup-* simulados
    nombres = [
        "vault-backup-20260101-000000",
        "vault-backup-20260102-000000",
        "vault-backup-20260103-000000"
    ]
    
    dirs = []
    for nom in nombres:
        d = destino / nom
        d.mkdir()
        (d / "manifiesto.json").write_text("{}")
        dirs.append(d)
        
    # Directorio ajeno que NO debe tocarse bajo ningún concepto
    ajeno = destino / "directorio_ajeno"
    ajeno.mkdir()
    
    # Simulación (confirmar=False): devuelve excedentes pero no borra
    excedentes = podar(destino, retener=1, confirmar=False)
    assert len(excedentes) == 2
    assert dirs[0] in excedentes or dirs[0].name in [Path(x).name for x in excedentes]
    assert all(d.exists() for d in dirs)
    assert ajeno.exists()
    
    # Confirmación (confirmar=True): deja N recientes y borra los excedentes, respetando lo ajeno
    podar(destino, retener=1, confirmar=True)
    
    assert not dirs[0].exists()
    assert not dirs[1].exists()
    assert dirs[2].exists()
    assert ajeno.exists()
    
    # Probar listar_copias
    copias_listadas = listar_copias(destino)
    assert len(copias_listadas) == 1
    assert dirs[2].name in str(copias_listadas[0])
