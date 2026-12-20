import * as FileSystem from 'expo-file-system/legacy';
import * as IntentLauncher from 'expo-intent-launcher';
import * as Sharing from 'expo-sharing';
import { Platform } from 'react-native';

const GITHUB_REPO = 'hiteboar/vault_ingestor';
const GITHUB_API_URL = `https://api.github.com/repos/${GITHUB_REPO}/releases/latest`;
const APK_MIME_TYPE = 'application/vnd.android.package-archive';
// FLAG_GRANT_READ_URI_PERMISSION. Sin FLAG_ACTIVITY_NEW_TASK:
// IntentLauncher.startActivityAsync lanza con startActivityForResult y
// una tarea nueva puede volver cancelada al instante sin mostrar el
// instalador (botón «Instalar ahora» sin reacción ni error).
const FLAG_GRANT_READ_URI_PERMISSION = 1;
// Si el intent vuelve cancelado casi al instante, Android no llegó a
// mostrar el instalador; si tarda más, lo mostró y el usuario canceló.
const UMBRAL_CANCELACION_INMEDIATA_MS = 900;

/**
 * Compara dos versiones semánticas (v1 y v2).
 * Devuelve:
 *   1 si v1 > v2
 *  -1 si v1 < v2
 *   0 si v1 == v2
 */
export const compareVersions = (v1, v2) => {
  const cleanV1 = (v1 || '').replace(/^v/i, '').trim();
  const cleanV2 = (v2 || '').replace(/^v/i, '').trim();

  const parts1 = cleanV1.split('.').map(p => parseInt(p, 10) || 0);
  const parts2 = cleanV2.split('.').map(p => parseInt(p, 10) || 0);

  const maxLength = Math.max(parts1.length, parts2.length, 3);
  for (let i = 0; i < maxLength; i++) {
    const num1 = parts1[i] || 0;
    const num2 = parts2[i] || 0;
    if (num1 > num2) return 1;
    if (num1 < num2) return -1;
  }
  return 0;
};

/**
 * Consulta la última versión publicada en GitHub Releases.
 * @param {string} currentVersion - Versión actual de la app (ej. "1.0.0")
 */
export const checkForUpdate = async (currentVersion = '1.0.0') => {
  try {
    const response = await fetch(GITHUB_API_URL, {
      headers: {
        'Accept': 'application/vnd.github.v3+json',
        'User-Agent': 'VaultMobileApp'
      }
    });

    if (!response.ok) {
      if (response.status === 404) {
        return { hasUpdate: false, error: 'No hay lanzamientos publicados en GitHub todavía.' };
      }
      return { hasUpdate: false, error: `GitHub API error: ${response.status}` };
    }

    const data = await response.json();
    const latestTag = data.tag_name || data.name || '';
    const cleanLatest = latestTag.replace(/^v/i, '');

    // Comprobar si la versión de GitHub es más reciente que la instalada
    const hasNewerVersion = compareVersions(cleanLatest, currentVersion) > 0;

    // Buscar el archivo .apk en los assets del release
    let apkAsset = null;
    if (data.assets && Array.isArray(data.assets)) {
      apkAsset = data.assets.find(asset => 
        asset.name && asset.name.toLowerCase().endsWith('.apk')
      );
    }

    return {
      hasUpdate: hasNewerVersion && !!apkAsset,
      hasNewerVersion,
      hasApkAsset: !!apkAsset,
      latestVersion: latestTag,
      cleanVersion: cleanLatest,
      releaseName: data.name || latestTag,
      releaseNotes: data.body || 'Sin notas de lanzamiento disponibles.',
      publishedAt: data.published_at,
      apkUrl: apkAsset ? apkAsset.browser_download_url : null,
      apkName: apkAsset ? apkAsset.name : 'vault_update.apk',
      apkSize: apkAsset ? apkAsset.size : 0
    };
  } catch (err) {
    console.warn('[Updater] Error comprobando actualizaciones:', err);
    return { hasUpdate: false, error: err.message };
  }
};

let currentDownloadResumable = null;

/**
 * Descarga el archivo APK reportando el progreso en tiempo real.
 * Valida estado HTTP, tamaño (y el esperado si se conoce) y cabecera
 * ZIP/APK: un archivo inválido hacía que el instalador de Android se
 * cerrara sin mostrar nada.
 * @param {string} apkUrl - URL de descarga del archivo .apk
 * @param {function} onProgress - Callback ({ percent, downloadedBytes, totalBytes })
 * @param {number} expectedSize - Tamaño esperado en bytes (0 si se desconoce)
 * @returns {Promise<string>} Ruta local del archivo descargado
 */
