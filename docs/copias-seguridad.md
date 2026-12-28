# Copias de seguridad (`vault_ingestor`)

## Herramienta

- Script: `scripts/copia_seguridad.py`
- Subcomandos: `crear`, `verificar`, `restaurar`, `listar`, `podar`.
- Contexto: `maintenance.py` cubre miniaturas, escaneo y limpieza; no realizaba copias de seguridad.

## Estructura de cada copia

Cada ejecución de `crear` genera un directorio `vault-backup-YYYYMMDD-HHMMSS` con:

- `manifiesto.json`: inventario con suma `sha256` por archivo.
- `metadata.jsonl` (si existe).
- `.vault/linked_devices.json` (si existe).
- `.vault/pending_invites.json` (si existe).
- `dedup/hash_index.json` (si existe).
- `map_places.json` (si existe).
- `uploaded_files/`: contenido completo.

Excluidos (regenerables o temporales):
- `.cache`
- `.upload_chunks`
- `.trash`

## Comandos y ejemplos

```bash
# Crear copia (con retención de 7 copias)
python3 scripts/copia_seguridad.py crear --storage <STORAGE_DIR> --destino <disco-copias> --retener 7

# Verificar integridad de una copia (comprueba manifiesto y sha256)
python3 scripts/copia_seguridad.py verificar --copia <copia>

# Restaurar en un directorio aislado (vacío)
python3 scripts/copia_seguridad.py restaurar --copia <copia> --destino <dir-aislado>

# Restaurar sobre un destino no vacío (requiere --confirmar; aparta el contenido previo a *.apartado-*, no borra)
python3 scripts/copia_seguridad.py restaurar --copia <copia> --destino <dir-aislado> --confirmar

# Listar copias disponibles en un destino
python3 scripts/copia_seguridad.py listar --destino <disco-copias>

# Podar copias antiguas (simulación por defecto, sin borrar)
python3 scripts/copia_seguridad.py podar --destino <disco-copias> --retener 7

# Podar copias antiguas (ejecución real)
python3 scripts/copia_seguridad.py podar --destino <disco-copias> --retener 7 --confirmar
```

## Política de copias, destino y seguridad

- **Frecuencia**: diaria y antes de actualizar la Pi.
- **Retención**: 7 copias diarias; además, mantener 1 copia semanal aparte hasta un máximo de 4 semanales.
- **Destino**: siempre en otro disco o dispositivo distinto al de datos; nunca dentro de `STORAGE_DIR` (el script rechaza destinos dentro de `STORAGE_DIR`).
- **Permisos**: establecer permisos `700` en el destino y copias, ya que `.vault/linked_devices.json` contiene tokens hasheados.

## Copia en caliente y verificación

- Para consistencia total, parar `vault_api` y `vault_bot` antes de ejecutar `crear`.
- Si se realiza en caliente sin parar los servicios, asumir un posible desfase entre ficheros y metadatos.
- Ejecutar siempre `verificar` inmediatamente después de `crear`.

## Procedimiento de restauración

1. Restaurar primero en un directorio aislado (`restaurar --copia <copia> --destino <dir-aislado>`).
2. Verificar la copia y la integridad de los archivos restaurados.
3. Revisar en los metadatos restaurados que los campos `saved_path` hayan sido reescritos correctamente para el destino.
4. Parar `vault_api` y `vault_bot`.
5. Apuntar `STORAGE_DIR` al directorio restaurado o sustituir el directorio actual (si se usa `--confirmar` sobre destino no vacío, el contenido anterior se aparta a `*.apartado-*` sin borrarse).
6. Arrancar `vault_api` y `vault_bot` y comprobar el funcionamiento.

## Recuperación ante fallo del disco externo

1. Parar `vault_api` y `vault_bot` para evitar escrituras incompletas o corrupción adicional.
2. Comprobar el estado físico, montaje y errores del disco afectado sin forzar reparaciones destructivas.
3. Preparar y montar un disco de reemplazo con permisos `700`, garantizando que el destino de copias siga en un dispositivo distinto y fuera de `STORAGE_DIR`.
4. Localizar la última copia válida disponible (diaria o copia semanal aparte) con `listar --destino <disco-copias>`.
5. Ejecutar `verificar --copia <copia>` sobre la copia elegida antes de restaurar.
6. Restaurar en un directorio aislado con `restaurar --copia <copia> --destino <dir-aislado>`.
7. Revisar los `saved_path` reescritos y comprobar los archivos en `uploaded_files/` y ficheros de estado.
8. Apuntar `STORAGE_DIR` al nuevo directorio o sustituir el volumen con los servicios parados.
9. Arrancar `vault_api` y `vault_bot`, verificar acceso y estado, y realizar una nueva copia en cuanto el nuevo destino esté operativo.

## Estado de despliegue en la Pi

- **Nada desplegado en la Pi**: esta documentación y el script no configuran automatización en producción.
- La activación de tareas programadas (`cron` o `systemd`) en la Pi requiere aprobación previa de Francisco.
