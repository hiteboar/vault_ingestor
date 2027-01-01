import * as FileSystem from 'expo-file-system/legacy';
import * as Notifications from 'expo-notifications';
import { onCompleted, onError } from 'rn-background-upload';
import * as api from './api';

const core = require('./uploadQueueCore');

export const queueProgress = core.queueProgress;

export const FAILED_CATEGORY_ID = 'vault-upload-failed';
export const RETRY_ACTION_ID = 'retry-upload';

const QUEUE_FILE = `${FileSystem.documentDirectory}upload_queue.json`;
const PENDING_DIR = `${FileSystem.documentDirectory}pending_uploads/`;

let queue = [];
let loaded = false;
let processing = false;
let wakeTimer = null;
let saveChain = Promise.resolve();
let listeners = new Set();
let currentProgress = null; // { id, percent, loadedBytes, totalBytes }
let activeCancel = null;
let activeEntryId = null;
let cancelRequested = false;
let nativeListenersReady = false;
let lastProgressAt = 0;
let queueGeneration = 0;

const emit = () => {
  const snapshot = queue.map((entry) => ({ ...entry }));
  listeners.forEach((listener) => {
    try { listener(snapshot, currentProgress); } catch (_) {}
  });
};

export const subscribeQueue = (listener) => {
  listeners.add(listener);
  listener(queue.map((entry) => ({ ...entry })), currentProgress);
  return () => listeners.delete(listener);
};

const saveQueue = () => {
  const snapshot = JSON.stringify(queue);
  saveChain = saveChain.then(async () => {
    const tmp = `${QUEUE_FILE}.tmp`;
    await FileSystem.writeAsStringAsync(tmp, snapshot);
    // moveAsync no sobrescribe en Android si el destino existe.
    await FileSystem.deleteAsync(QUEUE_FILE, { idempotent: true });
    await FileSystem.moveAsync({ from: tmp, to: QUEUE_FILE });
  }).catch(() => {});
  return saveChain;
};

const loadQueue = async () => {
  if (loaded) return queue;
  loaded = true;
  try {
    const info = await FileSystem.getInfoAsync(QUEUE_FILE);
    if (info.exists) {
      const raw = await FileSystem.readAsStringAsync(QUEUE_FILE);
      queue = core.recoverOnStartup(core.sanitizeQueue(JSON.parse(raw)));
    }
  } catch (_) {
    queue = [];
  }
  await saveQueue();
  emit();
  return queue;
};

const updateEntry = async (id, updater) => {
  queue = queue.map((entry) => (entry.id === id ? updater(entry) : entry));
  await saveQueue();
  emit();
};

const removeEntry = async (entry) => {
  queue = queue.filter((item) => item.id !== entry.id);
  await saveQueue();
  emit();
  try { await FileSystem.deleteAsync(entry.localUri, { idempotent: true }); } catch (_) {}
};

const notify = async (title, body, data, categoryIdentifier) => {
  try {
    const { status } = await Notifications.getPermissionsAsync();
    if (status !== 'granted') return;
    await Notifications.scheduleNotificationAsync({
      content: { title, body, data: data || {}, categoryIdentifier },
      trigger: null,
    });
  } catch (_) {}
};

export const ensureNotificationSetup = async (requestPermission = true) => {
  try {
    const { status: existing } = await Notifications.getPermissionsAsync();
    if (requestPermission && existing !== 'granted') {
      await Notifications.requestPermissionsAsync();
    }
    await Notifications.setNotificationCategoryAsync(FAILED_CATEGORY_ID, [
      { identifier: RETRY_ACTION_ID, buttonTitle: 'Reintentar', options: { opensAppToForeground: true } },
    ]);
  } catch (_) {}
};

// Si la app se reabre mientras el servicio nativo aun sube (o justo al
// terminar), su evento puede llegar a esta sesion JS: se cierra la entrada
// sin volver a subir. Las que ya procesa esta sesion las resuelve su promesa.
const ensureNativeListeners = () => {
  if (nativeListenersReady) return;
  nativeListenersReady = true;
  onCompleted(async (event) => {
    const entry = queue.find((item) => item.nativeUploadId && item.nativeUploadId === event.id);
    if (!entry || entry.id === activeEntryId) return;
    if (event.responseCode >= 200 && event.responseCode < 300) {
      await removeEntry(entry);
      await notify('Subida completada', `Se ha subido ${entry.name}.`);
      processQueue();
    }
  });
  onError(async (event) => {
    const entry = queue.find((item) => item.nativeUploadId && item.nativeUploadId === event.id);
    if (!entry || entry.id === activeEntryId) return;
    await handleFailure(entry, event.error || 'Error de subida');
  });
};

