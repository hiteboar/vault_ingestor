'use strict';

// Logica pura de la cola persistente de subidas (tarea 42).
// Sin imports de React Native/Expo para poder probarla con Node en mcserver.

const MAX_QUEUE_ATTEMPTS = 4;
// Por debajo de este tamano la subida va por el servicio nativo en segundo
// plano (rn-background-upload/Gotev), que sigue aunque se cierre la app.
// El limite deja margen frente al tope de cuerpo de Cloudflare (~100 MB).
// Por encima se usa la subida por trozos existente: el archivo queda en la
// cola persistente y se reanuda al reabrir la app (la tarea 43 tratara los
// videos grandes por trozos en segundo plano).
const BACKGROUND_DIRECT_MAX_BYTES = 90 * 1024 * 1024;

const ENTRY_STATES = ['pending', 'uploading', 'failed'];

function backoffMs(attempts) {
  // attempts ya incluye el intento que acaba de fallar (1, 2, 3...).
  const base = 15000 * Math.pow(4, Math.max(0, attempts - 1));
  return Math.min(base, 15 * 60 * 1000);
}

function createEntry(fields, now) {
  const ts = typeof now === 'number' ? now : Date.now();
  return {
    id: fields.id,
    localUri: fields.localUri,
    name: fields.name,
    mimeType: fields.mimeType || 'application/octet-stream',
    folder: fields.folder || 'root',
    originalDate: fields.originalDate || null,
    // Tarea 44: GPS del Share Intent, validado (null nunca se vuelve 0).
    gpsLat: fields && fields.gpsLat !== null && fields.gpsLat !== undefined && Number.isFinite(Number(fields.gpsLat)) && Number(fields.gpsLat) >= -90 && Number(fields.gpsLat) <= 90 ? Number(fields.gpsLat) : null,
    gpsLon: fields && fields.gpsLon !== null && fields.gpsLon !== undefined && Number.isFinite(Number(fields.gpsLon)) && Number(fields.gpsLon) >= -180 && Number(fields.gpsLon) <= 180 ? Number(fields.gpsLon) : null,
    size: fields.size || 0,
    status: 'pending',
    attempts: 0,
    error: null,
    nativeUploadId: null,
    // Tarea 43: lote al que pertenece y sesion de trozos reanudable.
    batchId: fields.batchId || null,
    batchIndex: Number.isFinite(fields.batchIndex) ? fields.batchIndex : null,
    batchTotal: Number.isFinite(fields.batchTotal) ? fields.batchTotal : null,
    batchTotalBytes: Number.isFinite(fields.batchTotalBytes) ? fields.batchTotalBytes : 0,
    chunkUploadId: fields.chunkUploadId || null,
    nextRetryAt: null,
    createdAt: ts,
    updatedAt: ts,
  };
}

function isValidEntry(entry) {
  return Boolean(
    entry &&
    typeof entry.id === 'string' && entry.id &&
    typeof entry.localUri === 'string' && entry.localUri &&
    typeof entry.name === 'string' && entry.name &&
    ENTRY_STATES.includes(entry.status)
  );
}

function sanitizeQueue(raw) {
  if (!Array.isArray(raw)) return [];
  return raw.filter(isValidEntry).map((entry) => ({
    ...createEntry(entry, entry.createdAt || Date.now()),
    ...entry,
    attempts: Number.isFinite(entry.attempts) ? entry.attempts : 0,
    size: Number.isFinite(entry.size) ? entry.size : 0,
  }));
}

// Al arrancar, una entrada 'uploading' puede ser de una sesion JS muerta:
// el servicio nativo pudo terminarla, seguir con ella o haberla perdido.
// Se reprograma con una espera corta para dar tiempo a que llegue el evento
// nativo de fin si sigue viva; si ya subio, la deduplicacion SHA-256 del
// servidor evita el duplicado al reintentarla.
function recoverOnStartup(queue, now) {
  const ts = typeof now === 'number' ? now : Date.now();
  return queue.map((entry) => {
    if (entry.status !== 'uploading') return entry;
    return {
      ...entry,
      status: 'pending',
      nextRetryAt: ts + 60000,
      updatedAt: ts,
    };
  });
}

function nextDueEntry(queue, now) {
  const ts = typeof now === 'number' ? now : Date.now();
  const due = queue
    .filter((entry) => entry.status === 'pending')
    .filter((entry) => !entry.nextRetryAt || entry.nextRetryAt <= ts)
    .sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0));
  return due.length ? due[0] : null;
}

function nextWakeAt(queue, now) {
  const ts = typeof now === 'number' ? now : Date.now();
  const future = queue
    .filter((entry) => entry.status === 'pending' && entry.nextRetryAt && entry.nextRetryAt > ts)
    .map((entry) => entry.nextRetryAt);
  return future.length ? Math.min(...future) : null;
}

