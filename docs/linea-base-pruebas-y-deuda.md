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
4. **`POST /api/folders` duplicado**: resuelto en la tarea 33. Queda
   una sola definición en `api/main.py`, con `FolderCreate` (`{name}`,
   el esquema que usa el móvil), saneado del nombre y rechazo de
   `root`; se eliminó la segunda definición inalcanzable
   (`FolderNameRequest`, sin saneado).
5. **Puertos por defecto inconsistentes**: resuelto en la tarea 33.
   Puerto por defecto único **8001** en servidor (`app.py`,
   `api/main.py`, `run_vault.sh`, que ahora lee `API_PORT` de `.env`)
   y escritorio (`version_desktop/`). Un `.env` existente manda: el
   puerto real de despliegues y clientes emparejados no cambia.
6. **Warnings de deprecación** (`on_event` → lifespan): sin prisa,
   al tocar el arranque de la API.