const handleFailure = async (entry, message) => {
  const updated = core.applyFailure(entry, message);
  await updateEntry(entry.id, () => updated);
  if (updated.status === 'failed') {
    await notify(
      'No se pudo subir',
      `${entry.name} sigue guardado en Vault. Pulsa Reintentar cuando vuelva la conexion.`,
      { entryId: entry.id },
      FAILED_CATEGORY_ID,
    );
  }
  scheduleWake();
};

const scheduleWake = () => {
  if (wakeTimer) {
    clearTimeout(wakeTimer);
    wakeTimer = null;
  }
  const wakeAt = core.nextWakeAt(queue);
  if (wakeAt) {
    wakeTimer = setTimeout(() => { wakeTimer = null; processQueue(); }, Math.max(1000, wakeAt - Date.now()));
  }
};

const safeFileName = (name) => (name || 'shared.bin').replace(/[^\w.\- ]+/g, '_');

// Tarea 43: lote resiliente. Cada archivo se copia y se encola por separado
// y se persiste en cuanto entra: si la copia de uno falla (20 fotos y un
// video grande es el caso tipico), el resto sigue encolado y el fallo se
// devuelve para avisarlo, sin copias huerfanas ni todo-o-nada.
export const enqueueSharedFiles = async (files, folder) => {
  await loadQueue();
  ensureNativeListeners();
  await ensureNotificationSetup();
  await FileSystem.makeDirectoryAsync(PENDING_DIR, { intermediates: true }).catch(() => {});

  const batchId = `lote-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const batchTotalBytes = files.reduce((s, f) => s + (f.size || 0), 0);
  const entries = [];
  const failures = [];
  for (let index = 0; index < files.length; index++) {
    const file = files[index];
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    const name = safeFileName(file.name);
    const localUri = `${PENDING_DIR}${id}-${name}`;
    try {
      const sourceUri = file.uri.startsWith('file://') || file.uri.startsWith('content://')
        ? file.uri
        : `file://${file.uri}`;
      // Copia propia en documentDirectory: el archivo compartido original vive
      // en cache y puede desaparecer si se cierra la app o el sistema limpia.
      await FileSystem.copyAsync({ from: sourceUri, to: localUri });
      let size = file.size || 0;
      try {
        const info = await FileSystem.getInfoAsync(localUri);
        if (info.exists && info.size) size = info.size;
      } catch (_) {}
      const entry = core.createEntry({
        id,
        localUri,
        name,
        mimeType: file.mimeType,
        folder,
        originalDate: file.originalDate,
        gpsLat: file.gpsLat,
        gpsLon: file.gpsLon,
        size,
        batchId,
        batchIndex: index,
        batchTotal: files.length,
        batchTotalBytes,
      });
      entries.push(entry);
      queue = [...queue, entry];
      await saveQueue();
      emit();
    } catch (error) {
      try { await FileSystem.deleteAsync(localUri, { idempotent: true }); } catch (_) {}
      failures.push({ name, error: error && error.message ? error.message : 'Error al copiar' });
    }
  }
  processQueue();
  return { entries, failures };
};

const uploadEntry = async (entry) => {
  const onProgress = (prog) => {
    lastProgressAt = Date.now();
    currentProgress = {
      id: entry.id,
      percent: prog && typeof prog === 'object' ? prog.percent || 0 : prog || 0,
      loadedBytes: prog && typeof prog === 'object' ? prog.loadedBytes || 0 : 0,
      totalBytes: prog && typeof prog === 'object' ? prog.totalBytes || entry.size || 0 : entry.size || 0,
    };
    emit();
  };
  const onCancel = (cancelFn) => { activeCancel = cancelFn; };

  if (core.useBackgroundDirect(entry)) {
    return api.uploadFileDirect(
      entry.localUri,
      entry.name,
      entry.mimeType,
      entry.folder,
      entry.originalDate,
      onProgress,
      onCancel,
      {
        gpsLat: entry.gpsLat,
        gpsLon: entry.gpsLon,
        maxRetries: 3,
        notification: {
          enabled: true,
          autoClear: false,
          onProgressTitle: 'Subiendo a Vault',
          onProgressMessage: entry.name,
          onCompleteTitle: 'Subida completada',
          onCompleteMessage: `Se ha subido ${entry.name}.`,
          onErrorTitle: 'No se pudo subir',
          onErrorMessage: `${entry.name} sigue guardado; se reintentara solo.`,
          onCancelledTitle: 'Subida cancelada',
          onCancelledMessage: entry.name,
        },
        onUploadStarted: (nativeUploadId) => {
          updateEntry(entry.id, (item) => ({ ...item, nativeUploadId, updatedAt: Date.now() }));
        },
      },
    );
  }
  // Archivo grande: trozos reanudables (tarea 43). El upload_id de la sesion
  // se guarda en la entrada persistente en cuanto existe; al reintentar o
  // reabrir la app se consultan los trozos ya recibidos y solo se suben los
  // que faltan, en vez de empezar el video desde cero.
  return api.uploadFileChunked(
    entry.localUri,
    entry.name,
    entry.mimeType,
    entry.folder,
    entry.originalDate,
    onProgress,
    onCancel,
    {
      gpsLat: entry.gpsLat,
      gpsLon: entry.gpsLon,
      resumeUploadId: entry.chunkUploadId || null,
      onSession: (chunkUploadId) => {
        updateEntry(entry.id, (item) => ({ ...item, chunkUploadId, updatedAt: Date.now() }));
      },
    },
  );
};

