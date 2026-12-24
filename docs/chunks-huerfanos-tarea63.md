# Desacoplamiento de la Limpieza de Chunks Huérfanos (Tarea 63)

## ¿Qué cambió?
Se ha eliminado la ejecución síncrona de la limpieza de fragmentos huérfanos (`cleanup_orphaned_chunks()`) del endpoint de inicialización de subidas (`POST /api/upload/chunk/init`) y del evento estático de inicio. En su lugar, se implementó una tarea periódica en segundo plano basada en `asyncio` que opera de forma concurrente y no bloqueante mediante `asyncio.to_thread`.

## Justificación del TTL de 24 horas (86400 s)
Anteriormente, el umbral de inactividad era de 2 horas (7200 s). Sin embargo, analizando el comportamiento del cliente:
- El cliente web (`api.js`) reintenta fragmentos con backoff exponencial.
- La cola persistente (`uploadQueueCore.js`) maneja hasta `MAX_QUEUE_ATTEMPTS=4` con backoffs de hasta 15 minutos, pudiendo quedar en estado pendiente a la espera de intervención manual sin límite temporal.

Un umbral de 2 horas purgaba prematuramente sesiones legítimas pausadas por el usuario o red lenta. Ampliar el TTL a **24 horas (86400 segundos)** establece un compromiso óptimo entre la liberación de espacio en disco y la resiliencia ante reconexiones prolongadas.

## Configuración y Variables de Entorno
- `CHUNK_SESSION_TTL_SECONDS`: Tiempo de inactividad requerido para considerar una sesión huérfana y purgarla (Por defecto: `86400` s / 24 h). Valores inválidos o menores/iguales a 0 recurren automáticamente al valor por defecto.
- `CHUNK_CLEANUP_INTERVAL_SECONDS`: Intervalo de ejecución de la tarea periódica en segundo plano (Por defecto: `3600` s / 1 h).

## Compromiso Disco vs. Reanudación
El sistema ahora garantiza que las altas concurrentes no sufran bloqueos por I/O de disco debidos al borrado masivo de sesiones expiradas, delegando esta tarea a un worker protegido por exclusión mutua (`asyncio.Lock`).