export const downloadApk = async (apkUrl, onProgress, expectedSize = 0) => {
  const targetFile = `${FileSystem.documentDirectory}vault_update.apk`;

  // Limpiar archivo previo si existía
  try {
    const info = await FileSystem.getInfoAsync(targetFile);
    if (info.exists) {
      await FileSystem.deleteAsync(targetFile, { idempotent: true });
    }
  } catch (_) {}

  const callback = (downloadProgress) => {
    const total = downloadProgress.totalBytesExpectedToWrite;
    const written = downloadProgress.totalBytesWritten;
    const progress = total > 0 ? (written / total) : 0;
    const percent = Math.min(100, Math.round(progress * 100));

    if (onProgress) {
      onProgress({
        percent,
        downloadedBytes: written,
        totalBytes: total > 0 ? total : 0,
      });
    }
  };

  currentDownloadResumable = FileSystem.createDownloadResumable(
    apkUrl,
    targetFile,
    {},
    callback
  );

  try {
    const result = await currentDownloadResumable.downloadAsync();

    if (!result || !result.uri) {
      throw new Error('Fallo en la descarga: No se obtuvo URI local del APK.');
    }
    if (typeof result.status === 'number' && (result.status < 200 || result.status >= 300)) {
      throw new Error(`Fallo en la descarga: el servidor respondió HTTP ${result.status}.`);
    }

    const info = await FileSystem.getInfoAsync(result.uri);
    if (!info.exists || !info.size) {
      throw new Error('Fallo en la descarga: el archivo APK está vacío o incompleto.');
    }
    if (expectedSize > 0 && info.size !== expectedSize) {
      throw new Error(
        `Fallo en la descarga: se recibieron ${info.size} bytes y se esperaban ${expectedSize}.`
      );
    }

    // Un APK es un ZIP: empieza por PK\x03\x04, en base64 "UEsD...".
    const cabecera = await FileSystem.readAsStringAsync(result.uri, {
      encoding: FileSystem.EncodingType.Base64,
      position: 0,
      length: 4,
    });
    if (!cabecera || !cabecera.startsWith('UEsD')) {
      throw new Error('El archivo descargado no es un APK válido. Vuelve a intentarlo.');
    }

    return result.uri;
  } catch (err) {
    // No dejar un APK inválido que luego parezca instalable.
    try {
      await FileSystem.deleteAsync(targetFile, { idempotent: true });
    } catch (_) {}
    throw err;
  } finally {
    currentDownloadResumable = null;
  }
};

/**
 * Cancela una descarga activa en curso.
 */
export const cancelDownload = async () => {
  if (currentDownloadResumable) {
    try {
      await currentDownloadResumable.cancelAsync();
    } catch (_) {}
    currentDownloadResumable = null;
  }
};

/**
 * Abre el instalador de paquetes de Android con el APK descargado.
 * Prueba primero la acción específica de instalación y después VIEW;
 * si Android devuelve cancelado casi al instante en ambas (no llegó a
 * mostrar el instalador), lanza un error claro en vez de fallar en
 * silencio.
 * @param {string} localFileUri - Ruta local del archivo .apk
 */
export const installApk = async (localFileUri) => {
  if (Platform.OS !== 'android') {
    throw new Error('La instalación automática de APK solo es compatible con Android.');
  }
  if (!localFileUri) {
    throw new Error('No se ha proporcionado la ruta del archivo APK.');
  }

  const fileInfo = await FileSystem.getInfoAsync(localFileUri);
  if (!fileInfo.exists || !fileInfo.size) {
    throw new Error('El archivo APK descargado no existe o está incompleto. Por favor, descárgalo de nuevo.');
  }

  // Obtener content:// URI compatible con el FileProvider de Android
  const contentUri = await FileSystem.getContentUriAsync(localFileUri);
  if (!contentUri || !contentUri.startsWith('content://')) {
    throw new Error('No se pudo preparar el APK para el instalador de Android. Descárgalo de nuevo.');
  }

  const acciones = [
    'android.intent.action.INSTALL_PACKAGE',
    'android.intent.action.VIEW',
  ];
  const fallos = [];

  for (const accion of acciones) {
    const inicio = Date.now();
    try {
      const resultado = await IntentLauncher.startActivityAsync(accion, {
        data: contentUri,
        flags: FLAG_GRANT_READ_URI_PERMISSION,
        type: APK_MIME_TYPE,
        extra: { 'android.intent.extra.RETURN_RESULT': true },
      });
      const duracion = Date.now() - inicio;
      const cancelado = resultado && resultado.resultCode === 0;
      if (cancelado && duracion < UMBRAL_CANCELACION_INMEDIATA_MS) {
        fallos.push(`${accion}: Android lo cerró sin mostrar el instalador`);
        continue;
      }
      return resultado;
    } catch (err) {
      fallos.push(`${accion}: ${err.message || err}`);
    }
  }

  throw new Error(
    'Android no abrió el instalador. Activa «Instalar aplicaciones desconocidas» ' +
    `para Vault Mobile en Ajustes o descarga el APK de nuevo. (${fallos.join('; ')})`
  );
};

/**
 * Abre la pantalla de ajustes de Android para permitir la instalación
 * de apps de fuentes desconocidas. Lanza si no puede abrirla.
 */
export const openInstallPermissionSettings = async () => {
  if (Platform.OS !== 'android') {
    throw new Error('Los ajustes de instalación solo están disponibles en Android.');
  }
  try {
    await IntentLauncher.startActivityAsync(
      'android.settings.MANAGE_UNKNOWN_APP_SOURCES',
      { data: 'package:com.pccom.vaultingestor' }
    );
  } catch (err) {
    try {
      await IntentLauncher.startActivityAsync(
        'android.settings.APPLICATION_DETAILS_SETTINGS',
        { data: 'package:com.pccom.vaultingestor' }
      );
    } catch (innerErr) {
      throw new Error(
        `No se pudo abrir Ajustes (${err.message || err}; ${innerErr.message || innerErr}).`
      );
    }
  }
};

/**
 * Fallback para abrir o compartir el archivo APK mediante el diálogo
 * nativo del sistema. Lanza si compartir no está disponible o falla.
 */
export const shareApk = async (localFileUri) => {
  if (!localFileUri) {
    throw new Error('No se ha proporcionado la ruta del archivo APK.');
  }
  const isAvailable = await Sharing.isAvailableAsync();
  if (!isAvailable) {
    throw new Error('Compartir no está disponible en este dispositivo.');
  }
  await Sharing.shareAsync(localFileUri, {
    mimeType: APK_MIME_TYPE,
    dialogTitle: 'Instalar actualización de Vault',
    UTI: 'com.android.package-archive',
  });
};
