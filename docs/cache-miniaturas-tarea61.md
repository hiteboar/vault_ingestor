# Optimización de Limpieza de Caché de Miniaturas (Tarea 61)

## Problema
En versiones anteriores (main 0996ef2), cada vez que se generaba una miniatura nueva, se ejecutaba de forma síncrona la función `maintain_cache(...)` barriendo el sistema de ficheros de `CACHE_DIR` mediante globbing intensivo para comprobar tamaños y eliminar elementos antiguos. Con lotes grandes de miniaturas, esto generaba un cuello de botella severo de E/S en disco, ralentizando drásticamente la pre-generación y las peticiones concurrentes.

## Mecanismo de Solución
1. **Umbral Configurable ($N=50$ por defecto)**: Se introduce la variable de entorno `THUMB_CACHE_CLEANUP_EVERY` (con helper `_thumb_cache_cleanup_every()`). La limpieza de caché ya no ocurre en cada miniatura, sino cada $N$ miniaturas generadas.
2. **Concurrencia No Bloqueante en Hilo Daemon**: El mantenimiento se delega a un hilo daemon (`_run_cache_maintenance()`) lanzado mediante `_maybe_schedule_cache_maintenance()`.
3. **Guardas Anti-concurrencia**: Se utiliza un flag protegido por `_cache_lock` (`_cache_cleanup_running`) que evita lanzar ejecuciones solapadas si una limpieza previa aún está en curso. El lock protege exclusivamente el contador y el flag, nunca operaciones de disco o globbing.
4. **Cierre del Worker**: Al finalizar (`finally`) el worker de pre-generación (`pre_generate_thumbnails_worker`), se fuerza una ejecución de mantenimiento (`force=True`) para garantizar que la caché quede limpia incluso si el lote no alcanzó el umbral $N$ o si se arrancó con una caché sobredimensionada.

## Comparativa de Rendimiento
Medición realizada por el Manager en `mcserver` con lote sintético (50 miniaturas 800x600, caché previa de 2000 ficheros de 2 KB):
- **ANTES (main 0996ef2)**:
  - Ejecuciones de `maintain_cache`: 50
  - Tiempo total del lote: 1,825 s
  - Media: 36,5 ms/miniatura
- **DESPUÉS (tarea 61)**:
  - Ejecuciones de `maintain_cache`: 1
  - Tiempo total del lote: 0,780 s
  - Media: 15,6 ms/miniatura

## Notas Adicionales
- **Raspberry Pi / Almacenamiento Externo**: Se plantea la hipótesis de una mejora exponencial de rendimiento en entornos con E/S limitada (como Raspberry Pi con disco externo USB), pendiente de confirmación en despliegue físico.
- **Cota de Superación de Límite**: Entre limpiezas consecutivas, la caché puede superar temporalmente el tamaño máximo configurado (`THUMB_CACHE_MAX_MB`) como máximo en $N-1$ miniaturas (aproximadamente 0,5 a 2 MB típicos frente al límite por defecto de 500 MB), un compromiso de diseño perfectamente asumible frente al beneficio de rendimiento obtenido.
