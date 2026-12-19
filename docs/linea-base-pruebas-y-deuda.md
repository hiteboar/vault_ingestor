# Línea base de pruebas y deuda técnica (tarea 29, 19-12-2026)

Red de seguridad registrada antes de cambiar código en las tareas
30-32. Entorno: mcserver, venv aislado del equipo
(`entornos/vault_ingestor/venv`, Python 3.14.4), almacenamiento de
prueba fuera del repo; sin tocar la galería real ni desplegar
(ver `docs/entorno-pruebas-equipo.md`).

## Pruebas existentes: resultado

    ../entornos/vault_ingestor/venv/bin/python -m pytest \
        test_metadata.py test_robustness.py test_updater.py \
        test_trigger_rollback.py -q -p no:cacheprovider

- 6 pruebas en verde (5 existentes + 1 de regresión de esta tarea):
  `test_mp4_parser`, `test_storage_validation` y
  `TestUpdateManager` (backup local, rollback offline, estado).
- 62 warnings, ninguno bloqueante: `on_event` de FastAPI deprecado
  (`api/main.py:574`, migrar a lifespan cuando se toque esa zona) y
  `asyncio.iscoroutinefunction` deprecado en dependencias.
- Sin CI todavía: la línea base se ejecuta a mano en mcserver con el
  comando de arriba antes de cada PR del equipo.

## Corrección mínima de esta tarea

- `scripts/trigger_rollback.py` usaba `os.getenv` sin importar
  `os`: el rollback de emergencia (OnFailure de systemd) moría con
  `NameError` antes de restaurar nada. Añadido `import os` y la
  prueba de regresión `test_trigger_rollback.py` (importa el módulo,
  no ejecuta el rollback).

## Deuda conocida, priorizada

1. **Doble pipeline de ingesta sin deduplicación compartida**
   (bot `core/pipeline.py` con `HashIndex` SHA-256; la API en
   `api/main.py` no consulta `HashIndex`): subir lo mismo por API y
   por bot puede duplicar. Ya en To Do: tarea 30.
2. **Endpoints públicos sensibles** (`/api/system/status`,
   `/api/system/logs`, `GET/POST /api/config`) con acceso remoto por
   Cloudflare Tunnel. Ya en To Do: tarea 31.
3. **Rendimiento de galería** (`/api/items` devuelve todo, GPS bajo
   demanda, miniaturas al pedirlas). Ya en To Do: tarea 32.
4. **`POST /api/folders` duplicado** en `api/main.py` (líneas 786 y
   1698, esquemas `FolderCreate` y `FolderNameRequest` distintos):
   FastAPI atiende la primera definición y la segunda es inalcanzable;
   antes de borrar una hay que confirmar qué esquema usan los
   clientes. Propuesta nueva en el Backlog del proyecto.
5. **Puertos por defecto inconsistentes** sin `API_PORT` en `.env`:
   8001 en `app.py` y `run_vault.sh`, 8000 en varios puntos de
   `api/main.py` (config, pairing, invite, `__main__`) y 8081 en el
   escritorio (`version_desktop/console_ui.py`). Unificar con
   cuidado de no romper clientes ya emparejados. Misma propuesta de
   Backlog que el punto 4.
6. **Warnings de deprecación** (`on_event` → lifespan): sin prisa,
   al tocar el arranque de la API.