// Devuelve la entrada tras un fallo: reprogramada si quedan intentos,
// 'failed' (esperando reintento manual) si se agotaron. Nunca se descarta
// el archivo por un fallo de red.
function applyFailure(entry, errorMessage, now) {
  const ts = typeof now === 'number' ? now : Date.now();
  const attempts = (entry.attempts || 0) + 1;
  if (attempts >= MAX_QUEUE_ATTEMPTS) {
    return {
      ...entry,
      attempts,
      status: 'failed',
      error: errorMessage || 'Error de subida',
      nativeUploadId: null,
      nextRetryAt: null,
      updatedAt: ts,
    };
  }
  return {
    ...entry,
    attempts,
    status: 'pending',
    error: errorMessage || 'Error de subida',
    nativeUploadId: null,
    nextRetryAt: ts + backoffMs(attempts),
    updatedAt: ts,
  };
}

function applyManualRetry(entry, now) {
  const ts = typeof now === 'number' ? now : Date.now();
  return {
    ...entry,
    status: 'pending',
    attempts: 0,
    error: null,
    nativeUploadId: null,
    nextRetryAt: null,
    updatedAt: ts,
  };
}

// Tarea 43: progreso claro por archivo y por lote. Las entradas completadas
// salen de la cola, asi que el lote se reconstruye con batchTotal/
// batchTotalBytes guardados en cada entrada: hecho = total - lo que queda
// en cola + lo ya subido del archivo en curso.
function queueProgress(queue, progress) {
  const entries = Array.isArray(queue) ? queue : [];
  const current = entries.find((e) => e.status === 'uploading') || entries[0] || null;
  const filePercent = progress && Number.isFinite(progress.percent)
    ? Math.min(100, Math.max(0, Math.round(progress.percent))) : 0;
  const loadedBytes = progress && Number.isFinite(progress.loadedBytes) ? progress.loadedBytes : 0;
  let batchTotal = entries.length;
  let batchDone = 0;
  let overallPercent = filePercent;
  let totalBytes = entries.reduce((s, e) => s + (e.size || 0), 0);
  let doneBytes = loadedBytes;
  if (current && current.batchId && current.batchTotal) {
    const inBatch = entries.filter((e) => e.batchId === current.batchId);
    batchTotal = current.batchTotal;
    batchDone = Math.max(0, batchTotal - inBatch.length);
    if (current.batchTotalBytes > 0) {
      totalBytes = current.batchTotalBytes;
      const remaining = inBatch.reduce((s, e) => s + (e.size || 0), 0);
      doneBytes = Math.max(0, Math.min(totalBytes, totalBytes - remaining + loadedBytes));
      overallPercent = totalBytes ? Math.round((doneBytes / totalBytes) * 100) : filePercent;
    } else if (batchTotal > 0) {
      overallPercent = Math.round(((batchDone + filePercent / 100) / batchTotal) * 100);
    }
  }
  return {
    currentName: current ? current.name : null,
    currentIndex: current && Number.isFinite(current.batchIndex) ? current.batchIndex + 1 : null,
    batchTotal,
    batchDone,
    remaining: entries.length,
    failed: entries.filter((e) => e.status === 'failed').length,
    filePercent,
    overallPercent: Math.min(100, Math.max(0, overallPercent)),
    loadedBytes,
    doneBytes,
    totalBytes,
  };
}

// Trozos que faltan por subir dada la lista de recibidos del servidor.
function missingChunks(totalChunks, received) {
  const got = new Set(Array.isArray(received) ? received : []);
  const missing = [];
  for (let i = 0; i < totalChunks; i++) if (!got.has(i)) missing.push(i);
  return missing;
}

function useBackgroundDirect(entry) {
  return !entry.size || entry.size <= BACKGROUND_DIRECT_MAX_BYTES;
}

function discardFailed(queue) {
  const entries = Array.isArray(queue) ? queue : [];
  const remaining = [];
  const removed = [];
  for (const entry of entries) {
    if (entry && entry.status === 'failed') {
      removed.push(entry);
    } else {
      remaining.push(entry);
    }
  }
  return { queue: remaining, removed };
}

function cancelAllEntries(queue) {
  const entries = Array.isArray(queue) ? queue : [];
  return { queue: [], removed: [...entries] };
}

const STALL_TIMEOUT_MS = 120000;
function isStalled(lastProgressAt, now, timeoutMs = STALL_TIMEOUT_MS) {
  return lastProgressAt > 0 && now - lastProgressAt > timeoutMs;
}

module.exports = {
  STALL_TIMEOUT_MS,
  isStalled,
  MAX_QUEUE_ATTEMPTS,
  BACKGROUND_DIRECT_MAX_BYTES,
  backoffMs,
  createEntry,
  isValidEntry,
  sanitizeQueue,
  recoverOnStartup,
  nextDueEntry,
  nextWakeAt,
  applyFailure,
  applyManualRetry,
  useBackgroundDirect,
  queueProgress,
  missingChunks,
  discardFailed,
  cancelAllEntries,
};