export const processQueue = async () => {
  await loadQueue();
  ensureNativeListeners();
  if (processing) return;
  const entry = core.nextDueEntry(queue);
  if (!entry) {
    scheduleWake();
    return;
  }
  processing = true;
  const generation = queueGeneration;
  activeEntryId = entry.id;
  currentProgress = { id: entry.id, percent: 0, loadedBytes: 0, totalBytes: entry.size || 0 };
  await updateEntry(entry.id, (item) => ({
    ...item,
    status: 'uploading',
    nextRetryAt: null,
    updatedAt: Date.now(),
  }));
  emit();
  let watchdog = null;
  try {
    const info = await FileSystem.getInfoAsync(entry.localUri);
    if (!info.exists) {
      throw new Error('Archivo local no encontrado');
    }
    lastProgressAt = Date.now();
    await Promise.race([
      uploadEntry(entry),
      new Promise((_, reject) => {
        watchdog = setInterval(() => {
          if (core.isStalled(lastProgressAt, Date.now())) {
            clearInterval(watchdog);
            if (activeCancel) {
              try { activeCancel(); } catch (e) {}
            }
            reject(new Error('Subida sin progreso: se reintentara'));
          }
        }, 15000);
      }),
    ]);
    if (generation !== queueGeneration) return;
    currentProgress = null;
    await removeEntry(entry);
    if (!core.useBackgroundDirect(entry)) {
      await notify('Subida completada', `Se ha subido ${entry.name}.`);
    }
  } catch (error) {
    if (generation !== queueGeneration) return;
    currentProgress = null;
    const message = error && error.message ? error.message : String(error);
    if (cancelRequested || message.includes('cancel')) {
      cancelRequested = false;
      await removeEntry(entry);
    } else {
      const fresh = queue.find((i) => i.id === entry.id) || entry;
      await handleFailure(fresh, message);
    }
  } finally {
    clearInterval(watchdog);
    if (generation === queueGeneration) {
      processing = false;
      activeEntryId = null;
      activeCancel = null;
      currentProgress = null;
      lastProgressAt = 0;
      emit();
      processQueue();
    }
  }
};

export const retryEntry = async (id) => {
  await loadQueue();
  const entry = queue.find((item) => item.id === id);
  if (!entry) return false;
  await updateEntry(id, (item) => core.applyManualRetry(item));
  processQueue();
  return true;
};

export const retryFailed = async () => {
  await loadQueue();
  queue = queue.map((entry) => (entry.status === 'failed' ? core.applyManualRetry(entry) : entry));
  await saveQueue();
  emit();
  processQueue();
};

export const forceClearQueue = async () => {
  cancelRequested = true;
  queueGeneration++;
  if (wakeTimer) {
    clearTimeout(wakeTimer);
    wakeTimer = null;
  }
  const removed = [...queue];
  const cancelFn = activeCancel;
  queue = [];
  currentProgress = null;
  processing = false;
  activeEntryId = null;
  activeCancel = null;
  cancelRequested = false;
  lastProgressAt = 0;
  await saveQueue();
  emit();
  if (cancelFn) {
    Promise.resolve().then(() => cancelFn()).catch(() => {});
  }
  for (const entry of removed) {
    if (entry && entry.localUri) {
      FileSystem.deleteAsync(entry.localUri, { idempotent: true }).catch(() => {});
    }
  }
  return removed.length;
};

export const cancelCurrent = async () => {
  await loadQueue();
  return await forceClearQueue();
};

export const resetUploadQueue = async () => {
  await loadQueue();
  const canceladas = await forceClearQueue();
  return { canceladas };
};

export const discardFailed = async () => {
  await loadQueue();
  const r = core.discardFailed(queue);
  queue = r.queue;
  await saveQueue();
  emit();
  for (const entry of r.removed) {
    if (entry.localUri) {
      try { await FileSystem.deleteAsync(entry.localUri, { idempotent: true }); } catch (_) {}
    }
  }
  scheduleWake();
  processQueue();
};

export const initUploadQueue = async () => {
  await loadQueue();
  ensureNativeListeners();
  // Sin pedir permiso al arrancar: se pide al encolar la primera subida.
  await ensureNotificationSetup(false);
  processQueue();
};
