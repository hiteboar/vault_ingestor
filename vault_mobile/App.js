import React, { useState, useEffect, useRef } from 'react';
import { 
  StyleSheet, 
  Text, 
  View, 
  TouchableOpacity, 
  TextInput, 
  FlatList, 
  Image, 
  ActivityIndicator,
  StatusBar,
  Dimensions,
  Modal,
  Alert,
  PanResponder,
  ScrollView,
  Switch,
  Platform,
  RefreshControl,
  Animated
} from 'react-native';
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';
import { WebView } from 'react-native-webview';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { CameraView, useCameraPermissions } from 'expo-camera';
import { Video, ResizeMode } from 'expo-av';
import * as FileSystem from 'expo-file-system/legacy';
import * as Sharing from 'expo-sharing';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import * as MediaLibrary from 'expo-media-library';
import * as api from './api';
import { QrCode } from './qr';
import * as uploadQueue from './uploadQueue';
import * as SecureStore from 'expo-secure-store';
import * as updater from './updater';
const { runBulkDelete } = require('./bulkDeleteCore');
const { listaCarpetas, toggleSeleccion, idsDeCarpetas, accionBotonMas } = require('./carpetasCore');
const { clampScale, clampOffset, pinchDistance, nextDoubleTapScale, isZoomed } = require('./zoomCore');
const { resumenLugar, formatRangoFechas, chipsCarpetas, filtrarItemsMapa, agruparPorDia } = require('./mapCore');
const { ZOOM_TOP_PX, alturaPanel, PANEL_BOTTOM, GAP, OVERLAY_TOP } = require('./mapLayoutCore');
const { TILE_URL_TEMPLATE, ATRIBUCION_MAPA, MAX_ZOOM_MAPA, tileUrl, userAgentMapa } = require('./tileCore');
const { getLocationMapHtml, esGpsValido } = require('./locationMapCore');
const { fechaHumana, lugarHumano, carpetaHumana, destinoSubida, miniaturaSubida, progresoHumano } = require('./previewCore');
const { iniciales, colorAvatar, etiquetaRol, agruparPersonas, pasosInvitar, chipMapaCarpeta, carpetasSelector, esTimelineUnificado } = require('./familiaCore');
const { CLAVE_ULTIMA_COMPROBACION, CLAVE_VERSION_AVISADA, debeAvisarVersion, normalizarVersion, textoEstadoActualizacion } = require('./updatePolicy');
import { AppState } from 'react-native';
import { Linking, Share } from 'react-native';
import { useShareIntent } from 'expo-share-intent';
import * as Notifications from 'expo-notifications';

const APP_VERSION = '1.4.7';

const getDeviceName = () => {
  try {
    const brand = Platform.constants?.Brand || '';
    const model = Platform.constants?.Model || '';
    if (brand || model) {
      return `${brand} ${model}`.trim();
    }
  } catch (e) {
    // Fallback if Platform.constants is not available
  }
  return 'Mi móvil';
};

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowAlert: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

const { width, height } = Dimensions.get('window');
const COLUMN_COUNT = 3;
const ITEM_WIDTH = width / COLUMN_COUNT - 4;

// Utility to format sizes
const formatBytes = (bytes, decimals = 2) => {
  if (!bytes || bytes === 0) return '0 Bytes';
  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ['Bytes', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
};

// Tarea 81: Formatea fecha ISO UTC a hora local del dispositivo con desglose relativo
function formatDeviceActivity(isoValue) {
  if (!isoValue || typeof isoValue !== 'string' || isoValue === '—') return '—';
  const date = new Date(isoValue);
  if (Number.isNaN(date.getTime())) return '—';
  let absoluta;
  try {
    absoluta = date.toLocaleString('es-ES', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  } catch (e) {
    const pad = (n) => String(n).padStart(2, '0');
    absoluta = `${pad(date.getDate())}/${pad(date.getMonth() + 1)}/${date.getFullYear()}, ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }
  const diffMs = Date.now() - date.getTime();
  if (diffMs < 0) return absoluta;
  const diffMin = Math.floor(diffMs / 60000);
  if (diffMin < 1) return `ahora mismo · ${absoluta}`;
  if (diffMin < 60) return `hace ${diffMin} min · ${absoluta}`;
  const diffH = Math.floor(diffMin / 60);
  if (diffH < 24) return `hace ${diffH} h · ${absoluta}`;
  return absoluta;
}

function safeDecodeURIComponent(value) {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function parseQueryPairs(query) {
  const params = {};
  if (!query) return params;
  const pairs = query.split('&');
  for (let i = 0; i < pairs.length; i += 1) {
    const pair = pairs[i];
    if (!pair) continue;
    const eqIdx = pair.indexOf('=');
    if (eqIdx === -1) continue;
    const key = safeDecodeURIComponent(pair.slice(0, eqIdx)).trim();
    const val = safeDecodeURIComponent(pair.slice(eqIdx + 1)).trim();
    if (key) {
      params[key] = val;
    }
  }
  return params;
}

function normalizeBaseUrl(value) {
  if (typeof value !== 'string') return '';
  return value.trim().replace(/\/+$/, '');
}

function parseInviteLink(texto, depth = 0) {
  if (depth > 2 || typeof texto !== 'string') return null;
  const raw = texto.trim();
  if (!raw) return null;

  if (raw[0] === '{') {
    let parsed;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return null;
    }
    if (!parsed || typeof parsed !== 'object') return null;
    if (typeof parsed.deep_link === 'string') {
      return parseInviteLink(parsed.deep_link, depth + 1);
    }
    if (typeof parsed.invite_url === 'string') {
      return parseInviteLink(parsed.invite_url, depth + 1);
    }
    const url = normalizeBaseUrl(parsed.url);
    const invite = typeof parsed.invite === 'string' ? parsed.invite.trim() : '';
    if (url && invite) {
      return { url, invite };
    }
    return null;
  }

  if (/^vault-mobile:\/\/connect\?/i.test(raw)) {
    const qIdx = raw.indexOf('?');
    const hashIdx = raw.indexOf('#', qIdx + 1);
    const query = hashIdx === -1 ? raw.slice(qIdx + 1) : raw.slice(qIdx + 1, hashIdx);
    const params = parseQueryPairs(query);
    const url = normalizeBaseUrl(params.url);
    const invite = params.invite ? params.invite.trim() : '';
    if (url && invite) {
      return { url, invite };
    }
    return null;
  }

  const hashIdx = raw.indexOf('#');
  if (hashIdx !== -1) {
    const basePart = raw.slice(0, hashIdx);
    const hashPart = raw.slice(hashIdx + 1);
    const originMatch = basePart.match(/^(https?:\/\/[^/?#]+)/i);
    if (originMatch) {
      const hashParams = parseQueryPairs(hashPart);
      const invite = hashParams.invite ? hashParams.invite.trim() : '';
      if (invite) {
        return { url: originMatch[1], invite };
      }
    }
  }

  return null;
}

function parseLegacyQr(texto) {
  if (typeof texto !== 'string') return null;
  const raw = texto.trim();
  if (!raw || raw[0] !== '{') return null;
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== 'object') return null;
  const url = normalizeBaseUrl(parsed.url);
  const pin =
    typeof parsed.pin === 'string'
      ? parsed.pin.trim()
      : typeof parsed.pin === 'number'
        ? String(parsed.pin).trim()
        : '';
  if (url && pin) {
    return { url, pin };
  }
  return null;
}

function MainApp() {
  const insets = useSafeAreaInsets();
  const [connected, setConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [avisoConexion, setAvisoConexion] = useState('');
  const datosCargadosRef = useRef(false);
  const [view, setView] = useState('map'); const [tab, setTab] = useState('inicio');
const [placeIds, setPlaceIds] = useState(null);
const [zoneIds, setZoneIds] = useState(null);
const [panelState, setPanelState] = useState('retraido');
const [mapChip, setMapChip] = useState('todo');
const [mapFitRequest, setMapFitRequest] = useState(0);
const solicitarAjusteMapa = () => setMapFitRequest((prev) => prev + 1);
const [mapThumbs, setMapThumbs] = useState({});
const mapThumbIdsRef = useRef(new Set());
const mapHtmlRef = useRef(null);
const mapWebViewRef = useRef(null);

const sheetPanResponder = useRef(
  PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: (_, gs) => Math.abs(gs.dy) > 4,
    onPanResponderTerminationRequest: () => false,
    onPanResponderRelease: (_, gs) => {
      if (gs.dy < -40) {
        setPanelState((prev) =>
          prev === 'retraido' ? 'medio' : prev === 'medio' ? 'expandido' : 'expandido'
        );
      } else if (gs.dy > 40) {
        setPanelState((prev) =>
          prev === 'expandido' ? 'medio' : prev === 'medio' ? 'retraido' : 'retraido'
        );
      } else if (Math.abs(gs.dy) < 5) {
        setPanelState((prev) =>
          prev === 'retraido' ? 'medio' : prev === 'medio' ? 'expandido' : 'retraido'
        );
      }
    },
  })
).current;

  const [compressedMode, setCompressedMode] = useState(true);
  
  // Linking state
  const [url, setUrl] = useState('');
  const [pin, setPin] = useState('');
  const [error, setError] = useState('');
  
  // Scanner state
  const [permission, requestPermission] = useCameraPermissions();
  const [showScanner, setShowScanner] = useState(false);
  const [scanned, setScanned] = useState(false);

  const [devicesModal, setDevicesModal] = useState(false);
  const [devices, setDevices] = useState([]);
  const [devicesLoading, setDevicesLoading] = useState(false);
  const [currentDeviceId, setCurrentDeviceId] = useState(null);
  const [privateFolder, setPrivateFolder] = useState(null);
  const [usersSinDispositivos, setUsersSinDispositivos] = useState([]);

  const cargarPersonas = async () => {
    try {
      const [resDev, resMe] = await Promise.all([
        api.fetchDevices ? api.fetchDevices() : Promise.resolve([]),
        api.getMe ? api.getMe() : Promise.resolve(null)
      ]);
      setDevices(Array.isArray(resDev) ? resDev : (resDev?.devices || []));
      setCurrentDeviceId(resMe?.id ?? null);
    } catch (e) {}
  };

  const openDevices = async () => {
    setDevicesModal(true);
    setDevicesLoading(true);
    try {
      const [list, me, users] = await Promise.all([
        api.fetchDevices(),
        api.getMe(),
        api.listUsers ? api.listUsers() : Promise.resolve([])
      ]);
      setDevices(Array.isArray(list) ? list : []);
      setCurrentDeviceId(me?.id ?? null);
      setUsersSinDispositivos(
        Array.isArray(users)
          ? users.filter((u) => u.role !== 'admin' && u.devices === 0)
          : []
      );
    } catch (e) {
      Alert.alert('Error', 'No se pudieron cargar los dispositivos.');
    } finally {
      setDevicesLoading(false);
    }
  };

  const handleReinvite = async (user) => {
    try {
      const data = await api.createInvite([], { name: user.name, userId: user.user_id });
      setInviteData(data);
      setDevicesModal(false);
      setInviteModal(true);
    } catch (e) {
      Alert.alert('Error', 'No se pudo generar la invitación.');
    }
  };

  const confirmRevokeDevice = (device) => {
    const deviceName = device?.name || 'Sin nombre';
    Alert.alert(
      'Revocar dispositivo',
      `¿Deseas revocar el acceso a "${deviceName}"?`,
      [
        { text: 'Cancelar', style: 'cancel' },
        {
          text: 'Revocar',
          style: 'destructive',
          onPress: async () => {
            setDevicesLoading(true);
            try {
              await api.revokeDevice(device.id);
              const list = await api.fetchDevices();
              setDevices(Array.isArray(list) ? list : []);
            } catch (err) {
              Alert.alert('Error', 'No se pudo revocar el dispositivo.');
            } finally {
              setDevicesLoading(false);
            }
          },
        },
      ]
    );
  };

  const toggleDeviceFolder = async (device, folder) => {
    const base = (device.allowed_folders || []).filter(
      (f) => f !== '*' && !f.startsWith('privado_')
    );
    const next = base.includes(folder)
      ? base.filter((f) => f !== folder)
      : [...base, folder];
    try {
      await api.updateDeviceFolders(device.id, next);
      const list = await api.fetchDevices();
      setDevices(Array.isArray(list) ? list : []);
    } catch (err) {
      Alert.alert('Error', 'No se pudieron cambiar las carpetas compartidas.');
    }
  };

  const confirmRevokeUser = (device) => {
    if (!device?.user_id) return;
    const userName = device?.name || 'Sin nombre';
    Alert.alert(
      'Revocar usuario',
      `¿Deseas revocar el acceso de "${userName}" y todos sus dispositivos?`,
      [
        { text: 'Cancelar', style: 'cancel' },
        {
          text: 'Revocar',
          style: 'destructive',
          onPress: async () => {
            setDevicesLoading(true);
            try {
              await api.revokeUserDevices(device.user_id);
              const list = await api.fetchDevices();
              setDevices(Array.isArray(list) ? list : []);
            } catch (err) {
              Alert.alert('Error', 'No se pudo revocar el usuario.');
            } finally {
              setDevicesLoading(false);
            }
          },
        },
      ]
    );
  };

  const confirmRevokeOtherDevices = () => {
    const others = devices.filter(d => d.id !== currentDeviceId).length;
    if (others === 0) return;
    Alert.alert(
      'Revocar dispositivos',
      '¿Estás seguro de que deseas revocar todos los demás dispositivos?',
      [
        { text: 'Cancelar', style: 'cancel' },
        {
          text: 'Revocar',
          style: 'destructive',
          onPress: async () => {
            try {
              await api.revokeOtherDevices();
              const list = await api.fetchDevices();
              setDevices(Array.isArray(list) ? list : []);
            } catch (e) {
              Alert.alert('Error', 'No se pudieron revocar los dispositivos.');
            }
          }
        }
      ]
    );
  };

const [pendingInvite, setPendingInvite] = useState(null);
const connectedRef = useRef(connected);

useEffect(() => {
  connectedRef.current = connected;
}, [connected]);

const handleInviteLink = (texto) => {
  const inviteData = parseInviteLink(texto);
  if (!inviteData) return false;
  if (connectedRef.current) {
    Alert.alert('Ya estás conectado', 'Este teléfono ya tiene acceso a la galería.');
    return true;
  }
  setPendingInvite(inviteData);
  setError('');
  return true;
};

useEffect(() => {
  let active = true;
  Linking.getInitialURL()
    .then((initialUrl) => {
      if (active && initialUrl) {
        handleInviteLink(initialUrl);
      }
    })
    .catch(() => {});

  const subscription = Linking.addEventListener('url', (e) => {
    if (e && e.url) {
      handleInviteLink(e.url);
    }
  });

  return () => {
    active = false;
    subscription.remove();
  };
}, []);

const handleConnectInvite = async () => {
  if (!pendingInvite || connectingInvite) return;
  setError('');
  setConnectingInvite(true);
  try {
    const data = await api.exchangeInvite(pendingInvite.url, pendingInvite.invite, getDeviceName());
    await api.saveConnection(pendingInvite.url, data.token);
    setPendingInvite(null);
    setConnected(true);
    await loadData();
  } catch {
    setError('La invitación no es válida o ha caducado. Pide una nueva.');
  } finally {
    setConnectingInvite(false);
  }
};

  // Data & Role state
  const [items, setItems] = useState([]);

useEffect(() => {
  const gpsItems = (items || []).filter(
    (it) =>
      it &&
      it.id != null &&
      it.gps &&
      typeof it.gps.lat === 'number' &&
      Number.isFinite(it.gps.lat) &&
      typeof it.gps.lon === 'number' &&
      Number.isFinite(it.gps.lon) &&
      !mapThumbIdsRef.current.has(it.id)
  );
  if (gpsItems.length === 0) return;

  let cancelled = false;
  const pendingIds = [];
  gpsItems.forEach((it) => {
    mapThumbIdsRef.current.add(it.id);
    pendingIds.push(it.id);
  });

  Promise.all(
    gpsItems.map((it) =>
      Promise.resolve()
        .then(() => api.getThumbUrl(it))
        .then((res) => ({ id: it.id, uri: res && res.uri ? res.uri : '' }))
        .catch(() => ({ id: it.id, uri: '' }))
    )
  ).then((results) => {
    if (cancelled) {
      pendingIds.forEach((id) => mapThumbIdsRef.current.delete(id));
      return;
    }
    const updates = {};
    let hasUpdates = false;
    results.forEach(({ id, uri }) => {
      if (uri) {
        updates[id] = uri;
        hasUpdates = true;
      }
    });
    if (hasUpdates) {
      setMapThumbs((prev) => ({ ...prev, ...updates }));
    }
  });

  return () => {
    cancelled = true;
  };
}, [items]);

useEffect(() => {
  if (view !== 'map' || !mapWebViewRef.current) return;
  const payload = filtrarItemsMapa(items || [], {
    chip: mapChip,
    privateFolder,
  })
    .filter(
      (it) =>
        it &&
        it.gps &&
        typeof it.gps.lat === 'number' &&
        Number.isFinite(it.gps.lat) &&
        typeof it.gps.lon === 'number' &&
        Number.isFinite(it.gps.lon)
    )
    .map((it) => ({
      id: it.id,
      lat: it.gps.lat,
      lon: it.gps.lon,
      thumb: mapThumbs[it.id] || '',
    }));
  const js = `window.mapFitRequest=${mapFitRequest};window.mapData=${JSON.stringify(payload).replace(/</g, '\\u003c')};if(typeof initMap==='function'){initMap();}true;`;
  mapWebViewRef.current.injectJavaScript(js);
}, [view, items, mapThumbs, mapChip, mapFitRequest, privateFolder]);

  const [status, setStatus] = useState(null);
  const [role, setRole] = useState('standard');
  const [myUserId, setMyUserId] = useState(null);
  const [shareFolderName, setShareFolderName] = useState(null);
  const [shareUsers, setShareUsers] = useState([]);
  const [currentFolder, setCurrentFolder] = useState('root');
  const [foldersMeta, setFoldersMeta] = useState({});
  const [sortMode, setSortMode] = useState('time');
  const [showSortMenu, setShowSortMenu] = useState(false);
  
  // Modals state
  const initialUploadState = {
    active: false,
    current: 0,
    total: 0,
    currentFileName: '',
    filePercent: 0,
    fileLoadedBytes: 0,
    fileTotalBytes: 0,
    overallPercent: 0,
    totalLoadedBytes: 0,
    totalBatchBytes: 0,
    statusText: ''
  };
  const [uploadMenuVisible, setUploadMenuVisible] = useState(false);
  const [uploadTargetFolder, setUploadTargetFolder] = useState(null);
  const [uploadState, setUploadState] = useState(initialUploadState);
  const [isCancellingUpload, setIsCancellingUpload] = useState(false);
  const activeUploadCancelRef = React.useRef(null); // holds { cancel: fn } for current upload
  
  // Custom Gallery state
  const [galleryVisible, setGalleryVisible] = useState(false);
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedItems, setSelectedItems] = useState(new Set());
  const [carpetaAbierta, setCarpetaAbierta] = useState(false);
  const [selectedFolders, setSelectedFolders] = useState(new Set());
  const [deleting, setDeleting] = useState(false);
  const [deleteProgress, setDeleteProgress] = useState({ done: 0, total: 0 });
  const [linking, setLinking] = useState(false);
  const [connectingInvite, setConnectingInvite] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadProgress, setDownloadProgress] = useState({ done: 0, total: 0 });
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [deletingFolder, setDeletingFolder] = useState(false);
  const [creatingInvite, setCreatingInvite] = useState(false);
  const [galleryAssets, setGalleryAssets] = useState([]);
  const [selectedGalleryIds, setSelectedGalleryIds] = useState(new Set());
  const [galleryHasNextPage, setGalleryHasNextPage] = useState(true);
  const [galleryEndCursor, setGalleryEndCursor] = useState(null);
  const [galleryLoading, setGalleryLoading] = useState(false);
  const [previewItem, setPreviewItem] = useState(null);
  const [previewSrc, setPreviewSrc] = useState(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState(null);
  const [previewActionBusy, setPreviewActionBusy] = useState(false);
  const [showInfo, setShowInfo] = useState(false);
  const [fileInfo, setFileInfo] = useState(null);
  const [infoLoading, setInfoLoading] = useState(false);
  const [gpsLatInput, setGpsLatInput] = useState('');
  const [gpsLonInput, setGpsLonInput] = useState('');
  const [gpsSaving, setGpsSaving] = useState(false);
  const [showLocationEditor, setShowLocationEditor] = useState(false);
  const [selectedGps, setSelectedGps] = useState(null);
const [moveIds, setMoveIds] = useState(null);
  const [moveFolders, setMoveFolders] = useState([]);
  const [moveLoading, setMoveLoading] = useState(false);
  const [moving, setMoving] = useState(false);
  const [inviteModal, setInviteModal] = useState(false);
  const [inviteData, setInviteData] = useState(null);
  const [newFolderModal, setNewFolderModal] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  
  // Share Intent state
  const { hasShareIntent, shareIntent, resetShareIntent } = useShareIntent();
  const [showShareModal, setShowShareModal] = useState(false);
  const [shareFiles, setShareFiles] = useState([]);
  const [shareUploadState, setShareUploadState] = useState(initialUploadState);
  const activeShareUploadCancelRef = React.useRef(null);
  const [selectedShareFolder, setSelectedShareFolder] = useState('root');
  // Cola persistente de subidas compartidas (tarea 42)
  const [queueEntries, setQueueEntries] = useState([]);
  const [queueProgress, setQueueProgress] = useState(null);
  
  // Date filters for timeline
  const [selectedYear, setSelectedYear] = useState('All');
  const [selectedMonth, setSelectedMonth] = useState('All');
  
  // UI - Drawer & Refresh
  const [inviteConfigModal, setInviteConfigModal] = useState(false);
  const [selectedInviteFolders, setSelectedInviteFolders] = useState([]);
  const [inviteName, setInviteName] = useState('');
  const [inviteUserId, setInviteUserId] = useState(null);
  const [inviteUsers, setInviteUsers] = useState([]);

  const [lastUpdated, setLastUpdated] = useState(new Date());

  // App Update state
  const [updateInfo, setUpdateInfo] = useState(null);
  const [updateModalVisible, setUpdateModalVisible] = useState(false);
  const [isCheckingUpdate, setIsCheckingUpdate] = useState(false);
  const [updateEstado, setUpdateEstado] = useState('sin-comprobar');
  const [updateUltima, setUpdateUltima] = useState(null);
  const [isInstalling, setIsInstalling] = useState(false);
  const installingRef = React.useRef(false);
  const [updateDownloadState, setUpdateDownloadState] = useState({
    downloading: false,
    percent: 0,
    downloadedBytes: 0,
    totalBytes: 0,
    error: null,
    downloadedUri: null,
  });

  const handleCheckUpdate = async (manual = false) => {
    if (isCheckingUpdate) return;
    setIsCheckingUpdate(true);
    setUpdateEstado('buscando');
    try {
      const result = await updater.checkForUpdate(APP_VERSION);
      const ahoraMs = Date.now();
      try {
        await SecureStore.setItemAsync(CLAVE_ULTIMA_COMPROBACION, String(ahoraMs));
      } catch (_) {}
      setUpdateUltima(ahoraMs);

      if (result.hasUpdate) {
        const versionNueva = normalizarVersion(result.latestVersion);
        try {
          const avisada = await SecureStore.getItemAsync(CLAVE_VERSION_AVISADA);
          if (debeAvisarVersion(avisada, versionNueva)) {
            await SecureStore.setItemAsync(CLAVE_VERSION_AVISADA, versionNueva);
          }
        } catch (_) {}
        setUpdateInfo(result);
        setUpdateEstado('nueva');
        if (manual) {
          setUpdateModalVisible(true);
        }
      } else if (result.error) {
        setUpdateEstado('error');
        if (manual) {
          Alert.alert('Actualizaciones', result.error);
        }
      } else {
        setUpdateInfo(null);
        setUpdateEstado('al-dia');
        if (manual) {
          if (result.hasNewerVersion && !result.hasApkAsset) {
            Alert.alert(
              'Nueva versión detectada',
              `Se ha publicado la versión ${result.latestVersion}, pero aún no tiene el archivo APK adjunto en GitHub Releases.`
            );
          } else {
            Alert.alert(
              'Actualizaciones',
              `¡Estás al día! Vault Mobile v${APP_VERSION} es la versión más reciente.`
            );
          }
        }
      }
    } catch (e) {
      setUpdateEstado('error');
      if (manual) Alert.alert('Error', 'No se pudo comprobar la actualización: ' + e.message);
    } finally {
      setIsCheckingUpdate(false);
    }
  };

  const handleInstallUpdate = async (uriToInstall) => {
    if (installingRef.current) return;
    const targetUri = uriToInstall || updateDownloadState.downloadedUri;
    if (!targetUri) {
      Alert.alert('Error', 'No se ha encontrado el archivo descargado. Vuelve a descargarlo.');
      return;
    }

    installingRef.current = true;
    setIsInstalling(true);
    // Cerrar el modal antes de lanzar el instalador: si queda abierto,
    // la pantalla de Android puede quedar detrás y parecer que el
    // botón «Instalar ahora» no reacciona. downloadedUri se conserva
    // para reintentar reabriendo el modal.
    setUpdateModalVisible(false);
    try {
      const resultado = await updater.installApk(targetUri);
      if (resultado && resultado.resultCode === 0) {
        // El instalador se mostró y el usuario canceló: reabrir el
        // modal para poder reintentar con «Instalar ahora».
        setUpdateModalVisible(true);
      }
    } catch (err) {
      console.error('Error al intentar instalar actualización:', err);
      Alert.alert(
        'Instalación de actualización',
        `No se pudo abrir el instalador automáticamente (${err.message || 'Fallo desconocido'}).\n\nSi es la primera vez, asegúrate de activar "Instalar aplicaciones desconocidas" para Vault Mobile en los Ajustes del sistema.`,
        [
          { text: 'Cancelar', style: 'cancel', onPress: () => setUpdateModalVisible(true) },
          {
            text: 'Abrir Ajustes',
            onPress: async () => {
              try {
                await updater.openInstallPermissionSettings();
                setUpdateModalVisible(true);
              } catch (settingsErr) {
                Alert.alert('Error', settingsErr.message || 'No se pudo abrir Ajustes.');
              }
            },
          },
          {
            text: 'Abrir con otra app',
            onPress: async () => {
              try {
                await updater.shareApk(targetUri);
                setUpdateModalVisible(true);
              } catch (shareErr) {
                Alert.alert('Error', shareErr.message || 'No se pudo abrir el APK con otra app.');
              }
            },
          },
        ]
      );
    } finally {
      installingRef.current = false;
      setIsInstalling(false);
    }
  };

  const handleStartDownloadUpdate = async () => {
    if (!updateInfo || !updateInfo.apkUrl) {
      Alert.alert('Error', 'No hay enlace de descarga disponible para el APK.');
      return;
    }

    setUpdateDownloadState({
      downloading: true,
      percent: 0,
      downloadedBytes: 0,
      totalBytes: updateInfo.apkSize || 0,
      error: null,
      downloadedUri: null,
    });

    try {
      const localUri = await updater.downloadApk(updateInfo.apkUrl, (progress) => {
        setUpdateDownloadState(prev => ({
          ...prev,
          percent: progress.percent,
          downloadedBytes: progress.downloadedBytes,
          totalBytes: progress.totalBytes || prev.totalBytes,
        }));
      }, updateInfo.apkSize || 0);

      setUpdateDownloadState(prev => ({
        ...prev,
        downloading: false,
        downloadedUri: localUri,
      }));

      // Trigger installer automatically
      await handleInstallUpdate(localUri);
    } catch (err) {
      console.error('Error downloading/installing update:', err);
      setUpdateDownloadState(prev => ({
        ...prev,
        downloading: false,
        error: err.message,
      }));
      Alert.alert('Fallo en la actualización', 'No se pudo completar la instalación: ' + err.message);
    }
  };

  const handleCancelUpdateDownload = async () => {
    await updater.cancelDownload();
    setUpdateDownloadState({
      downloading: false,
      percent: 0,
      downloadedBytes: 0,
      totalBytes: 0,
      error: null,
      downloadedUri: null,
    });
    setUpdateModalVisible(false);
  };

  useEffect(() => {
    const unsubscribe = uploadQueue.subscribeQueue((entries, progress) => {
      setQueueEntries(entries);
      setQueueProgress(progress);
    });
    uploadQueue.initUploadQueue();
    const responseSub = Notifications.addNotificationResponseReceivedListener((response) => {
      if (response.actionIdentifier === uploadQueue.RETRY_ACTION_ID) {
        const entryId = response.notification.request.content.data?.entryId;
        if (entryId) uploadQueue.retryEntry(entryId);
        else uploadQueue.retryFailed();
      }
    });
    return () => { unsubscribe(); responseSub.remove(); };
  }, []);

  useEffect(() => {
    checkConnection();
    let activo = true;
    // Silent update check in background 3s after every startup
    const updateTimer = setTimeout(async () => {
      let ultimaRaw = null;
      try {
        ultimaRaw = await SecureStore.getItemAsync(CLAVE_ULTIMA_COMPROBACION);
      } catch (_) {}
      if (!activo) return;
      const ultimaNum = ultimaRaw ? Number(ultimaRaw) : NaN;
      if (Number.isFinite(ultimaNum) && ultimaNum > 0) {
        setUpdateUltima(ultimaNum);
      }
      handleCheckUpdate(false);
    }, 3000);
    return () => {
      activo = false;
      clearTimeout(updateTimer);
    };
  }, []);

  useEffect(() => {
    const subscription = AppState.addEventListener('change', nextAppState => {
      if (nextAppState === 'active') {
        loadData();
        uploadQueue.processQueue();
      }
    });

    // Refresh interval: 30s general, 1s in stats
    const interval = setInterval(() => {
        loadData(false); // Silent load
    }, view === 'stats' ? 1000 : 30000);

    return () => {
      subscription.remove();
      clearInterval(interval);
    };
  }, [connected, view]);

  useEffect(() => {
    if (hasShareIntent && shareIntent && shareIntent.files && shareIntent.files.length > 0) {
      if (!connected) {
        Alert.alert(
          'Sin conexión',
          'Vincula primero este teléfono a tu galería Vault para poder compartir archivos.',
          [{ text: 'OK', onPress: () => resetShareIntent() }]
        );
        return;
      }
      setSelectedShareFolder(currentFolder === 'root' ? 'root' : currentFolder);
      const filesWithDates = shareIntent.files.map(file => ({
          ...file,
          customDate: file.contentDate || ''
      }));
      setShareFiles(filesWithDates);
      setShowShareModal(true);
    }
  }, [hasShareIntent, shareIntent, connected]);

  const checkConnection = async () => {
    const conn = await api.getConnection();
    if (conn.token && conn.url) {
      setConnected(true);
      await loadData();
    } else {
        setLoading(false);
    }
  };

  const loadData = async (showLoading = true) => {
    if (showLoading) setLoading(true);
    try {
      const me = await api.getMe();
      setRole(me.role);
      setPrivateFolder(me.private_folder || null);
      if (me.user_id) setMyUserId(me.user_id);
      const allowedFolders = me.allowed_folders || [];
      if (me.role !== 'admin' && currentFolder === 'root') {
          const initialFolder = me.private_folder || allowedFolders[0];
          if (initialFolder) {
              setCurrentFolder(initialFolder);
          }
      }

      const [itemsList, sysStatus, fMeta] = await Promise.all([
        api.fetchItems(),
        api.fetchStatus(),
        api.fetchFoldersMeta().catch(() => ({}))
      ]);
      
      const uniqueMap = new Map();
      itemsList.forEach(item => {
        uniqueMap.set(item.id, item);
      });
      
      setItems(Array.from(uniqueMap.values()));
      setStatus(sysStatus);
      setFoldersMeta(fMeta || {});
      setLastUpdated(new Date());
      setError('');
      datosCargadosRef.current = true;
      setAvisoConexion('');
    } catch (e) {
      if (e.response?.status === 401) {
        handleLogout();
      } else if (datosCargadosRef.current) {
        setAvisoConexion('Sin conexión con el servidor. Se muestra la última galería cargada.');
      } else {
        setError('Conexión perdida con el servidor.');
        setConnected(false);
      }
    } finally {
      if (showLoading) setLoading(false);
    }
  };

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      await loadData(false);
    } finally {
      setRefreshing(false);
    }
  };

  const handleLink = async () => {
    if (linking) return;
    setError('');
    setLinking(true);
    try {
      const token = await api.verifyPin(url, pin, getDeviceName());
      await api.saveConnection(url, token);
      setConnected(true);
      await loadData();
    } catch (e) {
      if (e && (e.status === 401 || e.status === 403)) {
        setError('PIN incorrecto o caducado. Comprueba el PIN e inténtalo de nuevo.');
      } else if (e && e.status >= 500) {
        setError('El servidor ha respondido con un error. Inténtalo de nuevo en unos minutos.');
      } else if (e && e.status) {
        setError('El servidor ha rechazado la vinculación. Comprueba la URL y el PIN.');
      } else {
        setError('No se pudo conectar con el servidor. Comprueba la URL y tu conexión.');
      }
    } finally {
      setLinking(false);
    }
  };

  const handleLogout = async () => {
    await api.clearConnection();
    setUrl('');
    setPin('');
    datosCargadosRef.current = false;
    setAvisoConexion('');
    setConnected(false);
  };

  const openScanner = async () => {
    if (!permission?.granted) {
      const result = await requestPermission();
      if (!result.granted) {
         setError('Se necesita permiso de cámara para escanear el QR. Actívalo en Ajustes.');
         return;
      }
    }
    setScanned(false);
    setShowScanner(true);
  };

  const handleDeleteItem = async () => {
    if (!previewItem) return;
    
    Alert.alert(
        'Eliminar archivo',
        '¿Seguro que quieres eliminar este archivo para siempre?',
        [
            { text: 'Cancelar', style: 'cancel' },
            { 
                text: 'Eliminar', 
                style: 'destructive',
                onPress: async () => {
                    try {
                        setLoading(true);
                        await api.deleteItem(previewItem.id);
                        setPreviewItem(null);
                        await loadData();
                    } catch (e) {
                        Alert.alert('No se pudo eliminar', 'El archivo sigue en tu galería. Comprueba la conexión e inténtalo de nuevo.');
                    } finally {
                        setLoading(false);
                    }
                }
            }
        ]
    );
  };

const etiquetaCarpetaDestino = (f) => {
    if (!f || f === 'root') return 'Timeline';
    if (f === privateFolder) return 'Mi timeline';
    return f;
  };

  const abrirMover = (ids) => {
    if (!ids || ids.length === 0) return;
    setMoveIds(ids);
    setMoveLoading(true);
    api.fetchFolders()
      .then((folders) => {
        setMoveFolders(Array.isArray(folders) ? folders : []);
      })
      .catch(() => {
        Alert.alert('No se pudo mover', 'No se pudieron cargar tus carpetas. Comprueba la conexión.');
        setMoveIds(null);
      })
      .finally(() => {
        setMoveLoading(false);
      });
  };

  const ejecutarMover = async (folder) => {
    if (moving || !moveIds) return;
    const ids = moveIds;
    const etiqueta = etiquetaCarpetaDestino(folder);
    setMoving(true);
    try {
      const res = await api.moveItems(ids, folder);
      const n = res?.count || ids.length;
      setMoveIds(null);
      setSelectedItems(new Set());
      setSelectionMode(false);
      setPreviewItem(prev => (prev && ids.includes(prev.id) ? { ...prev, context: folder } : prev));
      await loadData();
      Alert.alert('Movido', n === 1 ? `1 archivo movido a ${etiqueta}.` : `${n} archivos movidos a ${etiqueta}.`);
    } catch (e) {
      Alert.alert(
        'No se pudo mover',
        e?.response?.status === 403
          ? 'Solo puedes mover tus imágenes a carpetas a las que tienes acceso.'
          : 'Comprueba la conexión e inténtalo de nuevo.'
      );
    } finally {
      setMoving(false);
    }
  };

  const handleBulkDelete = async () => {
    if (deleting || downloading || selectedItems.size === 0) return;
    Alert.alert(
      'Eliminar Archivos',
      `¿Seguro que deseas eliminar ${selectedItems.size} archivos permanentemente?`,
      [
        { text: 'Cancelar', style: 'cancel' },
        {
          text: 'Eliminar',
          style: 'destructive',
          onPress: async () => {
            const ids = Array.from(selectedItems);
            setDeleting(true);
            setDeleteProgress({ done: 0, total: ids.length });
            try {
              const { deletedIds, failed } = await runBulkDelete(
                ids,
                (id) => api.deleteItem(id),
                (p) => {
                  setDeleteProgress({ done: p.done, total: p.total });
                  setItems((prev) => prev.filter((it) => !p.deletedIds.includes(it.id)));
                  setSelectedItems((prev) => {
                    const n = new Set(prev);
                    p.deletedIds.forEach((id) => n.delete(id));
                    return n;
                  });
                }
              );
              if (failed.length === 0) {
                setSelectedItems(new Set());
                setSelectionMode(false);
                Alert.alert('Eliminados', `${deletedIds.length} archivos eliminados.`);
              } else {
                setSelectedItems(new Set(failed.map((f) => f.id)));
                Alert.alert(
                  'Eliminación parcial',
                  `Se eliminaron ${deletedIds.length} de ${ids.length}. No se pudieron eliminar ${failed.length}; quedan seleccionados para reintentar.`
                );
              }
              await loadData();
              if (failed.length > 0) setSelectedItems(new Set(failed.map((f) => f.id)));
            } catch (e) {
              Alert.alert('Error al eliminar', e.message);
            } finally {
              setDeleting(false);
              setDeleteProgress({ done: 0, total: 0 });
            }
          },
        },
      ]
    );
  };

  const handleBulkDownload = async (idsOverride = null) => {
    if (deleting || downloading) return;
    if (!idsOverride && selectedItems.size === 0) return;
    const { status } = await MediaLibrary.requestPermissionsAsync();
    if (status !== 'granted') {
      Alert.alert('Permiso denegado', 'Se necesita acceso a tus fotos para poder descargar.');
      return;
    }

    try {
        const ids = idsOverride || Array.from(selectedItems);
        setDownloading(true);
        setDownloadProgress({ done: 0, total: ids.length });
        let downloadedCount = 0;
        for (let i = 0; i < ids.length; i++) {
            const item = items.find(it => it.id === ids[i]);
            if (item) {
                const src = await api.getMediaUrl(item);
                const ext = item.name.split('.').pop().toLowerCase();
                const isMedia = ['jpg', 'jpeg', 'png', 'gif', 'webp', 'mp4', 'mov', 'm4v', 'avi', 'mkv', 'webm'].includes(ext);
                if (isMedia) {
                    const fileUri = FileSystem.cacheDirectory + item.name;
                    const downloadRes = await FileSystem.downloadAsync(src.uri, fileUri, { headers: src.headers });
                    await MediaLibrary.saveToLibraryAsync(downloadRes.uri);
                    downloadedCount++;
                }
            }
            setDownloadProgress({ done: i + 1, total: ids.length });
        }
        setSelectedItems(new Set());
        setSelectionMode(false);
        Alert.alert('Descarga Completa', `Se guardaron ${downloadedCount} archivos en tu galería.`);
    } catch (e) {
        Alert.alert('No se pudo descargar', 'Comprueba la conexión y el espacio libre e inténtalo de nuevo.');
    } finally {
        setDownloading(false);
        setDownloadProgress({ done: 0, total: 0 });
    }
  };


  const abrirCarpeta = (name) => { setCurrentFolder(name); setCarpetaAbierta(true); };
  const irMapaCarpeta = (name) => { setMapChip(chipMapaCarpeta(name, privateFolder)); solicitarAjusteMapa(); setTab('inicio'); setView('map'); setUploadMenuVisible(false); };
  const compartirCarpeta = async (name) => {
    setShareFolderName(name);
    try {
      const users = await api.listUsers();
      setShareUsers(users);
    } catch (e) {
      console.error(e);
    }
  };

  const toggleShareUser = async (targetUserId, currentStatus) => {
    if (!shareFolderName) return;
    const newShare = !currentStatus;
    try {
      await api.shareFolder(shareFolderName, targetUserId, newShare);
      await loadData(false);
    } catch (e) {
      Alert.alert('Error', e.message || 'Error al actualizar acceso');
    }
  };
  const toggleCarpetaSeleccionada = (name) => setSelectedFolders((prev) => toggleSeleccion(prev, name));
  const descargarCarpetas = () => handleBulkDownload(idsDeCarpetas(items, Array.from(selectedFolders)));
  const eliminarCarpetas = () => {
    const nombres = Array.from(selectedFolders);
    if (!nombres.length) return;
    Alert.alert('Eliminar', `¿Seguro que deseas eliminar ${nombres.length} carpeta(s) seleccionada(s)?`, [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Eliminar', style: 'destructive', onPress: async () => {
        try {
          if (role === 'admin') {
            for (const name of nombres.filter((n) => n !== 'root' && n !== privateFolder)) await api.deleteFolder(name);
          } else {
            await runBulkDelete(idsDeCarpetas(items, nombres), (id) => api.deleteItem(id), () => {});
          }
          setSelectedFolders(new Set()); await loadData();
        } catch (e) { Alert.alert('Error al eliminar', e.message); }
      } },
    ]);
  };

  const getVisibleSelectableItems = () => getProcessedItems().flatMap(r => r.type === 'row' ? r.items : []).filter(i => !i.isFolder);
  const selectAllVisible = () => { if (deleting || downloading) return; const visible = getVisibleSelectableItems(); if (visible.length === 0) return; setSelectedItems(prev => { const next = new Set(prev); visible.forEach(i => next.add(i.id)); return next; }); };
  const selectNone = () => { if (deleting || downloading) return; const visibleIds = new Set(getVisibleSelectableItems().map(i => i.id)); setSelectedItems(prev => { const next = new Set(prev); visibleIds.forEach(id => next.delete(id)); return next; }); };

  const handleDeleteFolder = async () => {
      if (currentFolder === 'root' || deletingFolder) return;
      
      Alert.alert(
          'Eliminar carpeta',
          `¿Seguro que quieres eliminar la carpeta "${currentFolder}" y TODOS sus archivos físicos? Esta acción no se puede deshacer.`,
          [
              { text: 'Cancelar', style: 'cancel' },
              { 
                  text: 'Eliminar todo', 
                  style: 'destructive',
                  onPress: async () => {
                        try {
                            setDeletingFolder(true);
                            await api.deleteFolder(currentFolder);
                            setCurrentFolder('root');
                            await loadData();
                        } catch (e) {
                            Alert.alert('No se pudo eliminar la carpeta', 'La carpeta sigue como estaba. Comprueba la conexión e inténtalo de nuevo.');
                        } finally {
                            setDeletingFolder(false);
                        }
                  }
              }
          ]
      );
  };

  const handleCreateFolder = async () => {
      if (!newFolderName.trim() || creatingFolder) return;
      try {
          setCreatingFolder(true);
          await api.createFolder(newFolderName.trim());
          setCurrentFolder(newFolderName.trim());
          setNewFolderName('');
          setNewFolderModal(false);
          await loadData();
      } catch (e) {
          Alert.alert('No se pudo crear la carpeta', 'Comprueba que el nombre no exista ya y que haya conexión.');
      } finally {
          setCreatingFolder(false);
      }
  };
  const handleBarcodeScanned = ({ type, data }) => {
    setScanned(true);
    setShowScanner(false);
    if (handleInviteLink(data)) {
      return;
    }
    const legacy = parseLegacyQr(data);
    if (legacy) {
      setUrl(legacy.url);
      setPin(legacy.pin);
      setError('');
      return;
    }
    setError('El código QR no es válido para Vault.');
  };

  const processUploads = async (assets, destinoParam) => {
    const destinoSubidaEfectivo = destinoParam ?? uploadTargetFolder ?? currentFolder;
      setUploadMenuVisible(false);
      if (!assets || assets.length === 0) return;

      const { status: existingStatus } = await Notifications.getPermissionsAsync();
      let finalStatus = existingStatus;
      if (existingStatus !== 'granted') {
          const { status } = await Notifications.requestPermissionsAsync();
          finalStatus = status;
      }

      // Pre-calculate total queue size in bytes
      let totalBatchBytes = 0;
      const assetSizes = [];
      for (let i = 0; i < assets.length; i++) {
          let size = assets[i].size || 0;
          if (!size && assets[i].uri) {
              try {
                  const info = await FileSystem.getInfoAsync(assets[i].uri);
                  if (info.exists && typeof info.size === 'number' && info.size > 0) {
                      size = info.size;
                  }
              } catch (_) {}
          }
          assetSizes.push(size);
          totalBatchBytes += size;
      }

      setUploadState({
          active: true,
          current: 0,
          total: assets.length,
          currentFileName: '',
          filePercent: 0,
          fileLoadedBytes: 0,
          fileTotalBytes: 0,
          overallPercent: 0,
          totalLoadedBytes: 0,
          totalBatchBytes: totalBatchBytes,
          statusText: 'Preparando subida...'
      });
      setIsCancellingUpload(false);
      let successCount = 0;
      let anyFallback = false;
      let cancelled = false;
      let previousCompletedBytes = 0;
      const totalFiles = assets.length;
      
      if (finalStatus === 'granted') {
          await Notifications.scheduleNotificationAsync({
              identifier: "upload-queue",
              content: { title: "Subiendo archivos...", body: `(0 / ${totalFiles}) - Vault Ingestor` },
              trigger: null,
          });
      }
      
      for (let i = 0; i < assets.length; i++) {
          const asset = assets[i];
          const mimeType = asset.mimeType || asset.type || 'application/octet-stream';
          let filename = asset.name || asset.fileName || asset.uri.split('/').pop() || 'upload.bin';
          const currentFileExpectedSize = assetSizes[i] || 0;
          
          // Ensure filename has a valid extension if we know the mimeType
          if (!filename.includes('.') || filename.endsWith('.tmp') || filename.endsWith('.bin')) {
              const extMap = {
                  'image/jpeg': '.jpg',
                  'image/jpg': '.jpg',
                  'image/png': '.png',
                  'image/webp': '.webp',
                  'image/heic': '.heic',
                  'image/heif': '.heif',
                  'video/mp4': '.mp4',
                  'video/quicktime': '.mov',
                  'video/x-matroska': '.mkv',
                  'application/pdf': '.pdf'
              };
              let ext = extMap[mimeType.toLowerCase()];
              if (!ext) {
                  if (mimeType.toLowerCase().startsWith('image/')) {
                      ext = '.jpg';
                  } else if (mimeType.toLowerCase().startsWith('video/')) {
                      ext = '.mp4';
                  }
              }
              if (ext) {
                  const base = filename.replace(/\.(tmp|bin)$/i, '');
                  filename = base + ext;
              }
          }

          setUploadState(prev => ({
              ...prev,
              current: i + 1,
              currentFileName: filename,
              filePercent: 0,
              fileLoadedBytes: 0,
              fileTotalBytes: currentFileExpectedSize,
              statusText: 'Iniciando subida...'
          }));
          
          // Check for cancellation before each file
          if (cancelled) break;

          try {
              let originalDate = null;
              if (asset.exif && asset.exif.DateTimeOriginal) {
                  const parts = asset.exif.DateTimeOriginal.split(' ');
                  if (parts.length === 2) {
                      originalDate = `${parts[0].replace(/:/g, '-')}T${parts[1]}Z`;
                  }
              }
              if (!originalDate && asset.creationTime) {
                  originalDate = new Date(asset.creationTime * (asset.creationTime > 1e11 ? 1 : 1000)).toISOString();
              }
                  
              const resp = await api.uploadFile(
                  asset.uri, 
                  filename, 
                  mimeType, 
                  destinoSubidaEfectivo, 
                  originalDate, 
                  (prog) => {
                      let filePct = 0;
                      let fileLoaded = 0;
                      let fileTot = currentFileExpectedSize;
                      let statusText = 'Subiendo...';

                      if (typeof prog === 'number') {
                          filePct = prog;
                          fileLoaded = Math.round((prog / 100) * (fileTot || 1));
                      } else if (prog && typeof prog === 'object') {
                          filePct = prog.percent || 0;
                          fileLoaded = prog.loadedBytes || 0;
                          fileTot = prog.totalBytes || fileTot;
                          if (prog.status === 'processing') {
                              statusText = 'Procesando en servidor...';
                          } else if (prog.currentChunk && prog.totalChunks) {
                              statusText = `Subiendo parte ${prog.currentChunk} de ${prog.totalChunks}...`;
                          }
                      }

                      const totalLoaded = previousCompletedBytes + fileLoaded;
                      const overallPercent = totalBatchBytes > 0 
                          ? Math.min(100, Math.round((totalLoaded / totalBatchBytes) * 100))
                          : filePct;

                      setUploadState(prev => ({
                          ...prev,
                          filePercent: filePct,
                          fileLoadedBytes: fileLoaded,
                          fileTotalBytes: fileTot,
                          totalLoadedBytes: totalLoaded,
                          overallPercent,
                          statusText
                      }));
                  }, 
                  (cancelFn) => { activeUploadCancelRef.current = cancelFn; }
              );
              activeUploadCancelRef.current = null;
              if (resp && resp.fallback_used) anyFallback = true;
              successCount++;
              previousCompletedBytes += currentFileExpectedSize;
              
              if (finalStatus === 'granted' && (successCount % Math.max(1, Math.floor(totalFiles/10)) === 0 || successCount === totalFiles)) {
                  await Notifications.scheduleNotificationAsync({
                      identifier: "upload-queue",
                      content: {
                          title: successCount === totalFiles ? "¡Subida completada!" : "Subiendo archivos...",
                          body: successCount === totalFiles ? `Se han subido ${successCount} archivos.` : `(${successCount} / ${totalFiles}) - Vault Ingestor`
                      },
                      trigger: null,
                  });
              }
          } catch(e) {
              activeUploadCancelRef.current = null;
              if (e.message && e.message.includes('cancel')) {
                  cancelled = true;
              } else if (e.message && e.message.includes('Conexión perdida')) {
                  Alert.alert("Error de conexión", e.message);
                  cancelled = true; // Stop remaining queue when connection is permanently lost
              } else {
                  Alert.alert("Error de subida", `Error al subir ${filename}: ${e.message}`);
              }
          }
      }
      
      activeUploadCancelRef.current = null;
      setIsCancellingUpload(false);
      setUploadState(initialUploadState);
      loadData();
      if (successCount > 0 && successCount < assets.length) {
          if (anyFallback) {
              Alert.alert("Carga parcial con advertencias", `Se subieron ${successCount} de ${assets.length} archivos, pero algunos se registraron con la fecha actual.`);
          } else {
              Alert.alert("Carga parcial", `Se subieron ${successCount} de ${assets.length} archivos correctamente.`);
          }
      } else if (successCount === assets.length && anyFallback) {
          Alert.alert("Carga con advertencias", "Todos los archivos se subieron, pero algunos no contenían fecha original y se registraron con la actual.");
      }
  };

  const handleShareUpload = async () => {
      if (!shareFiles || shareFiles.length === 0) return;

      // Tarea 42: encolar en la cola persistente y cerrar el modal. La copia
      // propia del archivo y el servicio nativo en segundo plano hacen que la
      // subida siga aunque se cierre la app, con reintentos si se corta la red.
      const files = shareFiles.map((asset) => {
          const mimeType = asset.mimeType || asset.type || 'application/octet-stream';
          let filename = asset.fileName || (asset.path ? asset.path.split('/').pop() : null) || `shared_${Date.now()}.bin`;
          if (!filename.includes('.') || filename.endsWith('.tmp') || filename.endsWith('.bin')) {
              const extMap = {
                  'image/jpeg': '.jpg',
                  'image/jpg': '.jpg',
                  'image/png': '.png',
                  'image/webp': '.webp',
                  'image/heic': '.heic',
                  'image/heif': '.heif',
                  'video/mp4': '.mp4',
                  'video/quicktime': '.mov',
                  'video/x-matroska': '.mkv',
                  'application/pdf': '.pdf'
              };
              let ext = extMap[mimeType.toLowerCase()];
              if (!ext) {
                  if (mimeType.toLowerCase().startsWith('image/')) {
                      ext = '.jpg';
                  } else if (mimeType.toLowerCase().startsWith('video/')) {
                      ext = '.mp4';
                  }
              }
              if (ext) {
                  const base = filename.replace(/\.(tmp|bin)$/i, '');
                  filename = base + ext;
              }
          }
          return {
              uri: asset.path || '',
              name: filename,
              mimeType,
              size: asset.fileSize || asset.size || 0,
              originalDate: asset.customDate || null,
              gpsLat: asset.gpsLat ?? null,
              gpsLon: asset.gpsLon ?? null,
          };
      });

      let resultado;
      try {
          resultado = await uploadQueue.enqueueSharedFiles(files, selectedShareFolder);
      } catch (e) {
          Alert.alert('Error', `No se pudo encolar la subida: ${e.message}`);
          return;
      }
      setShowShareModal(false);
      resetShareIntent();
      const encoladas = resultado && resultado.entries ? resultado.entries.length : files.length;
      const fallos = resultado && resultado.failures ? resultado.failures : [];
      if (fallos.length) {
          Alert.alert(
              'Subiendo en segundo plano',
              `Se encolaron ${encoladas} de ${files.length} archivos. No se pudieron copiar: ${fallos.map((f) => f.name).join(', ')}. El resto seguirá solo y te avisará al terminar.`
          );
      } else {
          Alert.alert(
              'Subiendo en segundo plano',
              files.length === 1
                  ? 'Puedes cerrar Vault: la subida seguirá sola y te avisará al terminar.'
                  : `Puedes cerrar Vault: las ${files.length} subidas seguirán solas y te avisará al terminar.`
          );
      }
  };

  const handleBotonMas = () => {
    if (uploadMenuVisible) {
      setUploadMenuVisible(false);
      setUploadTargetFolder(null);
      return;
    }
    const accion = accionBotonMas(tab, carpetaAbierta, selectedFolders.size);
    if (accion === 'crear') {
      setNewFolderModal(true);
    } else if (accion === 'subir') {
      const destino = (tab === 'carpetas' && !carpetaAbierta && selectedFolders.size === 1) ? [...selectedFolders][0] : (tab === 'recuerdos' ? currentFolder : (carpetaAbierta ? currentFolder : null));
      setUploadTargetFolder(destino);
      setUploadMenuVisible(true);
    }
  };

  const handlePickDocument = async () => {
    const result = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, multiple: true });
    if (result.canceled || !result.assets || result.assets.length === 0) {
      setUploadTargetFolder(null);
    } else {
      processUploads(result.assets);
    }
  };

  const loadGallery = async (loadMore = false) => {
    if (galleryLoading) return;
    if (loadMore && !galleryHasNextPage) return;

    setGalleryLoading(true);
    try {
      const options = {
        mediaType: [MediaLibrary.MediaType.photo, MediaLibrary.MediaType.video],
        first: 40,
        sortBy: [MediaLibrary.SortBy.creationTime],
      };
      if (loadMore && galleryEndCursor) {
        options.after = galleryEndCursor;
      }
      const result = await MediaLibrary.getAssetsAsync(options);
      
      setGalleryAssets(prev => loadMore ? [...prev, ...result.assets] : result.assets);
      setGalleryHasNextPage(result.hasNextPage);
      setGalleryEndCursor(result.endCursor);
    } catch (e) {
      console.log('Error loading gallery', e);
      Alert.alert('Error', 'No se pudieron cargar las fotos.');
    } finally {
      setGalleryLoading(false);
    }
  };

  const handlePickMedia = async () => {
    setUploadMenuVisible(false);
    const { status } = await MediaLibrary.requestPermissionsAsync();
    if (status !== 'granted') {
      Alert.alert('Permiso denegado', 'Se necesita acceso a tus fotos para poder subirlas.');
      return;
    }
    setGalleryAssets([]);
    setSelectedGalleryIds(new Set());
    setGalleryHasNextPage(true);
    setGalleryEndCursor(null);
    setGalleryVisible(true);
    loadGallery(false);
  };

  const handleConfirmGallerySelection = async () => {
    if (selectedGalleryIds.size === 0) {
      setGalleryVisible(false);
      return;
    }
    setGalleryVisible(false);
    
    // We need to fetch full info for each selected asset to get localUri/uri
    const assetsToUpload = [];
    for (const id of selectedGalleryIds) {
      const asset = galleryAssets.find(a => a.id === id);
      if (asset) {
        try {
          const assetInfo = await MediaLibrary.getAssetInfoAsync(asset);
          assetsToUpload.push({
            uri: assetInfo.localUri || assetInfo.uri,
            mimeType: assetInfo.mediaType === 'video' ? 'video/mp4' : 'image/jpeg',
            fileName: assetInfo.filename,
            width: assetInfo.width,
            height: assetInfo.height,
            duration: assetInfo.duration
          });
        } catch (e) {
          console.log('Error getting asset info', e);
        }
      }
    }
    
    if (assetsToUpload.length > 0) {
      processUploads(assetsToUpload);
    }
  };

  const toggleGalleryAsset = (id) => {
    setSelectedGalleryIds(prev => {
      const newSet = new Set(prev);
      if (newSet.has(id)) {
        newSet.delete(id);
      } else {
        newSet.add(id);
      }
      return newSet;
    });
  };

  const zoomScale = useRef(new Animated.Value(1)).current;
  const zoomTranslateX = useRef(new Animated.Value(0)).current;
  const zoomTranslateY = useRef(new Animated.Value(0)).current;
  const zoomStateRef = useRef({
    scale: 1,
    offsetX: 0,
    offsetY: 0,
    width: 0,
    height: 0,
    startScale: 1,
    startOffsetX: 0,
    startOffsetY: 0,
    startPinchDist: 0,
    grantTime: 0,
    lastTapTime: 0,
    isPinching: false,
    isPanning: false,
  });

  const resetPreviewZoom = () => {
    const z = zoomStateRef.current;
    z.scale = 1;
    z.offsetX = 0;
    z.offsetY = 0;
    z.startScale = 1;
    z.startOffsetX = 0;
    z.startOffsetY = 0;
    z.startPinchDist = 0;
    z.grantTime = 0;
    z.lastTapTime = 0;
    z.isPinching = false;
    z.isPanning = false;
    zoomScale.setValue(1);
    zoomTranslateX.setValue(0);
    zoomTranslateY.setValue(0);
  };

  const closePreview = () => {
    resetPreviewZoom();
    setPreviewItem(null);
  };

  const imagePanResponder = PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderTerminationRequest: () => false,
    onPanResponderGrant: (evt) => {
      const z = zoomStateRef.current;
      const touches = (evt && evt.nativeEvent && evt.nativeEvent.touches) || [];
      z.grantTime = Date.now();
      z.startOffsetX = z.offsetX;
      z.startOffsetY = z.offsetY;
      z.startScale = z.scale;
      z.isPinching = false;
      z.isPanning = false;
      if (touches.length >= 2) {
        z.startPinchDist = pinchDistance(touches);
        z.isPinching = true;
      } else {
        z.startPinchDist = 0;
      }
    },
    onPanResponderMove: (evt, gestureState) => {
      const z = zoomStateRef.current;
      const touches = (evt && evt.nativeEvent && evt.nativeEvent.touches) || [];

      if (touches.length >= 2) {
        const dist = pinchDistance(touches);
        z.isPinching = true;
        if (!z.startPinchDist || z.startPinchDist <= 0) {
          z.startPinchDist = dist;
          z.startScale = z.scale;
          return;
        }
        if (dist <= 0) {
          return;
        }
        const nextScale = clampScale((z.startScale * dist) / z.startPinchDist);
        const clamped = clampOffset(
          { x: z.offsetX, y: z.offsetY },
          nextScale,
          z.width,
          z.height
        );
        z.scale = nextScale;
        z.offsetX = clamped.x;
        z.offsetY = clamped.y;
        zoomScale.setValue(nextScale);
        zoomTranslateX.setValue(clamped.x);
        zoomTranslateY.setValue(clamped.y);
        return;
      }

      const isSingleTouch =
        touches.length === 1 ||
        (touches.length === 0 && gestureState.numberActiveTouches === 1);
      if (!z.isPinching && isSingleTouch && isZoomed(z.scale)) {
        if (Math.abs(gestureState.dx) >= 10 || Math.abs(gestureState.dy) >= 10) {
          z.isPanning = true;
        }
        const clamped = clampOffset(
          {
            x: z.startOffsetX + gestureState.dx,
            y: z.startOffsetY + gestureState.dy,
          },
          z.scale,
          z.width,
          z.height
        );
        z.offsetX = clamped.x;
        z.offsetY = clamped.y;
        zoomTranslateX.setValue(clamped.x);
        zoomTranslateY.setValue(clamped.y);
      }
    },
    onPanResponderRelease: (_evt, gestureState) => {
      const z = zoomStateRef.current;
      const now = Date.now();
      const duration = now - z.grantTime;
      const dx = gestureState.dx;
      const dy = gestureState.dy;

      if (z.isPinching || z.isPanning) {
        z.isPinching = false;
        z.isPanning = false;
        z.startPinchDist = 0;
        z.lastTapTime = 0;
        if (z.scale <= 1.01) {
          resetPreviewZoom();
        }
        return;
      }

      const isShortTap = duration < 250 && Math.abs(dx) < 10 && Math.abs(dy) < 10;
      if (isShortTap) {
        if (z.lastTapTime > 0 && now - z.lastTapTime < 300) {
          z.lastTapTime = 0;
          const nextScale = clampScale(nextDoubleTapScale(z.scale));
          const resetToOne = nextScale <= 1.01;
          const finalScale = resetToOne ? 1 : nextScale;
          const nextOffset = resetToOne
            ? { x: 0, y: 0 }
            : clampOffset({ x: z.offsetX, y: z.offsetY }, finalScale, z.width, z.height);
          z.scale = finalScale;
          z.offsetX = nextOffset.x;
          z.offsetY = nextOffset.y;
          Animated.parallel([
            Animated.spring(zoomScale, {
              toValue: finalScale,
              useNativeDriver: true,
            }),
            Animated.spring(zoomTranslateX, {
              toValue: nextOffset.x,
              useNativeDriver: true,
            }),
            Animated.spring(zoomTranslateY, {
              toValue: nextOffset.y,
              useNativeDriver: true,
            }),
          ]).start();
        } else {
          z.lastTapTime = now;
        }
        return;
      }

      z.lastTapTime = 0;
      if (!isZoomed(z.scale)) {
        if (dx > 50) {
          handlePrev();
        } else if (dx < -50) {
          handleNext();
        }
      }
    },
    onPanResponderTerminate: () => {
      const z = zoomStateRef.current;
      z.isPinching = false;
      z.isPanning = false;
      z.startPinchDist = 0;
      z.lastTapTime = 0;
      if (z.scale <= 1.01) {
        resetPreviewZoom();
      }
    },
  });

  const openPreview = async (item) => {
    resetPreviewZoom();
    setPreviewItem(item);
    setPreviewSrc(null);
    setPreviewLoading(true);
    setPreviewError(null);
    setShowInfo(false);
    try {
        const src = await api.getMediaUrl(item);
        setPreviewSrc(src);
    } catch (e) {
        setPreviewError("No se pudo abrir el archivo. Comprueba la conexión e inténtalo de nuevo.");
    }
  };

  const handleSavePreview = async () => {
    if (!previewItem || !previewSrc || previewActionBusy) return;
    const item = previewItem;
    const src = previewSrc;
    const ext = item.name.split('.').pop().toLowerCase();
    const supported = ['jpg','jpeg','png','gif','webp','mp4','mov','m4v','avi','mkv','webm'];
    if (!supported.includes(ext)) {
        Alert.alert('Formato no compatible', 'Este formato no se puede guardar en la galería. Usa Compartir para guardarlo en otro sitio.');
        return;
    }
    setPreviewActionBusy(true);
    try {
        const permission = await MediaLibrary.requestPermissionsAsync();
        if (permission.status !== 'granted') {
            Alert.alert('Permiso denegado', 'Se necesita acceso a tus fotos para poder descargar.');
            return;
        }
        const fileUri = FileSystem.cacheDirectory + item.name;
        const downloadRes = await FileSystem.downloadAsync(src.uri, fileUri, { headers: src.headers });
        await MediaLibrary.saveToLibraryAsync(downloadRes.uri);
        Alert.alert('Guardado', 'Archivo guardado en tu galería.');
    } catch (e) {
        Alert.alert('Error al guardar', e.message);
    } finally {
        setPreviewActionBusy(false);
    }
  };

  const handleSharePreview = async () => {
    if (!previewItem || !previewSrc || previewActionBusy) return;
    const item = previewItem;
    const src = previewSrc;
    setPreviewActionBusy(true);
    try {
        const fileUri = FileSystem.cacheDirectory + item.name;
        const downloadRes = await FileSystem.downloadAsync(src.uri, fileUri, { headers: src.headers });
        await Sharing.shareAsync(downloadRes.uri);
    } catch (e) {
        Alert.alert('No se pudo compartir', 'Comprueba la conexión e inténtalo de nuevo.');
    } finally {
        setPreviewActionBusy(false);
    }
  };

  const handleNext = () => {
      if (!previewItem) return;
      const flat = getProcessedItems().flatMap(r => r.type === 'row' ? r.items : []).filter(i => !i.isFolder);
      const idx = flat.findIndex(i => i.id === previewItem.id);
      if (idx !== -1 && idx < flat.length - 1) {
          openPreview(flat[idx + 1]);
      }
  };

  const handlePrev = () => {
      if (!previewItem) return;
      const flat = getProcessedItems().flatMap(r => r.type === 'row' ? r.items : []).filter(i => !i.isFolder);
      const idx = flat.findIndex(i => i.id === previewItem.id);
      if (idx > 0) {
          openPreview(flat[idx - 1]);
      }
  };

  const loadFileInfo = async () => {
      setShowInfo(true);
      setInfoLoading(true);
      try {
          const info = await api.fetchItemInfo(previewItem.id);
          setFileInfo(info);
          setGpsLatInput(info.gps ? String(info.gps.lat) : '');
          setGpsLonInput(info.gps ? String(info.gps.lon) : '');
      } catch (e) {
          Alert.alert('Sin información', 'No se pudo cargar la información del archivo. Comprueba la conexión.');
      } finally {
          setInfoLoading(false);
      }
  };

  const panResponder = React.useRef(
      PanResponder.create({
          onStartShouldSetPanResponder: () => false,
          onMoveShouldSetPanResponder: (evt, gestureState) => {
              return Math.abs(gestureState.dx) > 20;
          },
          onPanResponderRelease: (evt, gestureState) => {
              if (gestureState.dx > 50) {
                  handlePrev();
              } else if (gestureState.dx < -50) {
                  handleNext();
              }
          }
      })
  ).current;

  const openInviteConfig = async () => {
      setInviteConfigModal(true);
      setDrawerOpen(false);
      try {
          const list = await api.listUsers();
          const uniqueUsers = (Array.isArray(list) ? list : [])
              .filter((u) => u && u.role !== 'admin' && u.user_id)
              .map((u) => ({
                  user_id: u.user_id,
                  name: u.name,
                  private_folder: u.private_folder,
              }));
          setInviteUsers(uniqueUsers);
      } catch (e) {
          setInviteUsers([]);
      }
  };

  const handleCreateInvite = async () => {
      if (creatingInvite) return;
      const name = inviteName.trim();
      if (!inviteUserId && !name) {
          Alert.alert('Nombre', 'Pon el nombre de la persona invitada.');
          return;
      }
      try {
          setCreatingInvite(true);
          const data = await api.createInvite(selectedInviteFolders, {
              name: name || undefined,
              userId: inviteUserId || undefined,
          });
          setInviteData(data);
          setInviteModal(true);
          setInviteConfigModal(false);
          setDrawerOpen(false);
      } catch (e) {
          Alert.alert('No se pudo crear la invitación', 'Comprueba la conexión e inténtalo de nuevo.');
      } finally {
          setCreatingInvite(false);
      }
  };

  const toggleInviteFolder = (folder) => {
      if (selectedInviteFolders.includes(folder)) {
          setSelectedInviteFolders(selectedInviteFolders.filter(f => f !== folder));
      } else {
          setSelectedInviteFolders([...selectedInviteFolders, folder]);
      }
  };

  const renderRow = ({ item: row }) => {
      if (row.type === 'type_marker') {
          return (
              <View style={styles.typeMarkerContainer}>
                  <Text style={styles.typeMarkerText}>{row.label}</Text>
                  <View style={styles.typeMarkerLine} />
              </View>
          );
      }
      
      const isTimeline = currentFolder === 'root' || esTimelineUnificado(currentFolder, privateFolder, role);
      const availableWidth = isTimeline ? width - 4 - 60 : width - 4;
      const rowItemWidth = Math.floor(availableWidth / COLUMN_COUNT) - 4;
      
      return (
          <View style={[styles.rowContainer, isTimeline && { marginLeft: 10 }, { height: rowItemWidth + 4 }]}>
              {isTimeline && (
                  <View style={styles.sideMarkerContainer}>
                      {row.sideMarker ? (
                          <View style={styles.sideMarkerContent}>
                              <View style={styles.sideMarkerDot} />
                              <Text style={styles.sideMarkerText}>{row.sideMarker}</Text>
                              <View style={styles.sideMarkerLine} />
                          </View>
                      ) : (
                          <View style={styles.sideMarkerLine} />
                      )}
                  </View>
              )}
              <View style={styles.rowItemsContainer}>
                  {row.items.map((item, index) => {
                      if (item.isFolder) {
                          const folderItems = items.filter(i => i.context === item.name).sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || '')).slice(0, 4);
                          return (
                              <TouchableOpacity 
                                  key={item.id} 
                                  style={[styles.folderCard, { width: rowItemWidth, height: rowItemWidth, padding: 0, overflow: 'hidden' }]}
                                  onPress={() => setCurrentFolder(item.name)}
                              >
                                  {folderItems.length > 0 ? (
                                      <View style={{ flex: 1, flexDirection: 'row', flexWrap: 'wrap' }}>
                                          {[...Array(4)].map((_, i) => {
                                              const fi = folderItems[i];
                                              return (
                                                  <View key={i} style={{ width: '50%', height: '50%', padding: 1, backgroundColor: '#004d2b' }}>
                                                      {fi ? <Thumbnail item={fi} customWidth="100%" onPress={() => setCurrentFolder(item.name)} /> : null}
                                                  </View>
                                              );
                                          })}
                                      </View>
                                  ) : (
                                      <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center' }}>
                                          <MaterialCommunityIcons name="folder-multiple" size={32} color="#d4af37" />
                                      </View>
                                  )}
                                  <View style={{ position: 'absolute', bottom: 0, width: '100%', backgroundColor: 'rgba(15, 23, 42, 0.8)', paddingVertical: 2, alignItems: 'center' }}>
                                      <Text style={[styles.folderCardTitle, { marginTop: 0 }]} numberOfLines={1}>{item.name}</Text>
                                      <Text style={styles.folderCardSub}>
                                          {item.date_range?.newest ? item.date_range.newest.split('T')[0] : ''}
                                      </Text>
                                  </View>
                              </TouchableOpacity>
                          );
                      } else {
                          const isSelected = selectedItems.has(item.id);
                          return (
                              <Thumbnail 
                                  key={item.id}
                                  item={item} 
                                  onPress={() => {
                                      if (selectionMode) {
                                          const newSet = new Set(selectedItems);
                                          if (newSet.has(item.id)) newSet.delete(item.id);
                                          else newSet.add(item.id);
                                          setSelectedItems(newSet);
                                          if (newSet.size === 0) setSelectionMode(false);
                                      } else {
                                          openPreview(item);
                                      }
                                  }} 
                                  onLongPress={() => {
                                      if (!selectionMode) {
                                          setSelectionMode(true);
                                          const newSet = new Set();
                                          newSet.add(item.id);
                                          setSelectedItems(newSet);
                                      }
                                  }}
                                  customWidth={rowItemWidth}
                                  showContextTag={!compressedMode && typeof item.context === 'string' && item.context !== 'root' && item.context !== privateFolder && !item.context.startsWith('privado_')}
                                  selectionMode={selectionMode}
                                  isSelected={isSelected}
                              />
                          );
                      }
                  })}
              </View>
          </View>
      );
  };

  const getProcessedItems = () => {
      const unificado = esTimelineUnificado(currentFolder, privateFolder, role);
      const esTimeline = currentFolder === 'root' || unificado;
      let filtered = items.filter(i => {
          if (esTimeline) {
              if (compressedMode) {
                  if (i.context !== (unificado ? privateFolder : 'root')) return false;
              }
              if (selectedYear !== 'All') {
                  if (!i.timestamp.startsWith(selectedYear)) return false;
              }
              return true;
          }
          return i.context === currentFolder;
      });

      if (esTimeline && compressedMode) {
          Object.keys(foldersMeta).forEach(fName => {
              if (unificado && (fName === privateFolder || fName === 'root')) return;
              const meta = foldersMeta[fName];
              if (meta && meta.date_range && meta.date_range.newest) {
                  if (selectedYear === 'All' || meta.date_range.newest.startsWith(selectedYear)) {
                      filtered.push({
                          id: `folder-${fName}`,
                          isFolder: true,
                          name: fName,
                          timestamp: meta.date_range.newest,
                          date_range: meta.date_range
                      });
                  }
              }
          });
      }

      if (sortMode === 'time' || esTimeline) {
          filtered.sort((a, b) => (b.timestamp || '').localeCompare(a.timestamp || ''));
      } else if (sortMode === 'type') {
          filtered.sort((a, b) => {
              const extA = (a.name || '').split('.').pop().toLowerCase();
              const extB = (b.name || '').split('.').pop().toLowerCase();
              return extA.localeCompare(extB);
          });
      }
      
      let rows = [];
      let currentGroup = null;
      let currentRow = [];
      let pendingMarker = null;

      filtered.forEach((item) => {
          let itemGroup = null;
          
          if (esTimeline) {
             const dateStr = item.timestamp || '';
             itemGroup = dateStr.substring(0, 7); 
          } else if (sortMode === 'type') {
             itemGroup = (item.name || '').split('.').pop().toLowerCase() || 'otros';
          }

          if (itemGroup !== null && itemGroup !== currentGroup) {
              if (currentRow.length > 0) {
                  rows.push({ type: 'row', id: `row-${rows.length}`, items: currentRow, sideMarker: pendingMarker });
                  currentRow = [];
                  pendingMarker = null;
              }
              
              if (esTimeline) {
                  const [y, m] = itemGroup.split('-');
                  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
                  pendingMarker = `${monthNames[parseInt(m, 10)-1] || ''}\n${y}`;
              } else {
                  rows.push({ type: 'type_marker', id: `marker-${rows.length}`, label: itemGroup.toUpperCase() });
              }
              currentGroup = itemGroup;
          }

          currentRow.push(item);
          if (currentRow.length === COLUMN_COUNT) {
              rows.push({ type: 'row', id: `row-${rows.length}`, items: currentRow, sideMarker: pendingMarker });
              currentRow = [];
              pendingMarker = null;
          }
      });
      
      if (currentRow.length > 0) {
          rows.push({ type: 'row', id: `row-${rows.length}`, items: currentRow, sideMarker: pendingMarker });
      }

      return rows;
  };

  if (loading && !connected) {
    return (
      <View style={[styles.container, { paddingTop: insets.top, paddingBottom: insets.bottom, justifyContent: 'center', alignItems: 'center' }]}>
        <StatusBar barStyle="light-content" translucent backgroundColor="transparent" />
        <ActivityIndicator size="large" color="#d4af37" />
      </View>
    );
  }

  if (!connected) {
      // (Scan & Login UI... omitted largely unchanged but simplified for space)
      if (showScanner) {
        return (
          <View style={[styles.container, { paddingTop: insets.top, paddingBottom: insets.bottom }]}>
            <StatusBar barStyle="light-content" translucent backgroundColor="transparent" />
            <CameraView 
              style={StyleSheet.absoluteFillObject}
              facing="back"
              onBarcodeScanned={scanned ? undefined : handleBarcodeScanned}
              barcodeScannerSettings={{ barcodeTypes: ["qr"] }}
            />
            <View style={styles.scannerOverlay}>
               <View style={styles.scannerBox} />
               <TouchableOpacity style={[styles.buttonCancelScanner, { bottom: Math.max(insets.bottom, 20) + 20 }]} onPress={() => setShowScanner(false)}>
                 <Text style={styles.buttonText}>Cancelar escaneo</Text>
               </TouchableOpacity>
            </View>
          </View>
        );
      }
  
      return (
        <View style={[styles.container, { paddingTop: insets.top, paddingBottom: insets.bottom }]}>
          <StatusBar barStyle="light-content" translucent backgroundColor="transparent" />
          <View style={styles.content}>
            <Text style={styles.title}>Vincular Vault</Text>
            <Text style={styles.subtitle}>Escanea un QR para entrar.</Text>
            {pendingInvite ? (
              <View style={{ width: '100%', alignItems: 'center', marginBottom: 16 }}>
                <Text style={[styles.subtitle, { textAlign: 'center', marginBottom: 12 }]}>
                  Te han invitado a una galería.
                </Text>
                <TouchableOpacity
                  style={[styles.button, connectingInvite && styles.buttonDisabled]}
                  onPress={handleConnectInvite}
                  disabled={connectingInvite}
                >
                  <Text style={styles.buttonText}>{connectingInvite ? 'Conectando…' : 'Conectar'}</Text>
                </TouchableOpacity>
              </View>
            ) : null}
            
            <TouchableOpacity style={styles.buttonScan} onPress={openScanner}>
              <Text style={styles.buttonText}>📷 Escanear QR</Text>
            </TouchableOpacity>
  
            <View style={styles.divider}><Text style={styles.dividerText}>O MANUALMENTE</Text></View>
  
            <TextInput style={styles.input} placeholder="URL del servidor" placeholderTextColor="#64748b" value={url} onChangeText={setUrl} autoCapitalize="none"/>
            <TextInput style={styles.inputPin} placeholder="PIN" placeholderTextColor="#d4af37" value={pin} onChangeText={setPin} keyboardType="numeric" maxLength={6}/>
            
            {error ? <Text style={styles.errorText}>{error}</Text> : null}
  
            <TouchableOpacity style={[styles.button, (!url || !pin || linking) && styles.buttonDisabled]} onPress={handleLink} disabled={!url || !pin || linking}>
              {linking ? <ActivityIndicator size="small" color="#fff" /> : <Text style={styles.buttonText}>Vincular</Text>}
            </TouchableOpacity>
          </View>
        </View>
      );
  }

  return (
    <View style={[styles.container, { paddingBottom: insets.bottom + 84 }]}>
      <StatusBar barStyle="light-content" translucent backgroundColor="transparent" />       
      {/* Header */}
      {selectionMode ? (
        <>
          <View style={[styles.header, { backgroundColor: '#004d2b', paddingTop: Math.max(insets.top, 16) + 10 }]}>
              <View style={{flex: 1, flexDirection: 'row', alignItems: 'center'}}>
                  <TouchableOpacity disabled={deleting || downloading} onPress={() => { setSelectionMode(false); setSelectedItems(new Set()); }} style={{marginRight:15, opacity: (deleting || downloading) ? 0.4 : 1}}>
                      <MaterialCommunityIcons name="close" size={28} color="#94a3b8" />
                  </TouchableOpacity>
                  {deleting ? (<View style={{flexDirection:'row', alignItems:'center'}}><ActivityIndicator size="small" color="#ef4444" style={{marginRight:8}} /><Text style={styles.headerTitle}>Eliminando… {deleteProgress.done}/{deleteProgress.total}</Text></View>) : downloading ? (<View style={{flexDirection:'row', alignItems:'center'}}><ActivityIndicator size="small" color="#d4af37" style={{marginRight:8}} /><Text style={styles.headerTitle}>Descargando… {downloadProgress.done}/{downloadProgress.total}</Text></View>) : (<Text style={styles.headerTitle}>{selectedItems.size} seleccionados</Text>)}
              </View>
              <View style={{flexDirection: 'row', alignItems:'center'}}>
                  <TouchableOpacity disabled={deleting || downloading} onPress={handleBulkDownload} style={{alignItems: 'center', marginRight: 20, opacity: (deleting || downloading) ? 0.4 : 1}} accessibilityLabel="Descargar seleccionados">
                      <MaterialCommunityIcons name="download" size={24} color="#d4af37" />
                      <Text style={{color: '#d4af37', fontSize: 11, marginTop: 2}}>Descargar</Text>
                  </TouchableOpacity>
                  <TouchableOpacity
                    onPress={() => abrirMover(Array.from(selectedItems))}
                    disabled={deleting || downloading || moving}
                    accessibilityLabel="Mover seleccionados"
                    style={{
                      alignItems: 'center',
                      marginRight: 20,
                      opacity: deleting || downloading || moving ? 0.5 : 1,
                    }}
                  >
                    <MaterialCommunityIcons name="folder-move-outline" size={24} color="#d4af37" />
                    <Text style={{ fontSize: 11, color: '#d4af37', marginTop: 2 }}>Mover</Text>
                  </TouchableOpacity>
                  <TouchableOpacity disabled={deleting || downloading} onPress={handleBulkDelete} style={{alignItems: 'center', opacity: (deleting || downloading) ? 0.4 : 1}} accessibilityLabel="Eliminar seleccionados">
                      <MaterialCommunityIcons name="trash-can-outline" size={24} color="#ef4444" />
                      <Text style={{color: '#ef4444', fontSize: 11, marginTop: 2}}>Eliminar</Text>
                  </TouchableOpacity>
              </View>
          </View>
          <View style={{flexDirection: 'row', backgroundColor: '#004d2b', paddingHorizontal: 16, paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: '#0a5c36', alignItems: 'center'}}>
              <TouchableOpacity disabled={deleting || downloading} onPress={selectAllVisible} style={{marginRight: 20, opacity: (deleting || downloading) ? 0.4 : 1}} accessibilityRole="button" accessibilityLabel="Seleccionar todo lo visible">
                  <Text style={{color: '#94a3b8', fontWeight: 'bold', fontSize: 13}}>Todo</Text>
              </TouchableOpacity>
              <TouchableOpacity disabled={deleting || downloading} onPress={selectNone} style={{opacity: (deleting || downloading) ? 0.4 : 1}} accessibilityRole="button" accessibilityLabel="Deseleccionar todo lo visible">
                  <Text style={{color: '#94a3b8', fontWeight: 'bold', fontSize: 13}}>Ninguno</Text>
              </TouchableOpacity>
          </View>
        </>
      ) : (
        <View style={[styles.header, { paddingTop: Math.max(insets.top, 16) + 10 }]}>
            <View style={{flexDirection: 'row', alignItems: 'center'}}>
                {(view !== 'gallery' || (tab === 'carpetas' && carpetaAbierta)) && (
                    <TouchableOpacity onPress={() => { if (tab === 'carpetas' && carpetaAbierta) setCarpetaAbierta(false); else setView('gallery'); }} style={{marginRight:15}}>
                        <MaterialCommunityIcons name="arrow-left" size={28} color="#d4af37" />
                    </TouchableOpacity>
                )}
                <Text style={styles.headerTitle}>{tab === 'familia' ? 'Ajustes' : tab === 'carpetas' ? 'Carpetas' : tab === 'recuerdos' ? 'Imágenes' : 'Inicio'}</Text>
            </View>
            <View style={{flexDirection: 'row', alignItems:'center'}}>
                <TouchableOpacity onPress={() => loadData(true)} disabled={loading} style={{marginRight: 20}}>
                    {loading ? <ActivityIndicator size="small" color="#d4af37"/> : <MaterialCommunityIcons name="refresh" size={28} color="#d4af37" />}
                </TouchableOpacity>
            </View>
        </View>
      )}

      {avisoConexion ? (
        <View style={styles.avisoConexion}>
          <Text style={styles.avisoConexionTexto}>{avisoConexion}</Text>
          <TouchableOpacity 
            style={[styles.avisoConexionBoton, loading && { opacity: 0.6 }]} 
            onPress={() => loadData(true)} 
            disabled={loading}
          >
            <Text style={styles.avisoConexionBotonTexto}>Reintentar</Text>
          </TouchableOpacity>
        </View>
      ) : null}

      {/* Folder Selector & Management */}
      {view === 'gallery' && (
        <View style={styles.folderSelectorContainer}>
            {tab === 'carpetas' && carpetaAbierta && (<View style={styles.folderSelector}>
                <FlatList 
                    horizontal
                    showsHorizontalScrollIndicator={false}
                    style={{ flex: 1 }}
                    data={carpetasSelector(items, privateFolder, role)}
                    keyExtractor={(f) => f}
                    renderItem={({ item: f }) => (
                        <TouchableOpacity
                            style={[styles.folderChip, currentFolder === f && styles.folderChipActive]}
                            onPress={() => setCurrentFolder(f)}
                        >
                            <MaterialCommunityIcons
                                name={
                                    f === 'root'
                                        ? 'calendar-clock'
                                        : f === privateFolder
                                        ? 'lock-outline'
                                        : 'folder-outline'
                                }
                                size={16}
                                color={currentFolder === f ? '#fff' : '#94a3b8'}
                                style={{ marginRight: 6 }}
                            />
                            <Text style={[styles.folderChipText, currentFolder === f && styles.folderChipTextActive]}>
                                {f === 'root' ? 'Timeline' : f === privateFolder ? 'Mi timeline' : f}
                            </Text>
                        </TouchableOpacity>
                    )}
                />
                <TouchableOpacity style={styles.addFolderBtn} onPress={() => setNewFolderModal(true)}>
                    <MaterialCommunityIcons name="plus" size={24} color="#fff" />
                </TouchableOpacity>
            </View>)}

            {/* Timeline Filters (Year/Month) */}
            {tab === 'recuerdos' && (currentFolder === 'root' || esTimelineUnificado(currentFolder, privateFolder, role)) && (
                <View style={[styles.filterBar, { justifyContent: 'space-between' }]}>
                    <View style={{ flexDirection: 'row', alignItems: 'center', flex: 1 }}>
                        <Text style={styles.filterLabel}>Año:</Text>
                        <FlatList 
                            horizontal
                            showsHorizontalScrollIndicator={false}
                            data={['All', ...new Set(items.filter(i => compressedMode ? i.context === 'root' : true).map(i => (i.timestamp || '').split('-')[0]).filter(y => y))]}
                            keyExtractor={y => y}
                            renderItem={({item: y}) => (
                               <TouchableOpacity onPress={() => setSelectedYear(y)} style={selectedYear === y ? styles.filterOptActive : styles.filterOpt}>
                                   <Text style={selectedYear === y ? styles.filterOptTextActive : styles.filterOptText}>{y}</Text>
                               </TouchableOpacity>
                            )}
                        />
                    </View>
                    <View style={{ flexDirection: 'row', alignItems: 'center', marginLeft: 10, backgroundColor: '#002e1a', borderColor: '#0a5c36', borderWidth: 1, borderRadius: 12, paddingHorizontal: 10, paddingVertical: 4 }}>
                        <MaterialCommunityIcons name={compressedMode ? 'folder-multiple' : 'timeline-clock-outline'} color="#d4af37" size={22} />
                        <View style={{ marginLeft: 8, marginRight: 4 }}>
                            <Text style={{ color: '#fff', fontWeight: 'bold', fontSize: 12 }}>Agrupar carpetas</Text>
                            <Text style={{ color: '#a7c4b5', fontSize: 10 }}>{compressedMode ? 'Agrupado' : 'Todo junto'}</Text>
                        </View>
                        <Switch
                            trackColor={{ false: "#0a5c36", true: "#d4af37" }}
                            thumbColor={"#f8fafc"}
                            onValueChange={setCompressedMode}
                            value={compressedMode}
                            accessibilityLabel="Agrupar por carpetas"
                        />
                    </View>
                </View>
            )}

            {/* Folder Actions (Delete & Sort) */}
            {tab === 'carpetas' && carpetaAbierta && currentFolder !== 'root' && (
                <View style={styles.folderActions}>
                    <View style={{flexDirection: 'row', alignItems: 'center', zIndex: 50}}>
                        <Text style={styles.folderPathText}>{currentFolder === privateFolder ? 'Mi timeline' : currentFolder}</Text>
                        <TouchableOpacity style={styles.sortMenuBtn} onPress={() => setShowSortMenu(!showSortMenu)}>
                            <MaterialCommunityIcons name="sort" size={16} color="#94a3b8" />
                            <Text style={styles.sortMenuBtnText}> Ordenar</Text>
                        </TouchableOpacity>
                        
                        {showSortMenu && (
                            <View style={styles.sortMenuDropdown}>
                                <TouchableOpacity style={styles.sortMenuItem} onPress={() => { setSortMode('time'); setShowSortMenu(false); }}>
                                    <MaterialCommunityIcons name={sortMode === 'time' ? 'check' : 'blank'} size={16} color="#d4af37" style={{marginRight: 5}}/>
                                    <Text style={[styles.sortMenuItemText, sortMode === 'time' && {color: '#d4af37'}]}>Por fecha</Text>
                                </TouchableOpacity>
                                <TouchableOpacity style={styles.sortMenuItem} onPress={() => { setSortMode('type'); setShowSortMenu(false); }}>
                                    <MaterialCommunityIcons name={sortMode === 'type' ? 'check' : 'blank'} size={16} color="#d4af37" style={{marginRight: 5}}/>
                                    <Text style={[styles.sortMenuItemText, sortMode === 'type' && {color: '#d4af37'}]}>Por tipo</Text>
                                </TouchableOpacity>
                            </View>
                        )}
                    </View>
                    
                    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 8, flexWrap: 'wrap' }}>
                        <TouchableOpacity 
                            onPress={() => {
                                setMapChip(chipMapaCarpeta(currentFolder, privateFolder));
                                solicitarAjusteMapa();
                                setTab('inicio');
                                setView('map');
                                setUploadMenuVisible(false);
                            }} 
                            accessibilityLabel="Mapa de carpeta actual"
                            style={{ backgroundColor: '#0a5c36', paddingHorizontal: 10, paddingVertical: 6, borderRadius: 8, borderWidth: 1, borderColor: '#d4af37' }}
                        >
                            <Text style={{ color: '#f8fafc', fontSize: 12, fontWeight: 'bold' }}>Mapa</Text>
                        </TouchableOpacity>
                        {role === 'admin' && currentFolder !== privateFolder && (
                            <TouchableOpacity 
                                onPress={() => {
                                    setSelectedInviteFolders([currentFolder]);
                                    openInviteConfig();
                                }} 
                                accessibilityLabel="Compartir carpeta actual"
                                style={{ backgroundColor: '#d4af37', paddingHorizontal: 10, paddingVertical: 6, borderRadius: 8 }}
                            >
                                <Text style={{ color: '#002e1a', fontSize: 12, fontWeight: 'bold' }}>Compartir</Text>
                            </TouchableOpacity>
                        )}
                    </View>
                    {role === 'admin' && (
                        <TouchableOpacity onPress={handleDeleteFolder} disabled={deletingFolder} style={[styles.deleteFolderBtn, deletingFolder && { opacity: 0.4 }]}>
                            <MaterialCommunityIcons name="trash-can-outline" size={18} color="#ef4444" />
                            <Text style={styles.deleteFolderText}>{deletingFolder ? ' Eliminando…' : ' Eliminar'}</Text>
                        </TouchableOpacity>
                    )}
                </View>
            )}
        </View>
      )}


      {/* Main View */}
      {view === 'gallery' && tab === 'carpetas' && !carpetaAbierta ? (
        <View style={{ flex: 1 }}>
          {selectedFolders.size > 0 && (
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 16, padding: 12, backgroundColor: '#004d2b' }}>
              <Text style={{ color: '#fff', fontWeight: 'bold', flex: 1 }}>{selectedFolders.size} seleccionadas</Text>
              <TouchableOpacity onPress={descargarCarpetas} accessibilityLabel="Descargar carpetas"><Text style={{ color: '#d4af37', fontWeight: 'bold' }}>Descargar</Text></TouchableOpacity>
              <TouchableOpacity onPress={eliminarCarpetas} accessibilityLabel="Eliminar carpetas"><Text style={{ color: '#ef4444', fontWeight: 'bold' }}>Eliminar</Text></TouchableOpacity>
              <TouchableOpacity onPress={() => setSelectedFolders(new Set())}><Text style={{ color: '#94a3b8', fontWeight: 'bold' }}>Cancelar</Text></TouchableOpacity>
            </View>
          )}
          <FlatList
            data={listaCarpetas(items, foldersMeta, privateFolder, role)}
            keyExtractor={(f) => f.name}
            contentContainerStyle={{ padding: 12, gap: 10 }}
            ListHeaderComponent={<TouchableOpacity style={styles.addFolderBtn} onPress={() => setNewFolderModal(true)} accessibilityLabel="Nueva carpeta"><MaterialCommunityIcons name="plus" size={24} color="#fff" /></TouchableOpacity>}
            renderItem={({ item: f }) => {
              const cover = items.find((i) => i.id === f.coverId);
              const sel = selectedFolders.has(f.name);
              return (
                <TouchableOpacity onLongPress={() => toggleCarpetaSeleccionada(f.name)} onPress={() => selectedFolders.size ? toggleCarpetaSeleccionada(f.name) : abrirCarpeta(f.name)} style={{ backgroundColor: '#004d2b', borderRadius: 12, padding: 12, borderWidth: sel ? 2 : 1, borderColor: sel ? '#d4af37' : '#0a5c36' }}>
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
                    {cover ? <Thumbnail item={cover} customWidth={56} onPress={() => abrirCarpeta(f.name)} /> : <MaterialCommunityIcons name={f.name === privateFolder ? 'lock-outline' : 'folder-outline'} size={40} color="#d4af37" />}
                    <View style={{ flex: 1 }}><Text style={{ color: '#fff', fontWeight: 'bold', fontSize: 16 }}>{f.label}</Text><Text style={{ color: '#a7c4b5' }}>{f.count} elementos</Text></View>
                    {sel && <MaterialCommunityIcons name="check-circle" size={24} color="#d4af37" />}
                  </View>
                  <View style={{ flexDirection: 'row', gap: 8, marginTop: 10 }}>
                    <TouchableOpacity onPress={() => abrirCarpeta(f.name)} style={{ flex: 1, alignItems: 'center', padding: 8, backgroundColor: '#0a5c36', borderRadius: 8 }}><Text style={{ color: '#fff', fontWeight: 'bold' }}>Abrir</Text></TouchableOpacity>
                    <TouchableOpacity onPress={() => irMapaCarpeta(f.name)} style={{ flex: 1, alignItems: 'center', padding: 8, backgroundColor: '#0a5c36', borderRadius: 8 }}><Text style={{ color: '#fff', fontWeight: 'bold' }}>Mapa</Text></TouchableOpacity>
                    {(role === 'admin' || (foldersMeta[f.name] && foldersMeta[f.name].owner_user_id === myUserId)) && f.name !== 'root' && f.name !== privateFolder && <TouchableOpacity onPress={() => compartirCarpeta(f.name)} style={{ flex: 1, alignItems: 'center', padding: 8, backgroundColor: '#d4af37', borderRadius: 8 }}><Text style={{ color: '#002e1a', fontWeight: 'bold' }}>Compartir</Text></TouchableOpacity>}
                  </View>
                </TouchableOpacity>
              );
            }}
          />
        </View>
      ) : view === 'gallery' ? (
        <View style={{ flex: 1 }}>

            <FlatList 
            data={getProcessedItems()}
            numColumns={1}
            keyExtractor={(item) => item.id}
            contentContainerStyle={[styles.gallery, { flexGrow: 1 }]}
            renderItem={renderRow}
            refreshControl={
              <RefreshControl
                refreshing={refreshing}
                onRefresh={onRefresh}
                colors={['#d4af37']}
                tintColor="#d4af37"
              />
            }
            ListEmptyComponent={
              <View style={styles.emptyStateContainer}>
                <MaterialCommunityIcons name="folder-open-outline" size={48} color="#475569" />
                <Text style={styles.emptyStateText}>No hay archivos en esta carpeta</Text>
                <View style={styles.emptyStateActions}>
                  <TouchableOpacity 
                    style={styles.emptyActionBtn} 
                    onPress={() => setUploadMenuVisible(true)}
                    accessibilityLabel="Subir archivos"
                  >
                    <MaterialCommunityIcons name="upload" size={18} color="#fff" style={{marginRight: 6}} />
                    <Text style={styles.emptyActionText}>Subir</Text>
                  </TouchableOpacity>
                  <TouchableOpacity 
                    style={styles.emptyActionBtnSecondary} 
                    onPress={() => setNewFolderModal(true)}
                    accessibilityLabel="Crear carpeta"
                  >
                    <MaterialCommunityIcons name="folder-plus-outline" size={18} color="#fff" style={{marginRight: 6}} />
                    <Text style={styles.emptyActionText}>Crear</Text>
                  </TouchableOpacity>
                </View>
              </View>
            }
            // OPTIMIZACIONES DE RENDIMIENTO
            windowSize={7} // Renders 3 screens above/below viewport
            maxToRenderPerBatch={10} // Controls how many items are rendered per batch
            updateCellsBatchingPeriod={50} // Time between batches in ms
            initialNumToRender={12} // Renders 4 rows immediately at start
            removeClippedSubviews={true} // Improves memory on Android by hiding off-screen views
            />

            {/* Static bottom progress bar */}
            {uploadState.active && (
                <View style={{ position: 'absolute', bottom: 0, left: 0, right: 0, backgroundColor: '#004d2b', padding: 14, paddingBottom: Math.max(insets.bottom, 14) + 14, borderTopLeftRadius: 12, borderTopRightRadius: 12, borderWidth: 1, borderColor: '#0a5c36', elevation: 8, shadowColor: '#000', shadowOffset: { width: 0, height: 2 }, shadowOpacity: 0.35, shadowRadius: 4, zIndex: 100 }}>
                    <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                        <Text style={{ color: '#fff', fontSize: 13, fontWeight: 'bold', flex: 1, marginRight: 8 }} numberOfLines={1} ellipsizeMode="middle">
                            {isCancellingUpload ? 'Cancelando...' : `Subiendo ${uploadState.currentFileName || 'archivo'} a ${destinoSubida(currentFolder, privateFolder)}`}
                        </Text>
                        <TouchableOpacity
                            onPress={() => {
                                Alert.alert(
                                    'Cancelar subida',
                                    '¿Seguro que quieres cancelar la subida de archivos pendientes?',
                                    [
                                        { text: 'No', style: 'cancel' },
                                        { text: 'Sí, cancelar', style: 'destructive', onPress: () => {
                                            setIsCancellingUpload(true);
                                            if (activeUploadCancelRef.current) {
                                                activeUploadCancelRef.current();
                                            } else {
                                                setIsCancellingUpload(false);
                                                setUploadState(initialUploadState);
                                            }
                                        }}
                                    ]
                                );
                            }}
                            style={{ backgroundColor: '#ef4444', borderRadius: 6, paddingHorizontal: 10, paddingVertical: 4 }}
                        >
                            <Text style={{ color: '#fff', fontSize: 11, fontWeight: 'bold' }}>✕ Cancelar</Text>
                        </TouchableOpacity>
                    </View>
                    
                    <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                        <Text style={{ color: '#94a3b8', fontSize: 11 }}>{uploadState.statusText || 'Subiendo...'}</Text>
                        <Text style={{ color: '#d4af37', fontSize: 13, fontWeight: 'bold' }}>
                            {progresoHumano(uploadState.overallPercent || uploadState.filePercent || 0, uploadState.current, uploadState.total)}
                        </Text>
                    </View>
                    
                    <View style={{ height: 6, backgroundColor: '#0a5c36', borderRadius: 3, overflow: 'hidden' }}>
                        <View style={{ width: `${Math.min(100, Math.max(0, uploadState.overallPercent || uploadState.filePercent || 0))}%`, height: '100%', backgroundColor: isCancellingUpload ? '#ef4444' : '#d4af37' }} />
                    </View>

                    <Text style={{ color: '#94a3b8', fontSize: 11, marginTop: 6 }}>
                        {formatBytes(uploadState.fileLoadedBytes)} de {formatBytes(uploadState.fileTotalBytes)} ({uploadState.filePercent}%)
                        {uploadState.total > 1 && uploadState.totalBatchBytes > 0 ? ` • Total: ${formatBytes(uploadState.totalLoadedBytes)} de ${formatBytes(uploadState.totalBatchBytes)}` : ''}
                    </Text>
                </View>
            )}

            {/* Cola persistente de compartidos (tarea 42) */}
            {queueEntries.length > 0 && !uploadState.active && (
                <View style={{ position: 'absolute', bottom: 0, left: 0, right: 0, backgroundColor: '#004d2b', padding: 14, paddingBottom: Math.max(insets.bottom, 14) + 14, borderTopLeftRadius: 12, borderTopRightRadius: 12, borderWidth: 1, borderColor: '#0a5c36', elevation: 8, zIndex: 100 }}>
                    {queueEntries.some((entry) => entry.status === 'failed') ? (
                        <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
                            <Text style={{ color: '#fca5a5', fontSize: 13, fontWeight: 'bold', flex: 1, marginRight: 8 }} numberOfLines={2}>
                                {queueEntries.filter((entry) => entry.status === 'failed').length} subida(s) sin completar, guardadas en Vault
                            </Text>
                            <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                                <TouchableOpacity
                                    onPress={() => uploadQueue.retryFailed()}
                                    style={{ backgroundColor: '#d4af37', borderRadius: 6, paddingHorizontal: 10, paddingVertical: 4 }}
                                >
                                    <Text style={{ color: '#fff', fontSize: 11, fontWeight: 'bold' }}>Reintentar</Text>
                                </TouchableOpacity>
                                <TouchableOpacity
                                    onPress={() => {
                                        Alert.alert(
                                            'Cancelar subidas',
                                            'Se descartarán las subidas sin completar y su copia encolada.',
                                            [
                                                { text: 'No', style: 'cancel' },
                                                { text: 'Sí, cancelar', style: 'destructive', onPress: () => uploadQueue.discardFailed() }
                                            ]
                                        );
                                    }}
                                    style={{ backgroundColor: '#ef4444', borderRadius: 6, paddingHorizontal: 10, paddingVertical: 4, marginLeft: 6 }}
                                >
                                    <Text style={{ color: '#fff', fontSize: 11, fontWeight: 'bold' }}>✕ Cancelar</Text>
                                </TouchableOpacity>
                            </View>
                        </View>
                    ) : (
                        <View>
                            <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                                {(() => { const actual = queueEntries.find((e) => e.status === 'uploading') || queueEntries[0]; const uri = miniaturaSubida(actual); return uri ? <Image source={{ uri }} style={{ width: 44, height: 44, borderRadius: 10, marginRight: 10 }} /> : null; })()}
                                <View style={{ flex: 1, marginRight: 8 }}>
                                    <Text style={{ color: '#fff', fontSize: 13, fontWeight: 'bold' }} numberOfLines={1} ellipsizeMode="middle">
                                        {(() => { const qp = uploadQueue.queueProgress(queueEntries, queueProgress); return `Subiendo en segundo plano · ${progresoHumano(qp.overallPercent, qp.currentIndex, qp.batchTotal)}: ${qp.currentName || ''}`; })()}
                                    </Text>
                                    <Text style={{ color: '#a7c4b5', fontSize: 11 }} numberOfLines={1}>
                                        {'Destino: ' + destinoSubida((queueEntries[0] || {}).folder, privateFolder)}
                                    </Text>
                                </View>
                                <TouchableOpacity
                                    onPress={() => {
                                        Alert.alert('Cancelar subida', 'Se cancelará la subida en curso y se borrará su copia encolada.', [
                                            { text: 'No', style: 'cancel' },
                                            { text: 'Sí, cancelar', style: 'destructive', onPress: () => uploadQueue.cancelCurrent() }
                                        ]);
                                    }}
                                    style={{ backgroundColor: '#ef4444', borderRadius: 6, paddingHorizontal: 10, paddingVertical: 4 }}
                                >
                                    <Text style={{ color: '#fff', fontSize: 11, fontWeight: 'bold' }}>✕ Cancelar</Text>
                                </TouchableOpacity>
                            </View>
                            {(() => { const qp = uploadQueue.queueProgress(queueEntries, queueProgress); return (<>
                            <View style={{ height: 6, backgroundColor: '#0a5c36', borderRadius: 3, overflow: 'hidden' }}>
                                <View style={{ width: `${qp.overallPercent}%`, height: '100%', backgroundColor: '#d4af37' }} />
                            </View>
                            <Text style={{ color: '#94a3b8', fontSize: 11, marginTop: 6 }}>
                                {qp.filePercent}% de este archivo{qp.batchTotal > 1 ? ` • ${qp.overallPercent}% del lote (${qp.batchDone} de ${qp.batchTotal} terminados)` : ''}{qp.totalBytes > 0 ? ` • ${formatBytes(qp.doneBytes)} de ${formatBytes(qp.totalBytes)}` : ''}
                            </Text>
                            </>); })()}
                            <Text style={{ color: '#94a3b8', fontSize: 11, marginTop: 6 }}>
                                Puedes cerrar la app; seguirá subiendo y te avisará al terminar.
                            </Text>
                        </View>
                    )}
                </View>
            )}
        </View>
      ) : view === 'map' ? (() => {
  if (!mapHtmlRef.current) {
    mapHtmlRef.current = { html: getMapHtml(ZOOM_TOP_PX, TILE_URL_TEMPLATE, MAX_ZOOM_MAPA) };
  }

  const filteredItems = filtrarItemsMapa(items || [], {
    chip: mapChip,
    privateFolder,
  });

  const gpsItems = filteredItems.filter(
    (it) =>
      it &&
      it.gps &&
      typeof it.gps.lat === 'number' &&
      Number.isFinite(it.gps.lat) &&
      typeof it.gps.lon === 'number' &&
      Number.isFinite(it.gps.lon)
  );

  const mapData = gpsItems.map((it) => ({
    id: it.id,
    lat: it.gps.lat,
    lon: it.gps.lon,
    thumb: mapThumbs[it.id] || '',
  }));

  const mapInjectedJs = `window.mapFitRequest=${mapFitRequest};window.mapData=${JSON.stringify(mapData).replace(/</g, '\\u003c')};if(typeof initMap==='function'){initMap();}true;`;

  const activeIds = placeIds !== null ? placeIds : zoneIds;
  const activeIdSet = activeIds !== null ? new Set(activeIds) : null;
  const filteredPanelItems = activeIdSet
    ? filteredItems.filter((it) => activeIdSet.has(it.id))
    : filteredItems;
  const panelItems = [...filteredPanelItems].sort((a, b) => {
    const ta = a && a.timestamp ? String(a.timestamp) : '';
    const tb = b && b.timestamp ? String(b.timestamp) : '';
    if (!ta && !tb) return 0;
    if (!ta) return 1;
    if (!tb) return -1;
    return tb.localeCompare(ta);
  });

  const resumen = resumenLugar(panelItems);
  const rangoFechas = formatRangoFechas(resumen.desde, resumen.hasta);
  const sheetHeight = alturaPanel(panelState, height);

  const dayGroups = panelState === 'expandido' ? agruparPorDia(panelItems) : [];

  const chips = chipsCarpetas(items || [], privateFolder, role);
  const cambiarChip = (chipId) => {
    setMapChip(chipId);
    setPlaceIds(null);
    setZoneIds(null);
    solicitarAjusteMapa();
  };

  const handleMapMessage = (event) => {
    try {
      const msg = JSON.parse(event.nativeEvent.data);
      if (!msg || !msg.type) return;
      if (msg.type === 'place') {
        const ids = Array.isArray(msg.ids) ? msg.ids : [];
        setPlaceIds(ids);
        setZoneIds(null);
        setPanelState('medio');
      } else if (msg.type === 'zone') {
        if (!placeIds) {
          const ids = Array.isArray(msg.ids) ? msg.ids : [];
          setZoneIds(ids);
        }
      }
    } catch (_) {}
  };

  const handleClosePlace = () => {
    setPlaceIds(null);
    if (mapWebViewRef.current) {
      mapWebViewRef.current.injectJavaScript(
        'if(typeof emitZone==="function"){emitZone();}true;'
      );
    }
  };

  return (
    <View style={{ flex: 1, backgroundColor: '#002e1a' }}>
      <WebView
        ref={mapWebViewRef}
        source={mapHtmlRef.current}
        injectedJavaScript={mapInjectedJs}
        onMessage={handleMapMessage}
        javaScriptEnabled={true}
        originWhitelist={['*']}
        userAgent={userAgentMapa(APP_VERSION)}
        cacheEnabled={true}
        style={{ flex: 1, backgroundColor: '#002e1a' }}
      />

      {/* Chips de carpetas */}
      <View
        style={{
          position: 'absolute',
          top: OVERLAY_TOP,
          left: 0,
          right: 0,
          zIndex: 5,
        }}
      >
        <FlatList
          horizontal
          showsHorizontalScrollIndicator={false}
          data={chips}
          extraData={mapChip}
          keyExtractor={(item, idx) =>
            String(item && item.id !== undefined ? item.id : idx)
          }
          contentContainerStyle={{ paddingVertical: 2, paddingHorizontal: 0 }}
          renderItem={({ item, index }) => {
            const chipId = item.id !== undefined ? item.id : item.clave;
            const activo = chipId === mapChip;
            return (
              <TouchableOpacity
                activeOpacity={0.8}
                onPress={() => cambiarChip(chipId)}
                style={{
                  backgroundColor: activo ? '#d4af37' : 'rgba(0, 46, 26, 0.82)',
                  borderColor: activo ? '#d4af37' : 'rgba(212, 175, 55, 0.45)',
                  borderWidth: 1,
                  borderRadius: 16,
                  paddingHorizontal: 12,
                  paddingVertical: 6,
                  marginRight: index === chips.length - 1 ? 0 : 8,
                }}
              >
                <Text
                  style={{
                    color: activo ? '#002e1a' : '#ffffff',
                    fontSize: 12,
                    fontWeight: activo ? '700' : '600',
                  }}
                >
                  {item.label} ({item.count})
                </Text>
              </TouchableOpacity>
            );
          }}
        />
      </View>

      <Text
        pointerEvents="none"
        style={{
          position: 'absolute',
          left: 0,
          zIndex: 21,
          backgroundColor: 'rgba(0,46,26,0.75)',
          color: '#fff',
          fontSize: 10,
          padding: 4,
          bottom: sheetHeight,
        }}
      >
        {ATRIBUCION_MAPA}
      </Text>
      <View
        style={[
          styles.placeSheet,
          { bottom: PANEL_BOTTOM, height: sheetHeight },
        ]}
      >
        {panelState === 'retraido' ? (
          <View style={styles.sheetHandleArea} {...sheetPanResponder.panHandlers}>
            <View style={styles.sheetHandle} />
          </View>
        ) : (
          <View style={{ flex: 1 }}>
            <View style={styles.sheetHeaderRow}>
              <View style={styles.sheetHeaderTouch} {...sheetPanResponder.panHandlers}>
                <View style={styles.sheetHandle} />
                <View style={styles.sheetHeaderTextWrap}>
                  <Text style={styles.sheetTitle} numberOfLines={1}>
                    {resumen.nombre || (placeIds !== null ? 'Lugar' : 'En esta zona')}
                  </Text>
                  <Text style={styles.sheetSubtitle} numberOfLines={1}>
                    {`${resumen.count} ${resumen.count === 1 ? 'elemento' : 'elementos'}${rangoFechas ? ` · ${rangoFechas}` : ''}`}
                  </Text>
                </View>
              </View>
              {placeIds !== null && (
                <TouchableOpacity
                  style={styles.sheetCloseBtn}
                  onPress={handleClosePlace}
                  activeOpacity={0.7}
                >
                  <MaterialCommunityIcons name="close" size={18} color="#fff" />
                </TouchableOpacity>
              )}
            </View>

            {panelState === 'medio' ? (
              panelItems.length === 0 ? (
                <Text style={styles.sheetEmpty}>Sin elementos en esta zona</Text>
              ) : (
                <FlatList
                  horizontal
                  data={panelItems.slice(0, 20)}
                  keyExtractor={(item) => String(item.id)}
                  showsHorizontalScrollIndicator={false}
                  contentContainerStyle={styles.sheetStripContent}
                  renderItem={({ item }) => (
                    <View style={styles.sheetStripItem}>
                      <Thumbnail
                        item={item}
                        onPress={() => openPreview(item)}
                        customWidth={64}
                      />
                    </View>
                  )}
                />
              )
            ) : (
              <ScrollView
                style={styles.sheetGridScroll}
                contentContainerStyle={styles.sheetGridContent}
                showsVerticalScrollIndicator={false}
              >
                {dayGroups.length === 0 ? (
                  <Text style={styles.sheetEmpty}>Sin elementos en esta zona</Text>
                ) : (
                  dayGroups.map((group) => (
                    <View key={group.day} style={styles.sheetDayBlock}>
                      <Text style={styles.sheetDayLabel}>{group.day}</Text>
                      <View style={styles.sheetDayGrid}>
                        {group.items.map((item) => (
                          <View key={String(item.id)} style={styles.sheetGridItem}>
                            <Thumbnail
                              item={item}
                              onPress={() => openPreview(item)}
                              customWidth={90}
                            />
                          </View>
                        ))}
                      </View>
                    </View>
                  ))
                )}
              </ScrollView>
            )}
          </View>
        )}
      </View>

    </View>
  );
})()
      : (
        <ScrollView style={{ flex: 1 }} contentContainerStyle={[styles.statsContainer, { paddingBottom: 32 }]} showsVerticalScrollIndicator={true}>
          {/* App Updates Card */}
          <View style={styles.statCard}>
             <View style={{flexDirection:'row', alignItems:'center', justifyContent:'space-between', marginBottom: 10}}>
                <View style={{flexDirection:'row', alignItems:'center'}}>
                   <MaterialCommunityIcons name="cellphone-arrow-down" size={22} color="#38bdf8" style={{marginRight:8}} />
                   <Text style={styles.statLabel}>Actualizaciones App</Text>
                </View>
                <View style={styles.versionBadge}>
                   <Text style={styles.versionBadgeText}>v{APP_VERSION}</Text>
                </View>
             </View>

             <Text style={[styles.statSub, {marginTop: 0, marginBottom: 4}]}>
                {textoEstadoActualizacion(updateEstado, APP_VERSION, updateInfo?.latestVersion)}
             </Text>
             <Text style={[styles.statSub, {marginTop: 0, marginBottom: 12, fontSize: 12}]}>
                {updateUltima
                  ? `Última comprobación: ${formatDeviceActivity(new Date(updateUltima).toISOString())}`
                  : 'Última comprobación: nunca'}
             </Text>

             {updateInfo?.hasUpdate && (
                <View style={{ backgroundColor: '#002e1a', borderWidth: 1, borderColor: '#d4af37', borderRadius: 8, padding: 10, marginBottom: 12 }}>
                   <Text style={{ color: '#d4af37', fontSize: 13, fontWeight: '600', marginBottom: 8 }}>
                      Nueva versión {updateInfo.latestVersion} disponible
                   </Text>
                   <TouchableOpacity
                      style={[styles.button, { paddingVertical: 10, backgroundColor: '#10b981' }]}
                      onPress={() => setUpdateModalVisible(true)}
                      accessibilityLabel="Ver e instalar actualización"
                   >
                      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center' }}>
                         <MaterialCommunityIcons
                            name="arrow-down-bold-circle-outline"
                            size={18}
                            color="#fff"
                            style={{ marginRight: 6 }}
                         />
                         <Text style={[styles.buttonText, { fontSize: 13 }]}>Instalar</Text>
                      </View>
                   </TouchableOpacity>
                </View>
             )}

             <TouchableOpacity
                style={[styles.button, {paddingVertical: 12, backgroundColor: '#d4af37'}]}
                onPress={() => handleCheckUpdate(true)}
                disabled={isCheckingUpdate}
                accessibilityLabel="Buscar actualizaciones"
             >
                {isCheckingUpdate ? (
                   <ActivityIndicator size="small" color="#fff" />
                ) : (
                   <View style={{flexDirection:'row', alignItems:'center', justifyContent:'center'}}>
                      <MaterialCommunityIcons
                         name="refresh"
                         size={18}
                         color="#fff"
                         style={{marginRight: 6}}
                      />
                      <Text style={[styles.buttonText, {fontSize: 14}]}>
                         Buscar actualizaciones
                      </Text>
                   </View>
                )}
             </TouchableOpacity>
          </View>

          <View style={styles.statCard}>
            <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 6 }}>
              <MaterialCommunityIcons name="cloud-upload-outline" size={20} color="#fff" style={{ marginRight: 8 }} />
              <Text style={styles.statLabel}>Subidas</Text>
            </View>
            <Text style={styles.statSub}>
              Si una subida se queda atascada en 0%, reinicia la cola. No cierra tu sesión ni borra fotos ya subidas.
            </Text>
            {queueEntries.length > 0 && (
              <Text style={styles.statSub}>
                {queueEntries.length} subida(s) en cola
              </Text>
            )}
            <TouchableOpacity
              style={[styles.button, { backgroundColor: '#ef4444', marginTop: 10 }]}
              accessibilityLabel="Reiniciar cola de subidas"
              onPress={() =>
                Alert.alert(
                  'Reiniciar cola de subidas',
                  '¿Seguro? Se cancelarán las subidas pendientes y se descartará su copia encolada; podrás volver a subir las fotos.',
                  [
                    { text: 'No', style: 'cancel' },
                    {
                      text: 'Sí, reiniciar',
                      style: 'destructive',
                      onPress: async () => {
                        try {
                          const r = await uploadQueue.resetUploadQueue();
                          Alert.alert(
                            'Cola reiniciada',
                            `Subidas canceladas: ${r.canceladas}. Ya puedes volver a subir fotos.`
                          );
                        } catch (e) {
                          Alert.alert('No se pudo reiniciar', e.message || 'Inténtalo de nuevo.');
                        }
                      },
                    },
                  ]
                )
              }
            >
              <Text style={styles.buttonText}>Reiniciar cola de subidas</Text>
            </TouchableOpacity>
          </View>

          {role === 'admin' && (
            <View style={styles.statCard}>
              <Text style={styles.statLabel}>Familia</Text>
              <Text style={{ color: '#a7c4b5', fontSize: 13, marginBottom: 12 }}>Las personas que pueden ver tu galería. Cada una tiene su Mi timeline privada.</Text>
              {agruparPersonas(devices, currentDeviceId).slice(0, 6).length === 0 ? (
                <Text style={{ color: '#a7c4b5', fontSize: 13, marginBottom: 12, fontStyle: 'italic' }}>Pulsa «Dispositivos» para ver quién tiene acceso.</Text>
              ) : (
                agruparPersonas(devices, currentDeviceId).slice(0, 6).map((p) => (
                  <View key={p.clave} style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 10, backgroundColor: '#002e1a', padding: 8, borderRadius: 8 }}>
                    <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: p.color, justifyContent: 'center', alignItems: 'center', marginRight: 10 }}>
                      <Text style={{ color: '#ffffff', fontWeight: 'bold', fontSize: 14 }}>{p.iniciales}</Text>
                    </View>
                    <View style={{ flex: 1 }}>
                      <Text style={{ color: '#f8fafc', fontSize: 14, fontWeight: '600' }}>{p.nombre}</Text>
                      <Text style={{ color: '#a7c4b5', fontSize: 12 }}>{p.etiquetaRol} · {p.numDispositivos} {p.numDispositivos === 1 ? 'móvil' : 'móviles'}{p.esActual ? ' · Este teléfono' : ''}</Text>
                      <Text style={{ color: '#a7c4b5', fontSize: 11, marginTop: 2 }}>{p.carpetasCompartidas.filter(c => c !== '*').length > 0 ? 'Ve: ' + p.carpetasCompartidas.filter(c => c !== '*').join(', ') : 'Solo su Mi timeline'}</Text>
                    </View>
                  </View>
                ))
              )}
              <TouchableOpacity style={styles.button} onPress={openInviteConfig} accessibilityLabel="Invitar a la familia">
                <Text style={styles.buttonText}>Invitar</Text>
              </TouchableOpacity>
              <TouchableOpacity style={[styles.button, { marginTop: 10 }]} onPress={openDevices} accessibilityLabel="Ver dispositivos">
                <Text style={styles.buttonText}>Dispositivos</Text>
              </TouchableOpacity>
            </View>
          )}
                    <View style={styles.statCard}>
             <View style={{flexDirection:'row', alignItems:'center', marginBottom: 10}}>
                <MaterialCommunityIcons name="harddisk" size={20} color="#94a3b8" style={{marginRight:8}} />
                <Text style={styles.statLabel}>Uso de disco</Text>
             </View>
             <View style={styles.progressBarBg}>
                <View style={[styles.progressBarFill, { width: `${status?.disk?.percent || 0}%`, backgroundColor: (status?.disk?.percent > 90 ? '#ef4444' : '#d4af37') }]} />
             </View>
             <Text style={styles.statValue}>{Math.round(status?.disk?.percent || 0)}%</Text>
             <Text style={styles.statSub}>
                {formatBytes(status?.disk?.used || 0)} utilizados de {formatBytes(status?.disk?.total || 1)}
             </Text>
          </View>

          <View style={styles.statCard}>
             <View style={{flexDirection:'row', alignItems:'center', marginBottom: 10}}>
                <MaterialCommunityIcons name="memory" size={24} color="#94a3b8" style={{marginRight:8}} />
                <Text style={styles.statLabel}>Uso de RAM</Text>
             </View>
             <View style={styles.progressBarBg}>
                <View style={[styles.progressBarFill, { width: `${status?.ram?.percent || 0}%`, backgroundColor: (status?.ram?.percent > 85 ? '#f59e0b' : '#10b981') }]} />
             </View>
             <Text style={styles.statValue}>{Math.round(status?.ram?.percent || 0)}%</Text>
             <Text style={styles.statSub}>
                {formatBytes(status?.ram?.used || 0)} / {formatBytes(status?.ram?.total || 1)}
             </Text>
          </View>

          <View style={styles.statCard}>
             <View style={{flexDirection:'row', alignItems:'center', marginBottom: 10}}>
                <MaterialCommunityIcons name="folder-multiple-image" size={20} color="#94a3b8" style={{marginRight:8}} />
                <Text style={styles.statLabel}>Archivos en Vault</Text>
             </View>
             <Text style={styles.statValue}>{status?.vault?.file_count || 0}</Text>
             <Text style={styles.statSub}>Total: {formatBytes(status?.vault?.total_size || 0)}</Text>
          </View>

          <TouchableOpacity style={styles.logoutButton} onPress={handleLogout}>
             <Text style={styles.logoutText}>Desvincular</Text>
          </TouchableOpacity>
        </ScrollView>
      )}

      {/* Preview Modal */}
      {previewItem && (
          <Modal visible={true} transparent={true} animationType="fade" onRequestClose={closePreview}>
              <View style={styles.modalBg} {...panResponder.panHandlers}>
                  <TouchableOpacity style={[styles.modalClose, { top: Math.max(insets.top, 16) + 12 }]} onPress={closePreview}>
                      <Text style={styles.modalCloseText}>Cerrar</Text>
                  </TouchableOpacity>
                  <View style={{ position: 'absolute', top: Math.max(insets.top, 16) + 12, left: 16, maxWidth: '68%', backgroundColor: 'rgba(0,46,26,0.82)', borderRadius: 14, paddingVertical: 10, paddingHorizontal: 14, borderWidth: 1, borderColor: 'rgba(212,175,55,0.45)' }} accessibilityLabel="Fecha y lugar de la foto">
                      <Text style={{ color: '#fff', fontSize: 16, fontWeight: 'bold' }}>{fechaHumana(previewItem.timestamp)}</Text>
                      <View style={{ flexDirection: 'row', alignItems: 'center', marginTop: 3 }}>
                          <MaterialCommunityIcons name="map-marker" size={12} color="#d4af37" style={{ marginRight: 3 }} />
                          <Text style={{ color: '#a7c4b5', fontSize: 12 }}>{lugarHumano(previewItem) + ' · ' + carpetaHumana(previewItem.context, privateFolder)}</Text>
                      </View>
                  </View>
                  
                  <TouchableOpacity style={styles.navBtnLeft} onPress={handlePrev}>
                      <MaterialCommunityIcons name="chevron-left" size={40} color="#fff" />
                  </TouchableOpacity>
                  <TouchableOpacity style={styles.navBtnRight} onPress={handleNext}>
                      <MaterialCommunityIcons name="chevron-right" size={40} color="#fff" />
                  </TouchableOpacity>

                  {/* File Preview Logic */}
                  {(() => {
                      if (previewLoading && !previewSrc && !previewError) {
                          return <ActivityIndicator size="large" color="#d4af37" />;
                      }

                      if (previewError) {
                          return (
                              <View style={styles.unsupportedCard}>
                                  <Text style={styles.unsupportedIcon}>⚠️</Text>
                                  <Text style={styles.unsupportedText}>{previewError}</Text>
                                  <TouchableOpacity style={[styles.button, {marginTop: 20}]} onPress={() => openPreview(previewItem)}>
                                      <Text style={styles.buttonText}>Reintentar</Text>
                                  </TouchableOpacity>
                              </View>
                          );
                      }

                      const name = previewItem?.name || 'archivo';
                      const ext = name.split('.').pop().toLowerCase();
                      const isImage = ['jpg', 'jpeg', 'png', 'gif', 'webp'].includes(ext);
                      const isVideo = ['mp4', 'mov', 'm4v', 'avi', 'mkv', 'webm'].includes(ext);
                      
                      if (isImage) {
                          return (
                              <View
                                  style={styles.modalImageContainer}
                                  onLayout={(e) => {
                                      const { width, height } = e.nativeEvent.layout;
                                      zoomStateRef.current.width = width;
                                      zoomStateRef.current.height = height;
                                  }}
                                  {...imagePanResponder.panHandlers}
                              >
                                  {previewSrc && (
                                      <Animated.View style={{ width: '100%', height: '100%', transform: [{ scale: zoomScale }, { translateX: zoomTranslateX }, { translateY: zoomTranslateY }] }}>
                                      <Image 
                                          source={previewSrc} 
                                          style={styles.modalImage} 
                                          resizeMode="contain" 
                                          onLoadStart={() => setPreviewLoading(true)}
                                          onLoadEnd={() => setPreviewLoading(false)}
                                          onError={() => {
                                              setPreviewLoading(false);
                                              setPreviewError("No se pudo cargar la imagen.");
                                          }}
                                      />
                                      </Animated.View>
                                  )}
                                  {previewLoading && <ActivityIndicator size="large" color="#d4af37" style={styles.spinner} />}
                              </View>
                          );
                      } else if (isVideo) {
                          return (
                              <View style={styles.modalImageContainer}>
                                  {previewSrc ? (
                                      <Video
                                          source={previewSrc}
                                          rate={1.0}
                                          volume={1.0}
                                          isMuted={false}
                                          resizeMode={ResizeMode.CONTAIN}
                                          shouldPlay
                                          useNativeControls
                                          style={styles.modalImage}
                                          onLoadStart={() => setPreviewLoading(true)}
                                          onLoad={() => setPreviewLoading(false)}
                                          onError={(e) => {
                                              setPreviewLoading(false);
                                              setPreviewError("No se pudo cargar el vídeo.");
                                          }}
                                      />
                                  ) : (
                                       <ActivityIndicator size="large" color="#d4af37" />
                                  )}
                                  {previewLoading && <ActivityIndicator size="large" color="#d4af37" style={styles.spinner} />}
                              </View>
                          );
                      } else {
                          return (
                              <View style={styles.unsupportedCard}>
                                  <Text style={styles.unsupportedIcon}>📄</Text>
                                  <Text style={styles.unsupportedText}>Previsualización no disponible para .{ext}</Text>
                                  <Text style={styles.unsupportedSub}>Descarga el archivo para ver su contenido.</Text>
                              </View>
                          );
                      }
                  })()}

                  <View style={[styles.modalActionsRow, { bottom: Math.max(insets.bottom, 16) + 25 }]}>
                      <View style={{alignItems: 'center', width: 60}}>
                          <TouchableOpacity 
                            style={[styles.modalActionCircle, (!previewSrc || previewActionBusy) && styles.buttonDisabled]} 
                            onPress={handleSavePreview}
                            disabled={!previewSrc || previewActionBusy}
                            accessibilityLabel="Guardar en galería"
                          >
                              <MaterialCommunityIcons name="download" size={24} color="#fff" />
                          </TouchableOpacity>
                          <Text style={{color: '#fff', fontSize: 10, fontWeight: 'bold', marginTop: 4}}>Guardar</Text>
                      </View>
                      <View style={{alignItems: 'center', width: 60}}>
                          <TouchableOpacity 
                            style={[styles.modalActionCircle, (!previewSrc || previewActionBusy) && styles.buttonDisabled]} 
                            onPress={handleSharePreview}
                            disabled={!previewSrc || previewActionBusy}
                            accessibilityLabel="Compartir"
                          >
                              <MaterialCommunityIcons name="share-variant" size={24} color="#fff" />
                          </TouchableOpacity>
                          <Text style={{color: '#fff', fontSize: 10, fontWeight: 'bold', marginTop: 4}}>Compartir</Text>
                      </View>
                      <View style={{alignItems: 'center', width: 60}}>
                          <TouchableOpacity 
                            style={styles.modalActionCircle} 
                            onPress={loadFileInfo}
                            accessibilityLabel="Información"
                          >
                              <MaterialCommunityIcons name="information-variant" size={24} color="#fff" />
                          </TouchableOpacity>
                          <Text style={{color: '#fff', fontSize: 10, fontWeight: 'bold', marginTop: 4}}>Info</Text>
                      </View>
                      {(role === 'admin' || previewItem.owner === myUserId) && (
                        <View style={{ alignItems: 'center', width: 60 }}>
                          <TouchableOpacity
                            style={styles.modalActionCircle}
                            onPress={() => abrirMover([previewItem.id])}
                            accessibilityLabel="Mover"
                          >
                            <MaterialCommunityIcons name="folder-move-outline" size={24} color="#fff" />
                          </TouchableOpacity>
                          <Text style={{ color: '#fff', fontSize: 10, fontWeight: 'bold', marginTop: 4 }}>Mover</Text>
                        </View>
                      )}
                      {role === 'admin' && (
                          <View style={{alignItems: 'center', width: 60}}>
                              <TouchableOpacity 
                                style={[styles.modalActionCircle, {backgroundColor: '#ef4444'}]} 
                                onPress={handleDeleteItem}
                                accessibilityLabel="Eliminar"
                              >
                                   <MaterialCommunityIcons name="trash-can-outline" size={24} color="#fff" />
                              </TouchableOpacity>
                              <Text style={{color: '#fff', fontSize: 10, fontWeight: 'bold', marginTop: 4}}>Eliminar</Text>
                          </View>
                      )}
                  </View>
              </View>
          </Modal>
      )}

      {/* Info Modal */}
      {showInfo && (
          <Modal visible={true} transparent={true} animationType="slide" onRequestClose={() => setShowInfo(false)}>
              <View style={styles.modalBg}>
                  <View style={styles.promptCard}>
                      <Text style={styles.promptTitle}>Información del archivo</Text>
                      {infoLoading ? (
                          <ActivityIndicator size="large" color="#d4af37" />
                      ) : fileInfo ? (
                          <View style={{ gap: 15, marginBottom: 20 }}>
                              <View>
                                  <Text style={styles.infoLabel}>Nombre</Text>
                                  <Text style={styles.infoValue}>{fileInfo.name}</Text>
                              </View>
                              <View>
                                  <Text style={styles.infoLabel}>Tamaño</Text>
                                  <Text style={styles.infoValue}>{formatBytes(fileInfo.size)}</Text>
                              </View>
                              <View>
                                  <Text style={styles.infoLabel}>Fecha</Text>
                                  <Text style={styles.infoValue}>
                                      {fechaHumana(fileInfo.timestamp)}
                                  </Text>
                              </View>
                              <View>
                                  <Text style={styles.infoLabel}>Ubicación GPS</Text>
                                  <Text style={styles.infoValue}>{fileInfo.gps && esGpsValido(fileInfo.gps.lat, fileInfo.gps.lon) ? `Lat: ${fileInfo.gps.lat.toFixed(6)}, Lon: ${fileInfo.gps.lon.toFixed(6)}` : 'Sin ubicación'}</Text>
                                  {fileInfo.gps && esGpsValido(fileInfo.gps.lat, fileInfo.gps.lon) ? (
                                      <>
                                          <View style={{ height: 180, borderRadius: 12, overflow: 'hidden', marginTop: 8 }}>
                                              <WebView
                                                  key={`${fileInfo.gps.lat},${fileInfo.gps.lon}`}
                                                  style={{ flex: 1 }}
                                                  source={{ html: getLocationMapHtml({ lat: fileInfo.gps.lat, lon: fileInfo.gps.lon, editable: false, tileTemplate: TILE_URL_TEMPLATE, maxZoom: MAX_ZOOM_MAPA, attribution: ATRIBUCION_MAPA }) }}
                                                  javaScriptEnabled={true}
                                                  originWhitelist={['*']}
                                                  userAgent={userAgentMapa(APP_VERSION)}
                                                  cacheEnabled={true}
                                                  scrollEnabled={false}
                                              />
                                          </View>
                                          {(role === 'admin' || previewItem?.owner === myUserId) && (
                                              <TouchableOpacity style={[styles.button, { width: '100%', marginTop: 8 }]} onPress={() => { setSelectedGps(fileInfo.gps); setShowLocationEditor(true); }}>
                                                  <Text style={styles.buttonText}>Editar Ubicación</Text>
                                              </TouchableOpacity>
                                          )}
                                      </>
                                  ) : (
                                      <>
                                  <TextInput style={styles.input} placeholder="Latitud (-90 a 90)" placeholderTextColor="#64748b" keyboardType="numbers-and-punctuation" value={gpsLatInput} onChangeText={setGpsLatInput} />
                                  <TextInput style={[styles.input, {marginTop: 8}]} placeholder="Longitud (-180 a 180)" placeholderTextColor="#64748b" keyboardType="numbers-and-punctuation" value={gpsLonInput} onChangeText={setGpsLonInput} />
                                  <TouchableOpacity style={[styles.button, {width: '100%', marginTop: 8}, gpsSaving && {opacity: 0.6}]} disabled={gpsSaving} onPress={async () => {
                                      const lat = gpsLatInput.trim() ? Number(gpsLatInput.trim().replace(',', '.')) : NaN;
                                      const lon = gpsLonInput.trim() ? Number(gpsLonInput.trim().replace(',', '.')) : NaN;
                                      if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) { Alert.alert('Ubicación no válida', 'Latitud entre -90 y 90 y longitud entre -180 y 180.'); return; }
                                      setGpsSaving(true);
                                      try {
                                          await api.updateItemGps(previewItem.id, lat, lon);
                                          const gps = { lat, lon };
                                          setFileInfo(prev => ({ ...prev, gps }));
                                          setItems(prev => prev.map(i => i.id === previewItem.id ? { ...i, gps } : i));
                                          setPreviewItem(prev => prev && prev.id === previewItem.id ? { ...prev, gps } : prev);
                                          Alert.alert('Ubicación guardada', 'Se verá en el mapa.');
                                      } catch (e) {
                                          Alert.alert('No se pudo guardar', e?.response?.status === 403 ? 'Solo puedes editar tus imágenes o siendo administrador.' : 'Comprueba la conexión e inténtalo de nuevo.');
                                      } finally { setGpsSaving(false); }
                                  }}>
                                      <Text style={styles.buttonText}>{gpsSaving ? 'Guardando…' : 'Guardar ubicación'}</Text>
                                  </TouchableOpacity>
                                      </>
                                  )}
                              </View>
                          </View>
                      ) : (
                          <Text style={{color: '#ef4444'}}>No se pudo cargar la información.</Text>
                      )}
                      
                      <TouchableOpacity style={[styles.button, {width: '100%'}]} onPress={() => setShowInfo(false)}>
                          <Text style={styles.buttonText}>Cerrar</Text>
                      </TouchableOpacity>
                  </View>
              </View>
          </Modal>
      )}
      {showLocationEditor && fileInfo?.gps && esGpsValido(fileInfo.gps.lat, fileInfo.gps.lon) && (
          <Modal visible={true} transparent={false} animationType="slide" onRequestClose={() => { if (!gpsSaving) setShowLocationEditor(false); }}>
              <View style={{ flex: 1, backgroundColor: '#002e1a', paddingTop: insets.top, paddingBottom: Math.max(insets.bottom, 8) }}>
                  <Text style={[styles.promptTitle, { marginHorizontal: 16, marginTop: 12 }]}>Editar Ubicación</Text>
                  <WebView
                      style={{ flex: 1 }}
                      source={{ html: getLocationMapHtml({ lat: fileInfo.gps.lat, lon: fileInfo.gps.lon, editable: true, tileTemplate: TILE_URL_TEMPLATE, maxZoom: MAX_ZOOM_MAPA, attribution: ATRIBUCION_MAPA }) }}
                      javaScriptEnabled={true}
                      originWhitelist={['*']}
                      userAgent={userAgentMapa(APP_VERSION)}
                      cacheEnabled={true}
                      onMessage={(event) => {
                          try {
                              const data = JSON.parse(event.nativeEvent.data);
                              if (data?.type === 'location-selected' && esGpsValido(data.lat, data.lon)) {
                                  setSelectedGps({ lat: data.lat, lon: data.lon });
                              }
                          } catch (e) {}
                      }}
                  />
                  <Text style={[styles.infoValue, { marginHorizontal: 16, marginTop: 12 }]}>
                      {selectedGps && esGpsValido(selectedGps.lat, selectedGps.lon) ? `Lat: ${selectedGps.lat.toFixed(6)}, Lon: ${selectedGps.lon.toFixed(6)}` : 'Toca el mapa para elegir la ubicación'}
                  </Text>
                  <View style={{ flexDirection: 'row', gap: 12, marginHorizontal: 16, marginTop: 12 }}>
                      <TouchableOpacity style={[styles.button, { flex: 1 }, gpsSaving && { opacity: 0.6 }]} disabled={gpsSaving} onPress={() => setShowLocationEditor(false)}>
                          <Text style={styles.buttonText}>Cancelar</Text>
                      </TouchableOpacity>
                      <TouchableOpacity style={[styles.button, { flex: 1 }, gpsSaving && { opacity: 0.6 }]} disabled={gpsSaving} onPress={async () => {
                          const lat = selectedGps?.lat;
                          const lon = selectedGps?.lon;
                          if (!esGpsValido(lat, lon)) { Alert.alert('Ubicación no válida', 'Toca el mapa para elegir la ubicación.'); return; }
                          setGpsSaving(true);
                          try {
                              await api.updateItemGps(previewItem.id, lat, lon);
                              const gps = { lat, lon };
                              setFileInfo(prev => ({ ...prev, gps }));
                              setItems(prev => prev.map(i => i.id === previewItem.id ? { ...i, gps } : i));
                              setPreviewItem(prev => prev && prev.id === previewItem.id ? { ...prev, gps } : prev);
                              setShowLocationEditor(false);
                              Alert.alert('Ubicación guardada', 'Se verá en el mapa.');
                          } catch (e) {
                              Alert.alert('No se pudo guardar', e?.response?.status === 403 ? 'Solo puedes editar tus imágenes o siendo administrador.' : 'Comprueba la conexión e inténtalo de nuevo.');
                          } finally { setGpsSaving(false); }
                      }}>
                          <Text style={styles.buttonText}>{gpsSaving ? 'Guardando…' : 'Guardar ubicación'}</Text>
                      </TouchableOpacity>
                  </View>
              </View>
          </Modal>
      )}
      {moveIds && (
        <Modal
          visible={true}
          transparent={true}
          animationType="slide"
          onRequestClose={() => {
            if (!moving) setMoveIds(null);
          }}
        >
          <View style={styles.modalBg}>
            <View style={styles.promptCard}>
              <Text style={styles.promptTitle}>Mover a carpeta</Text>
              <Text style={{ color: '#a7c4b5', marginBottom: 12 }}>
                {moveIds.length === 1 ? '1 archivo' : `${moveIds.length} archivos`}
              </Text>
              {moveLoading ? (
                <ActivityIndicator size="large" color="#d4af37" />
              ) : moveFolders.length === 0 ? (
                <Text style={{ color: '#a7c4b5' }}>No tienes carpetas disponibles.</Text>
              ) : (
                <ScrollView style={{ maxHeight: 320 }}>
                  {moveFolders.map((f) => (
                    <TouchableOpacity
                      key={f}
                      style={styles.folderSelectItem}
                      disabled={moving}
                      onPress={() => ejecutarMover(f)}
                      accessibilityLabel={`Mover a ${etiquetaCarpetaDestino(f)}`}
                    >
                      <Text style={styles.folderSelectItemText}>{etiquetaCarpetaDestino(f)}</Text>
                    </TouchableOpacity>
                  ))}
                </ScrollView>
              )}
              {moving && (
                <ActivityIndicator size="small" color="#d4af37" style={{ marginVertical: 8 }} />
              )}
              <TouchableOpacity
                style={[styles.button, { width: '100%', marginTop: 12 }, moving && { opacity: 0.6 }]}
                disabled={moving}
                onPress={() => setMoveIds(null)}
              >
                <Text style={styles.buttonText}>Cancelar</Text>
              </TouchableOpacity>
            </View>
          </View>
        </Modal>
      )}
        {uploadMenuVisible && (<View style={[styles.uploadMenu,{bottom:Math.max(insets.bottom,8)+86,right:undefined,alignSelf:'center',position:'absolute',zIndex:1002}]}><View style={{paddingHorizontal:12,paddingTop:8,paddingBottom:4}}><Text style={{color:'#a7c4b5',fontSize:12}}>Se guardará en</Text><Text style={{color:'#d4af37',fontSize:15,fontWeight:'bold'}}>{destinoSubida(uploadTargetFolder ?? currentFolder, privateFolder)}</Text></View><TouchableOpacity style={styles.uploadMenuItem} onPress={handlePickDocument} accessibilityLabel="Subir archivos"><MaterialCommunityIcons name="file-outline" size={22} color="#d4af37" /><View style={{marginLeft:10,flex:1}}><Text style={styles.uploadMenuText}numberOfLines={1}>Archivos</Text><Text numberOfLines={1} style={{color:'#a7c4b5',fontSize:11}}>Cualquier archivo</Text></View></TouchableOpacity><TouchableOpacity style={styles.uploadMenuItem} onPress={handlePickMedia} accessibilityLabel="Subir fotos o vídeos"><MaterialCommunityIcons name="image-outline" size={22} color="#d4af37" /><View style={{marginLeft:10,flex:1}}><Text style={styles.uploadMenuText}numberOfLines={1}>Fotos/Vídeos</Text><Text numberOfLines={1} style={{color:'#a7c4b5',fontSize:11}}>Tu galería</Text></View></TouchableOpacity></View>)}
<View style={[styles.bottomNav, { paddingBottom: Math.max(insets.bottom, 8) }]}>
  <TouchableOpacity
    style={styles.bottomNavItem}
    activeOpacity={0.75}
    onPress={() => {
      setTab('inicio');
      setView('map');
      setUploadMenuVisible(false);
    }}
  >
    <MaterialCommunityIcons
      name={tab === 'inicio' ? 'home-variant' : 'home-variant-outline'}
      size={22}
      color={tab === 'inicio' ? '#d4af37' : '#a7c4b5'}
    />
    <Text style={[styles.bottomNavLabel, tab === 'inicio' && styles.bottomNavLabelActive]}>
      Inicio
    </Text>
  </TouchableOpacity>

  <TouchableOpacity
    style={styles.bottomNavItem}
    activeOpacity={0.75}
    onPress={() => {
      setTab('carpetas');
      setView('gallery');
      setCarpetaAbierta(false);
      if (currentFolder === 'root' && privateFolder) setCurrentFolder(privateFolder);
      setUploadMenuVisible(false);
      if (role === 'admin') cargarPersonas();
    }}
  >
    <MaterialCommunityIcons
      name={tab === 'carpetas' ? 'folder-multiple' : 'folder-multiple-outline'}
      size={22}
      color={tab === 'carpetas' ? '#d4af37' : '#a7c4b5'}
    />
    <Text style={[styles.bottomNavLabel, tab === 'carpetas' && styles.bottomNavLabelActive]}>
      Carpetas
    </Text>
  </TouchableOpacity>

  <TouchableOpacity
    style={styles.bottomNavUploadSlot}
    activeOpacity={0.85}
    onPress={handleBotonMas}
  >
    <View
      style={[
        styles.bottomNavUploadBtn,
        (uploadMenuVisible || uploadState.active) && styles.bottomNavUploadBtnActive,
      ]}
    >
      <MaterialCommunityIcons
        name={uploadState.active ? 'cloud-sync' : uploadMenuVisible ? 'close' : 'plus'}
        size={26}
        color="#002e1a"
      />
    </View>
    <Text
      style={[
        styles.bottomNavLabel,
        (uploadMenuVisible || uploadState.active) && styles.bottomNavLabelActive,
      ]}
    >
      Subir
    </Text>
  </TouchableOpacity>

  <TouchableOpacity
    style={styles.bottomNavItem}
    activeOpacity={0.75}
    onPress={() => {
      setTab('recuerdos');
      setView('gallery');
      setCurrentFolder('root');
      setCompressedMode(true);
      setUploadMenuVisible(false);
    }}
  >
    <MaterialCommunityIcons
      name={tab === 'recuerdos' ? 'image-multiple' : 'image-multiple-outline'}
      size={22}
      color={tab === 'recuerdos' ? '#d4af37' : '#a7c4b5'}
    />
    <Text style={[styles.bottomNavLabel, tab === 'recuerdos' && styles.bottomNavLabelActive]}>
      Imágenes
    </Text>
  </TouchableOpacity>

  <TouchableOpacity
    style={styles.bottomNavItem}
    activeOpacity={0.75}
    onPress={() => {
      setTab('familia');
      setView('stats');
      setUploadMenuVisible(false);
      if (role === 'admin') cargarPersonas();
    }}
  >
    <View style={{ position: 'relative' }}>
      <MaterialCommunityIcons
        name={tab === 'familia' ? 'cog' : 'cog-outline'}
        size={22}
        color={tab === 'familia' ? '#d4af37' : '#a7c4b5'}
      />
      {updateInfo?.hasUpdate && (
        <View
          accessibilityLabel="Actualización disponible"
          style={{
            position: 'absolute',
            top: -2,
            right: -4,
            width: 8,
            height: 8,
            borderRadius: 4,
            backgroundColor: '#d4af37',
          }}
        />
      )}
    </View>
    <Text style={[styles.bottomNavLabel, tab === 'familia' && styles.bottomNavLabelActive]}>
      Ajustes
    </Text>
  </TouchableOpacity>
</View>

       {/* Invite Configuration Modal */}
       {inviteConfigModal && (
           <Modal visible={true} transparent={true} animationType="fade">
               <View style={styles.modalBg}>
                   <View style={styles.promptCard}>
                       <Text style={styles.promptTitle}>Invitar a la familia</Text>
          {pasosInvitar().map(paso => (
            <View key={paso.numero} style={{ flexDirection: 'row', alignItems: 'flex-start', marginBottom: 10, backgroundColor: '#002e1a', padding: 8, borderRadius: 8 }}>
              <View style={{ width: 24, height: 24, borderRadius: 12, backgroundColor: '#d4af37', justifyContent: 'center', alignItems: 'center', marginRight: 10, marginTop: 2 }}>
                <Text style={{ color: '#002e1a', fontWeight: 'bold', fontSize: 12 }}>{paso.numero}</Text>
              </View>
              <View style={{ flex: 1 }}>
                <Text style={{ color: '#f8fafc', fontWeight: 'bold', fontSize: 13, marginBottom: 2 }}>{paso.titulo}</Text>
                <Text style={{ color: '#a7c4b5', fontSize: 12 }}>{paso.texto}</Text>
              </View>
            </View>
          ))}

                       <TextInput
                           style={[styles.input, inviteUserId && { opacity: 0.5 }]}
                           value={inviteName}
                           onChangeText={setInviteName}
                           placeholder="Nombre de la persona"
                           placeholderTextColor="#64748b"
                           editable={!inviteUserId}
                       />

                       {Array.isArray(inviteUsers) && inviteUsers.length > 0 && (
                           <ScrollView
                               horizontal
                               showsHorizontalScrollIndicator={false}
                               style={{ marginBottom: 12 }}
                           >
                               <TouchableOpacity
                                   style={[styles.folderChip, !inviteUserId && styles.folderChipActive]}
                                   onPress={() => setInviteUserId(null)}
                               >
                                   <Text style={[styles.folderChipText, !inviteUserId && styles.folderChipTextActive]}>
                                       Persona nueva
                                   </Text>
                               </TouchableOpacity>
                               {inviteUsers.map((u) => (
                                   <TouchableOpacity
                                       key={u.user_id}
                                       style={[
                                           styles.folderChip,
                                           inviteUserId === u.user_id && styles.folderChipActive,
                                       ]}
                                       onPress={() => setInviteUserId(u.user_id)}
                                   >
                                       <Text
                                           style={[
                                               styles.folderChipText,
                                               inviteUserId === u.user_id && styles.folderChipTextActive,
                                           ]}
                                       >
                                           {u.name}
                                       </Text>
                                   </TouchableOpacity>
                               ))}
                           </ScrollView>
                       )}

                       <Text style={styles.promptSub}>
                           Carpetas compartidas que podrá ver (su Mi timeline se crea sola):
                       </Text>

                       <View style={{ maxHeight: 240, marginVertical: 15 }}>
                           <FlatList
                               data={[
                                   'root',
                                   ...new Set(
                                       items
                                           .map((i) => i.context)
                                           .filter((c) => c && c !== 'root' && !c.startsWith('privado_'))
                                   ),
                               ]}
                               keyExtractor={(f) => f}
                               renderItem={({ item: f }) => (
                                   <TouchableOpacity
                                       style={[
                                           styles.folderSelectItem,
                                           selectedInviteFolders.includes(f) && styles.folderSelectItemActive,
                                       ]}
                                       onPress={() => toggleInviteFolder(f)}
                                   >
                                       <Text
                                           style={[
                                               styles.folderSelectItemText,
                                               selectedInviteFolders.includes(f) && styles.folderSelectItemTextActive,
                                           ]}
                                       >
                                           {f === 'root' ? 'Timeline (Everything)' : f}
                                       </Text>
                                       {selectedInviteFolders.includes(f) && <Text style={{ color: '#fff' }}>✓</Text>}
                                   </TouchableOpacity>
                               )}
                           />
                       </View>

                       <View style={{ flexDirection: 'row', gap: 10 }}>
                           <TouchableOpacity
                               style={[
                                   styles.button,
                                   { flex: 1, backgroundColor: '#0a5c36' },
                                   creatingInvite && { opacity: 0.4 },
                               ]}
                               onPress={() => setInviteConfigModal(false)}
                               disabled={creatingInvite}
                           >
                               <Text style={styles.buttonText}>Cancelar</Text>
                           </TouchableOpacity>
                           <TouchableOpacity
                               style={[
                                   styles.button,
                                   { flex: 1 },
                                   (!(inviteUserId || inviteName.trim()) || creatingInvite) && styles.buttonDisabled,
                               ]}
                               onPress={handleCreateInvite}
                               disabled={!(inviteUserId || inviteName.trim()) || creatingInvite}
                           >
                               {creatingInvite ? (
                                   <ActivityIndicator size="small" color="#fff" />
                               ) : (
                                   <Text style={styles.buttonText}>Generar QR</Text>
                               )}
                           </TouchableOpacity>
                       </View>
                   </View>
               </View>
           </Modal>
       )}
       {/* Invite Modal (Result) */}
       {inviteModal && inviteData && (
            <Modal visible={true} transparent={true} animationType="slide">
               <View style={styles.modalBg}>
                    <View style={[styles.qrCard, { padding: 30, backgroundColor: '#002e1a', borderColor: '#0a5c36', borderWidth: 1, alignItems: 'center' }]}>
                        <Text style={styles.qrTitle}>Invitación creada</Text>
                        <Text style={styles.qrText}>
                          Paso 3: la otra persona escanea este código con su teléfono, o abre el enlace, y pulsa «Conectar mi galería». Sin contraseñas.
                        </Text>
                        <View style={{ backgroundColor: '#ffffff', padding: 16, borderRadius: 12, marginVertical: 12, alignItems: 'center' }}>
                          <QrCode value={inviteData?.deep_link || ''} size={200} />
                        </View>
                        <Text style={[styles.qrText, { fontWeight: 'bold', marginTop: 8 }]}>Código manual</Text>
                        <Text style={[styles.title, { fontSize: 28, letterSpacing: 4, marginVertical: 4 }]}>
                          {inviteData?.pin}
                        </Text>
                        <TouchableOpacity
                          style={[styles.button, { marginTop: 16, width: '100%' }]}
                          onPress={() => Share.share({ message: inviteData?.invite_url || '' })}
                        >
                          <Text style={styles.buttonText}>Compartir</Text>
                        </TouchableOpacity>
                        <TouchableOpacity
                          style={[styles.button, { backgroundColor: '#555555', marginTop: 8, width: '100%' }]}
                          onPress={() => setInviteModal(false)}
                        >
                          <Text style={styles.buttonText}>Cerrar</Text>
                        </TouchableOpacity>
                    </View>
               </View>
            </Modal>
       )}

       {devicesModal && (
         <Modal
           transparent
           animationType="fade"
           visible={devicesModal}
           onRequestClose={() => setDevicesModal(false)}
         >
           <View style={styles.modalBg}>
             <View
               style={[
                 styles.promptCard,
                 { backgroundColor: '#002e1a', maxHeight: '80%', width: '92%' },
               ]}
             >
               <Text style={[styles.promptTitle, { color: '#f8fafc' }]}>
                 Personas y dispositivos
               </Text>

              {devices.length > 1 && (
                <TouchableOpacity
                  style={{
                    backgroundColor: '#7f1d1d',
                    borderColor: '#ef4444',
                    borderWidth: 1,
                    padding: 12,
                    borderRadius: 8,
                    alignItems: 'center',
                    marginBottom: 16
                  }}
                  onPress={confirmRevokeOtherDevices}
                >
                  <Text style={{ color: '#ffffff', fontWeight: 'bold' }}>Revocar otros</Text>
                </TouchableOpacity>
              )}

               {devicesLoading ? (
                 <Text
                   style={[
                     styles.promptSub,
                     { color: '#94a3b8', textAlign: 'center', marginVertical: 20 },
                   ]}
                 >
                   Cargando…
                 </Text>
               ) : (
                 <FlatList
                   data={devices}
                   keyExtractor={(item) => String(item.id)}
                   style={{ marginVertical: 12, maxHeight: 360 }}
                   ListEmptyComponent={
                     <Text
                       style={[
                         styles.promptSub,
                         { color: '#94a3b8', textAlign: 'center', marginVertical: 20 },
                       ]}
                     >
                       No hay dispositivos.
                     </Text>
                   }
                   renderItem={({ item }) => {
                    const allowedList = Array.isArray(item.allowed_folders) ? item.allowed_folders : [];
                    const folders = Array.isArray(item.allowed_folders)
                      ? item.allowed_folders
                          .map((f) => (item.private_folder && f === item.private_folder ? 'Mi timeline' : f))
                          .join(', ')
                      : (item.private_folder && item.allowed_folders === item.private_folder
                          ? 'Mi timeline'
                          : item.allowed_folders) || '—';
                    const sharedFolders = [
                      ...new Set(
                        items
                          .map((i) => i.context)
                          .filter((c) => c && c !== 'root' && !c.startsWith('privado_'))
                      ),
                    ];
                    const lastActivity = formatDeviceActivity(item.last_seen || item.linked_at);
                    const isCurrent = item.id === currentDeviceId;

                    return (
                      <View
                        style={{
                          flexDirection: 'row',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          backgroundColor: '#004d2b',
                          borderRadius: 10,
                          padding: 12,
                          marginBottom: 8,
                          borderWidth: 1,
                          borderColor: '#0a5c36',
                        }}
                      >
                        <View style={{ flex: 1, marginRight: 10 }}>
                          <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 2 }}>
                            <View style={{ width: 36, height: 36, borderRadius: 18, backgroundColor: colorAvatar(item.name), justifyContent: 'center', alignItems: 'center', marginRight: 10 }}>
                              <Text style={{ color: '#ffffff', fontWeight: 'bold', fontSize: 13 }}>{iniciales(item.name)}</Text>
                            </View>
                            <View style={{ flex: 1 }}>
                              <Text
                                style={{
                                  color: '#f8fafc',
                                  fontSize: 15,
                                  fontWeight: '600',
                                  marginBottom: 2,
                                }}
                              >
                                {item.name || 'Sin nombre'}
                              </Text>
                              <Text style={{ color: '#a7c4b5', fontSize: 12 }}>{etiquetaRol(item.role)}</Text>
                            </View>
                          </View>
                          {isCurrent && (
                            <Text style={{ color: '#4ade80', fontSize: 12, fontWeight: '600' }}>
                              Este dispositivo
                            </Text>
                          )}
                          <Text style={{ color: '#94a3b8', fontSize: 12 }}>
                            Rol: {item.role || '—'}
                          </Text>
                          <Text style={{ color: '#94a3b8', fontSize: 12 }}>
                            Carpetas: {folders || '—'}
                          </Text>
                          {item.role !== 'admin' && sharedFolders.length > 0 && (
                            <View
                              style={{
                                flexDirection: 'row',
                                flexWrap: 'wrap',
                                gap: 6,
                                marginTop: 6,
                                marginBottom: 4,
                              }}
                            >
                              {sharedFolders.map((f) => {
                                const active = allowedList.includes(f);
                                return (
                                  <TouchableOpacity
                                    key={f}
                                    onPress={() => toggleDeviceFolder(item, f)}
                                    style={{
                                      paddingHorizontal: 8,
                                      paddingVertical: 4,
                                      borderRadius: 12,
                                      backgroundColor: active ? '#d4af37' : '#002e1a',
                                      borderWidth: 1,
                                      borderColor: active ? '#d4af37' : '#0a5c36',
                                    }}
                                  >
                                    <Text
                                      style={{
                                        color: active ? '#fff' : '#94a3b8',
                                        fontSize: 11,
                                        fontWeight: '600',
                                      }}
                                    >
                                      {active ? `✓ ${f}` : f}
                                    </Text>
                                  </TouchableOpacity>
                                );
                              })}
                            </View>
                          )}
                          <Text style={{ color: '#94a3b8', fontSize: 12 }}>
                            Última actividad: {lastActivity}
                          </Text>
                        </View>

                        {!isCurrent && (
                          <View style={{ gap: 6, alignItems: 'stretch' }}>
                            <TouchableOpacity
                              onPress={() => confirmRevokeDevice(item)}
                              style={{
                                backgroundColor: '#7f1d1d',
                                borderWidth: 1,
                                borderColor: '#ef4444',
                                borderRadius: 8,
                                paddingVertical: 8,
                                paddingHorizontal: 12,
                                alignItems: 'center',
                              }}
                            >
                              <Text
                                style={{
                                  color: '#f8fafc',
                                  fontSize: 13,
                                  fontWeight: '600',
                                }}
                              >
                                Revocar
                              </Text>
                            </TouchableOpacity>
                            {item.user_id && !isCurrent && (
                              <TouchableOpacity
                                onPress={() => confirmRevokeUser(item)}
                                style={{
                                  backgroundColor: '#450a0a',
                                  borderWidth: 1,
                                  borderColor: '#f87171',
                                  borderRadius: 8,
                                  paddingVertical: 8,
                                  paddingHorizontal: 12,
                                  alignItems: 'center',
                                }}
                              >
                                <Text
                                  style={{
                                    color: '#fecaca',
                                    fontSize: 12,
                                    fontWeight: '600',
                                  }}
                                >
                                  Revocar usuario
                                </Text>
                              </TouchableOpacity>
                            )}
                          </View>
                        )}
                      </View>
                    );
                  }}
                />
               )}

               {usersSinDispositivos.length > 0 && (
                 <View style={{ marginTop: 12, paddingTop: 12, borderTopWidth: 1, borderTopColor: '#2a2a35' }}>
                   <Text style={{ color: '#a0a0b0', fontSize: 12, fontWeight: '600', marginBottom: 8 }}>
                     Sin dispositivos
                   </Text>
                   {usersSinDispositivos.map((u) => (
                     <View
                       key={u.user_id}
                       style={{
                         flexDirection: 'row',
                         alignItems: 'center',
                         justifyContent: 'space-between',
                         backgroundColor: '#1e1e26',
                         borderRadius: 8,
                         paddingVertical: 8,
                         paddingHorizontal: 12,
                         marginBottom: 6,
                       }}
                     >
                       <Text style={{ color: '#e5e5ef', fontSize: 14, flex: 1, marginRight: 8 }}>
                         {u.name}
                       </Text>
                       <TouchableOpacity
                         style={{
                           backgroundColor: '#2d2d3a',
                           borderColor: '#3f3f52',
                           borderWidth: 1,
                           borderRadius: 6,
                           paddingVertical: 6,
                           paddingHorizontal: 12,
                         }}
                         onPress={() => handleReinvite(u)}
                       >
                         <Text style={{ color: '#e5e5ef', fontSize: 13, fontWeight: '600' }}>
                           Reinvitar
                         </Text>
                       </TouchableOpacity>
                     </View>
                   ))}
                 </View>
               )}

               <TouchableOpacity
                 style={[styles.button, { marginTop: 8 }]}
                 onPress={() => setDevicesModal(false)}
               >
                 <Text style={styles.buttonText}>Cerrar</Text>
               </TouchableOpacity>
             </View>
           </View>
         </Modal>
       )}

      {shareFolderName && (
        <Modal visible={true} transparent={true} animationType="slide">
          <View style={{flex: 1, justifyContent: 'center', backgroundColor: 'rgba(0,0,0,0.5)', padding: 20}}>
            <View style={{backgroundColor: 'white', padding: 20, borderRadius: 10, maxHeight: '80%'}}>
              <Text style={{fontSize: 18, fontWeight: 'bold', marginBottom: 15}}>Compartir carpeta: {shareFolderName}</Text>
              <ScrollView>
                {shareUsers.filter(u => u.user_id !== myUserId && u.role !== 'admin').map(user => {
                  const isShared = foldersMeta[shareFolderName]?.shared_with && foldersMeta[shareFolderName].shared_with.includes(user.user_id);
                  return (
                    <View key={user.user_id} style={{flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: '#eee'}}>
                      <Text>{user.name || user.username || user.email}</Text>
                      <TouchableOpacity onPress={() => toggleShareUser(user.user_id, isShared)} style={{padding: 6, backgroundColor: isShared ? '#e74c3c' : '#2ecc71', borderRadius: 5}}>
                        <Text style={{color: 'white'}}>{isShared ? 'Compartido' : 'Sin acceso'}</Text>
                      </TouchableOpacity>
                    </View>
                  );
                })}
              </ScrollView>
              <TouchableOpacity onPress={() => setShareFolderName(null)} style={{marginTop: 15, padding: 10, backgroundColor: '#333', borderRadius: 5, alignItems: 'center'}}>
                <Text style={{color: 'white'}}>Cerrar</Text>
              </TouchableOpacity>
            </View>
          </View>
        </Modal>
      )}

       {/* Modal de nueva carpeta */}
       {newFolderModal && (
            <Modal visible={true} transparent={true} animationType="fade">
               <View style={styles.modalBg}>
                    <View style={styles.promptCard}>
                        <Text style={styles.promptTitle}>Nueva carpeta</Text>
                        <Text style={styles.promptSub}>Enter the name of the new folder to organize your files.</Text>
                        
                        <TextInput 
                            style={[styles.input, {marginVertical: 20, width: '100%'}]} 
                            placeholder="Nombre de la carpeta" 
                            placeholderTextColor="#64748b" 
                            value={newFolderName} 
                            onChangeText={setNewFolderName} 
                            autoCapitalize="none"
                            autoFocus={true}
                        />

                        <View style={{flexDirection:'row', gap: 10}}>
                            <TouchableOpacity style={[styles.button, {flex:1, backgroundColor:'#0a5c36'}, creatingFolder && {opacity: 0.4}]} onPress={() => {setNewFolderModal(false); setNewFolderName('');}} disabled={creatingFolder}>
                                <Text style={styles.buttonText}>Cancelar</Text>
                            </TouchableOpacity>
                            <TouchableOpacity 
                                style={[styles.button, {flex:1}, (!newFolderName.trim() || creatingFolder) && styles.buttonDisabled]} 
                                onPress={handleCreateFolder}
                                disabled={!newFolderName.trim() || creatingFolder}
                            >
                                {creatingFolder ? <ActivityIndicator size="small" color="#fff" /> : <Text style={styles.buttonText}>Crear</Text>}
                            </TouchableOpacity>
                        </View>
                    </View>
               </View>
            </Modal>
       )}

       {/* Share Intent Modal */}
       {showShareModal && (
            <Modal visible={true} transparent={true} animationType="slide" onRequestClose={() => { setShowShareModal(false); resetShareIntent(); }}>
               <View style={[styles.modalBg, { justifyContent: 'flex-end' }]}>
                    <View style={[styles.promptCard, { maxWidth: undefined, width: '100%', maxHeight: height * 0.85, borderTopLeftRadius: 20, borderTopRightRadius: 20, borderBottomLeftRadius: 0, borderBottomRightRadius: 0, paddingBottom: Math.max(insets.bottom, 16) }]}>
                        <Text style={styles.promptTitle}>📥 Save Shared Files</Text>
                        <Text style={styles.promptSub}>Choose a folder destination in your Vault.</Text>

                        {/* File previews with date editors */}
                        {shareFiles && shareFiles.length > 0 && (
                            <View style={{ maxHeight: 180, width: '100%', marginVertical: 10 }}>
                                <ScrollView nestedScrollEnabled={true}>
                                    {shareFiles.map((file, idx) => (
                                        <View key={idx} style={{ backgroundColor: '#004d2b', padding: 10, borderRadius: 8, marginBottom: 8, width: '100%' }}>
                                            <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 8 }}>
                                                {file.mimeType?.startsWith('image') && file.path ? (
                                                    <Image source={{ uri: file.path }} style={{ width: 32, height: 32, borderRadius: 4, marginRight: 10 }} />
                                                ) : (
                                                    <MaterialCommunityIcons name="file-document" size={32} color="#94a3b8" style={{ marginRight: 10 }} />
                                                )}
                                                <View style={{ flex: 1 }}>
                                                    <Text style={{ color: '#fff', fontSize: 12 }} numberOfLines={1}>
                                                        {file.fileName || (file.path ? file.path.split('/').pop() : `shared_${Date.now()}.bin`)}
                                                    </Text>
                                                    {file.contentDate && (
                                                        <Text style={{ color: '#10b981', fontSize: 10, marginTop: 2 }}>
                                                            📅 {file.contentDate}
                                                        </Text>
                                                    )}
                                                    {file.gpsLat != null && file.gpsLon != null && (
                                                        <Text style={{ color: '#38bdf8', fontSize: 10, marginTop: 1 }}>
                                                            📍 GPS: {file.gpsLat.toFixed(4)}, {file.gpsLon.toFixed(4)}
                                                        </Text>
                                                    )}
                                                    {!file.contentDate && (file.gpsLat == null || file.gpsLon == null) && (
                                                        <Text style={{ color: '#d97706', fontSize: 10, marginTop: 1 }}>
                                                            Sin fecha ni ubicacion en el origen: se guardara con la fecha de subida.
                                                        </Text>
                                                    )}
                                                </View>
                                            </View>
                                            <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                                                <MaterialCommunityIcons name="calendar-edit" size={16} color="#64748b" style={{ marginRight: 5 }} />
                                                <TextInput 
                                                    style={{ flex: 1, backgroundColor: '#002e1a', color: '#fff', fontSize: 12, paddingHorizontal: 10, paddingVertical: 6, borderRadius: 6, borderWidth: 1, borderColor: '#0a5c36' }}
                                                    placeholder="Fecha (YYYY-MM-DD HH:MM:SS)"
                                                    placeholderTextColor="#475569"
                                                    value={file.customDate}
                                                    onChangeText={(txt) => setShareFiles(prev => prev.map((f, i) => i === idx ? { ...f, customDate: txt } : f))}
                                                />
                                                <TouchableOpacity onPress={() => setShareFiles(prev => prev.map((f, i) => i === idx ? { ...f, customDate: '' } : f))} style={{ padding: 6, marginLeft: 5 }}>
                                                    <MaterialCommunityIcons name="close-circle" size={16} color="#ef4444" />
                                                </TouchableOpacity>
                                            </View>
                                        </View>
                                    ))}
                                </ScrollView>
                            </View>
                        )}

                        <Text style={{ color: '#94a3b8', fontSize: 12, fontWeight: 'bold', alignSelf: 'flex-start', marginBottom: 8 }}>Destination Folder:</Text>

                        {/* List folders */}
                        <View style={{ maxHeight: 150, width: '100%', marginBottom: 15 }}>
                            <FlatList 
                                data={['root', ...new Set(items.map(i => i.context && i.context !== 'root' ? i.context : null).filter(f => f !== null))]}
                                keyExtractor={(f) => f}
                                style={{ width: '100%' }}
                                renderItem={({ item: f }) => (
                                    <TouchableOpacity 
                                        style={{
                                            padding: 12,
                                            backgroundColor: selectedShareFolder === f ? '#1e3a8a' : '#004d2b',
                                            borderRadius: 8,
                                            marginBottom: 6,
                                            flexDirection: 'row',
                                            alignItems: 'center',
                                            borderWidth: 1,
                                            borderColor: selectedShareFolder === f ? '#d4af37' : '#0a5c36'
                                        }}
                                        onPress={() => setSelectedShareFolder(f)}
                                    >
                                        <MaterialCommunityIcons 
                                            name={f === 'root' ? 'calendar-clock' : 'folder-outline'} 
                                            size={18} 
                                            color={selectedShareFolder === f ? '#d4af37' : '#94a3b8'} 
                                            style={{ marginRight: 10 }}
                                        />
                                        <Text style={{ color: '#fff', fontWeight: selectedShareFolder === f ? 'bold' : 'normal', fontSize: 13 }}>
                                            {f === 'root' ? 'Timeline (Default)' : f}
                                        </Text>
                                    </TouchableOpacity>
                                )}
                            />
                        </View>

                        {/* Progress Bar inside modal */}
                        {shareUploadState.active && (
                            <View style={{ width: '100%', marginBottom: 15, backgroundColor: '#002e1a', padding: 12, borderRadius: 8, borderWidth: 1, borderColor: '#0a5c36' }}>
                                <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                                    <Text style={{ color: '#fff', fontSize: 12, fontWeight: 'bold', flex: 1, marginRight: 8 }} numberOfLines={1} ellipsizeMode="middle">
                                        ({shareUploadState.current}/{shareUploadState.total}) {shareUploadState.currentFileName || 'Archivo'}
                                    </Text>
                                    <TouchableOpacity
                                        onPress={() => {
                                            if (activeShareUploadCancelRef.current) {
                                                activeShareUploadCancelRef.current();
                                            }
                                        }}
                                        style={{ backgroundColor: '#ef4444', borderRadius: 4, paddingHorizontal: 8, paddingVertical: 2 }}
                                    >
                                        <Text style={{ color: '#fff', fontSize: 11, fontWeight: 'bold' }}>✕ Cancelar</Text>
                                    </TouchableOpacity>
                                </View>
                                <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                                    <Text style={{ color: '#94a3b8', fontSize: 11 }}>{shareUploadState.statusText || 'Subiendo...'}</Text>
                                    <Text style={{ color: '#d4af37', fontSize: 12, fontWeight: 'bold' }}>
                                        {shareUploadState.overallPercent || shareUploadState.filePercent || 0}%
                                    </Text>
                                </View>
                                <View style={{ height: 6, backgroundColor: '#0a5c36', borderRadius: 3, overflow: 'hidden' }}>
                                    <View style={{ width: `${Math.min(100, Math.max(0, shareUploadState.overallPercent || shareUploadState.filePercent || 0))}%`, height: '100%', backgroundColor: '#d4af37' }} />
                                </View>
                                <Text style={{ color: '#94a3b8', fontSize: 10, marginTop: 5 }}>
                                    {formatBytes(shareUploadState.fileLoadedBytes)} de {formatBytes(shareUploadState.fileTotalBytes)} ({shareUploadState.filePercent}%)
                                    {shareUploadState.total > 1 && shareUploadState.totalBatchBytes > 0 ? ` • Total: ${formatBytes(shareUploadState.totalLoadedBytes)} de ${formatBytes(shareUploadState.totalBatchBytes)}` : ''}
                                </Text>
                            </View>
                        )}

                        {/* Action buttons */}
                        <View style={{ flexDirection: 'row', gap: 10, width: '100%' }}>
                            <TouchableOpacity 
                                style={[styles.button, { flex: 1, backgroundColor: '#0a5c36' }]} 
                                onPress={() => { setShowShareModal(false); resetShareIntent(); }}
                                disabled={shareUploadState.active}
                            >
                                <Text style={styles.buttonText}>Cancelar</Text>
                            </TouchableOpacity>
                            <TouchableOpacity 
                                style={[styles.button, { flex: 1 }]} 
                                onPress={handleShareUpload}
                                disabled={shareUploadState.active}
                            >
                                <Text style={styles.buttonText}>Subir</Text>
                            </TouchableOpacity>
                        </View>
                    </View>
               </View>
            </Modal>
       )}

        {/* Custom Gallery Picker Modal */}
        <Modal visible={galleryVisible} animationType="slide" onRequestClose={() => { setGalleryVisible(false); setUploadTargetFolder(null); }}>
          <View style={{ flex: 1, backgroundColor: '#002e1a', paddingTop: insets.top, paddingBottom: insets.bottom }}>
            <View style={styles.galleryHeader}>
              <TouchableOpacity onPress={() => { setGalleryVisible(false); setUploadTargetFolder(null); }} style={{ padding: 10 }}>
                <MaterialCommunityIcons name="close" size={24} color="#fff" />
              </TouchableOpacity>
              <Text style={{ color: '#fff', fontSize: 18, fontWeight: 'bold' }}>Seleccionar archivos</Text>
              <TouchableOpacity 
                onPress={handleConfirmGallerySelection} 
                style={{ padding: 10, opacity: selectedGalleryIds.size > 0 ? 1 : 0.5 }}
                disabled={selectedGalleryIds.size === 0}
              >
                <Text style={{ color: '#d4af37', fontSize: 16, fontWeight: 'bold' }}>
                  Add {selectedGalleryIds.size > 0 ? `(${selectedGalleryIds.size})` : ''}
                </Text>
              </TouchableOpacity>
            </View>
            <FlatList
              data={galleryAssets}
              keyExtractor={(item) => item.id}
              numColumns={3}
              renderItem={({ item }) => {
                const isSelected = selectedGalleryIds.has(item.id);
                return (
                  <TouchableOpacity 
                    style={{ width: Dimensions.get('window').width / 3, height: Dimensions.get('window').width / 3, padding: 1 }}
                    onPress={() => toggleGalleryAsset(item.id)}
                  >
                    <Image source={{ uri: item.uri }} style={{ width: '100%', height: '100%', backgroundColor: '#004d2b' }} />
                    {item.mediaType === 'video' && (
                      <View style={{ position: 'absolute', bottom: 5, right: 5, backgroundColor: 'rgba(0,0,0,0.6)', paddingHorizontal: 4, borderRadius: 4 }}>
                        <Text style={{ color: '#fff', fontSize: 10 }}>{Math.round(item.duration)}s</Text>
                      </View>
                    )}
                    {isSelected && (
                      <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(212, 175, 55, 0.4)', borderWidth: 3, borderColor: '#d4af37', justifyContent: 'center', alignItems: 'center' }}>
                        <MaterialCommunityIcons name="check-circle" size={32} color="#fff" />
                      </View>
                    )}
                  </TouchableOpacity>
                );
              }}
              onEndReached={() => loadGallery(true)}
              onEndReachedThreshold={0.5}
              ListFooterComponent={galleryLoading ? <ActivityIndicator size="large" color="#d4af37" style={{ margin: 20 }} /> : null}
            />
          </View>
        </Modal>

        {/* In-App Update Modal */}
        {updateModalVisible && updateInfo && (
          <Modal visible={true} transparent={true} animationType="slide" onRequestClose={() => !updateDownloadState.downloading && setUpdateModalVisible(false)}>
            <View style={styles.modalBg}>
              <View style={[styles.promptCard, { maxWidth: 400, width: '90%', padding: 22 }]}>
                <View style={{ flexDirection: 'row', alignItems: 'center', marginBottom: 12 }}>
                  <View style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: '#1e3a8a', justifyContent: 'center', alignItems: 'center', marginRight: 12 }}>
                    <MaterialCommunityIcons name="rocket-launch" size={24} color="#38bdf8" />
                  </View>
                  <View style={{ flex: 1 }}>
                    <Text style={{ color: '#fff', fontSize: 18, fontWeight: 'bold' }}>Nueva versión disponible</Text>
                    <Text style={{ color: '#38bdf8', fontSize: 13, fontWeight: '600' }}>
                      {updateInfo.latestVersion} (Actual: v{APP_VERSION})
                    </Text>
                  </View>
                </View>

                {updateInfo.apkSize > 0 && (
                  <Text style={{ color: '#94a3b8', fontSize: 12, marginBottom: 10 }}>
                    Tamaño del archivo: {formatBytes(updateInfo.apkSize)}
                  </Text>
                )}

                {/* Release notes scroll */}
                <Text style={{ color: '#cbd5e1', fontSize: 12, fontWeight: 'bold', textTransform: 'uppercase', marginBottom: 6 }}>
                  Novedades del parche:
                </Text>
                <ScrollView style={{ maxHeight: 160, backgroundColor: '#002e1a', padding: 12, borderRadius: 8, borderWidth: 1, borderColor: '#0a5c36', marginBottom: 18 }}>
                  <Text style={{ color: '#94a3b8', fontSize: 13, lineHeight: 18 }}>
                    {updateInfo.releaseNotes}
                  </Text>
                </ScrollView>

                {/* Download progress UI */}
                {updateDownloadState.downloading && (
                  <View style={{ marginBottom: 16 }}>
                    <View style={{ flexDirection: 'row', justifyContent: 'space-between', marginBottom: 6 }}>
                      <Text style={{ color: '#38bdf8', fontSize: 13, fontWeight: '600' }}>Descargando APK...</Text>
                      <Text style={{ color: '#fff', fontSize: 13, fontWeight: 'bold' }}>{updateDownloadState.percent}%</Text>
                    </View>
                    <View style={styles.progressBarBg}>
                      <View style={[styles.progressBarFill, { width: `${updateDownloadState.percent}%`, backgroundColor: '#38bdf8' }]} />
                    </View>
                    <Text style={{ color: '#64748b', fontSize: 11, textAlign: 'center', marginTop: 4 }}>
                      {formatBytes(updateDownloadState.downloadedBytes)} de {formatBytes(updateDownloadState.totalBytes)}
                    </Text>
                  </View>
                )}

                {/* Download Completed UI */}
                {updateDownloadState.downloadedUri && (
                  <View style={{ backgroundColor: '#064e3b', padding: 12, borderRadius: 8, marginBottom: 16, borderWidth: 1, borderColor: '#059669' }}>
                    <Text style={{ color: '#34d399', fontSize: 13, fontWeight: '600', textAlign: 'center' }}>
                      APK descargado correctamente. Pulsa "Instalar ahora" para continuar.
                    </Text>
                  </View>
                )}

                {/* Error message if any */}
                {updateDownloadState.error && (
                  <View style={{ backgroundColor: '#450a0a', padding: 10, borderRadius: 8, marginBottom: 16, borderWidth: 1, borderColor: '#dc2626' }}>
                    <Text style={{ color: '#f87171', fontSize: 12, textAlign: 'center' }}>
                      Error: {updateDownloadState.error}
                    </Text>
                  </View>
                )}

                {/* Action buttons */}
                <View style={{ flexDirection: 'row', gap: 10 }}>
                  {updateDownloadState.downloading ? (
                    <TouchableOpacity 
                      style={[styles.button, { flex: 1, backgroundColor: '#ef4444' }]} 
                      onPress={handleCancelUpdateDownload}
                    >
                      <Text style={styles.buttonText}>Cancelar</Text>
                    </TouchableOpacity>
                  ) : updateDownloadState.downloadedUri ? (
                    <>
                      <TouchableOpacity 
                        style={[styles.button, { flex: 1, backgroundColor: '#0a5c36' }]} 
                        onPress={() => setUpdateModalVisible(false)}
                        disabled={isInstalling}
                      >
                        <Text style={styles.buttonText}>Cerrar</Text>
                      </TouchableOpacity>
                      <TouchableOpacity 
                        style={[styles.button, { flex: 1, backgroundColor: '#10b981', opacity: isInstalling ? 0.7 : 1 }]} 
                        onPress={() => handleInstallUpdate()}
                        disabled={isInstalling}
                      >
                        {isInstalling ? (
                          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'center' }}>
                            <ActivityIndicator size="small" color="#fff" style={{ marginRight: 6 }} />
                            <Text style={styles.buttonText}>Instalando...</Text>
                          </View>
                        ) : (
                          <Text style={styles.buttonText}>Instalar ahora</Text>
                        )}
                      </TouchableOpacity>
                    </>
                  ) : (
                    <>
                      <TouchableOpacity 
                        style={[styles.button, { flex: 1, backgroundColor: '#0a5c36' }]} 
                        onPress={() => setUpdateModalVisible(false)}
                      >
                        <Text style={styles.buttonText}>Más tarde</Text>
                      </TouchableOpacity>
                      <TouchableOpacity 
                        style={[styles.button, { flex: 1, backgroundColor: '#d4af37' }]} 
                        onPress={handleStartDownloadUpdate}
                      >
                        <Text style={styles.buttonText}>Actualizar</Text>
                      </TouchableOpacity>
                    </>
                  )}
                </View>
              </View>
            </View>
          </Modal>
        )}

    </View>
  );
}

function getMapHtml(zoomTopPx, tileTemplate, maxZoom) {
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body { width: 100%; height: 100%; overflow: hidden; background: #002e1a; font-family: -apple-system, BlinkMacSystemFont, sans-serif; }
  #map { position: relative; width: 100%; height: 100%; overflow: hidden; touch-action: none; user-select: none; background: #002e1a; }
  #stage { position: absolute; inset: 0; transform-origin: 0 0; will-change: transform; }
  #tiles, #markers { position: absolute; inset: 0; }
  .tile { position: absolute; width: 256px; height: 256px; pointer-events: none; user-select: none; -webkit-user-drag: none; }
  .pin {
    position: absolute;
    width: 48px;
    height: 48px;
    margin-left: -24px;
    margin-top: -54px;
    border-radius: 12px;
    border: 2.5px solid #d4af37;
    background: #004d2b;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.55);
    cursor: pointer;
    overflow: visible;
  }
  .pin-inner {
    width: 100%;
    height: 100%;
    border-radius: 9px;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    background: #004d2b;
  }
  .pin-img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
    pointer-events: none;
  }
  .pin-dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    background: #d4af37;
  }
  .pin-tip {
    position: absolute;
    left: 50%;
    bottom: -8px;
    margin-left: -6px;
    width: 0;
    height: 0;
    border-left: 6px solid transparent;
    border-right: 6px solid transparent;
    border-top: 8px solid #d4af37;
  }
  .pin-count {
    position: absolute;
    top: -8px;
    right: -8px;
    min-width: 22px;
    height: 22px;
    padding: 0 5px;
    border-radius: 11px;
    background: #d4af37;
    color: #002e1a;
    border: 1.5px solid #002e1a;
    font-size: 11px;
    font-weight: 800;
    line-height: 19px;
    text-align: center;
    pointer-events: none;
  }
  #controls {
    position: absolute;
    top: ${zoomTopPx}px;
    right: 12px;
    z-index: 30;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .zbtn {
    width: 40px;
    height: 40px;
    border-radius: 20px;
    border: 1.5px solid #d4af37;
    background: #002e1a;
    color: #fff;
    font-size: 22px;
    font-weight: 700;
    line-height: 36px;
    text-align: center;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.45);
    cursor: pointer;
  }
  .zbtn:active { background: #004d2b; }
</style>
</head>
<body>
<div id="map">
  <div id="stage">
    <div id="tiles"></div>
    <div id="markers"></div>
  </div>
  <div id="controls">
    <button id="btn-plus" class="zbtn" type="button">+</button>
    <button id="btn-minus" class="zbtn" type="button">-</button>
  </div>
</div>
<script>
(function() {
  var MIN_ZOOM = 2;
  var MAX_ZOOM = ${JSON.stringify(maxZoom)};
  var TILE_TEMPLATE = ${JSON.stringify(tileTemplate)};
  var TILE_SIZE = 256;
  var CELL_SIZE = 72;

  var mapEl = document.getElementById('map');
  var stageEl = document.getElementById('stage');
  var tilesEl = document.getElementById('tiles');
  var markersEl = document.getElementById('markers');
  var controlsEl = document.getElementById('controls');
  var btnPlus = document.getElementById('btn-plus');
  var btnMinus = document.getElementById('btn-minus');

  var zoom = 3;
  var centerX = 0;
  var centerY = 0;
  var tileCache = {};
  var pinCache = {};
  var initialized = false;
  var hasFitted = false;
  var lastFitRequest = 0;

  var pointers = {};
  var pointerOrder = [];
  var isDragging = false;
  var dragMoved = false;
  var lastPanX = 0;
  var lastPanY = 0;

  var isPinching = false;
  var pinchStartDist = 1;
  var pinchStartMidX = 0;
  var pinchStartMidY = 0;
  var pinchStartZoom = 3;
  var pinchStartCenterX = 0;
  var pinchStartCenterY = 0;
  var pinchScale = 1;
  var pinchCurMidX = 0;
  var pinchCurMidY = 0;
  var gestureActive = false;

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function worldSize(z) {
    return TILE_SIZE * Math.pow(2, z);
  }

  function wrapX(x, z) {
    var ws = worldSize(z);
    return ((x % ws) + ws) % ws;
  }

  function clampY(y, z) {
    var ws = worldSize(z);
    return clamp(y, 0, ws);
  }

  function latLonToWorld(lat, lon, z) {
    var cLat = clamp(lat, -85.05112878, 85.05112878);
    var sin = Math.sin((cLat * Math.PI) / 180);
    var ws = worldSize(z);
    var x = ((lon + 180) / 360) * ws;
    var y = (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * ws;
    return { x: x, y: y };
  }

  function getViewport() {
    return {
      w: mapEl.clientWidth || window.innerWidth || 360,
      h: mapEl.clientHeight || window.innerHeight || 640
    };
  }

  function postMsg(obj) {
    if (window.ReactNativeWebView && window.ReactNativeWebView.postMessage) {
      window.ReactNativeWebView.postMessage(JSON.stringify(obj));
    }
  }

  function getData() {
    return Array.isArray(window.mapData) ? window.mapData : [];
  }

  function fitBounds() {
    var data = getData();
    var vp = getViewport();
    if (data.length === 0) {
      zoom = 3;
      var def = latLonToWorld(40.4168, -3.7038, zoom);
      centerX = def.x;
      centerY = def.y;
      return;
    }
    if (data.length === 1) {
      zoom = 13;
      var one = latLonToWorld(data[0].lat, data[0].lon, zoom);
      centerX = wrapX(one.x, zoom);
      centerY = clampY(one.y, zoom);
      hasFitted = true;
      return;
    }
    var minLat = Infinity, maxLat = -Infinity;
    var minLon = Infinity, maxLon = -Infinity;
    for (var i = 0; i < data.length; i++) {
      var d = data[i];
      if (d.lat < minLat) minLat = d.lat;
      if (d.lat > maxLat) maxLat = d.lat;
      if (d.lon < minLon) minLon = d.lon;
      if (d.lon > maxLon) maxLon = d.lon;
    }
    var padW = Math.max(vp.w - 80, 120);
    var padH = Math.max(vp.h - 180, 120);
    var bestZ = MIN_ZOOM;
    var maxFitZ = 15;
    for (var z = maxFitZ; z >= MIN_ZOOM; z--) {
      var tl = latLonToWorld(maxLat, minLon, z);
      var br = latLonToWorld(minLat, maxLon, z);
      if (Math.abs(br.x - tl.x) <= padW && Math.abs(br.y - tl.y) <= padH) {
        bestZ = z;
        break;
      }
    }
    zoom = bestZ;
    var pTL = latLonToWorld(maxLat, minLon, zoom);
    var pBR = latLonToWorld(minLat, maxLon, zoom);
    centerX = wrapX((pTL.x + pBR.x) / 2, zoom);
    centerY = clampY((pTL.y + pBR.y) / 2, zoom);
    hasFitted = true;
  }

  function renderTiles(vp) {
    var left = centerX - vp.w / 2;
    var top = centerY - vp.h / 2;
    var minTx = Math.floor(left / TILE_SIZE);
    var maxTx = Math.floor((left + vp.w) / TILE_SIZE);
    var minTy = Math.floor(top / TILE_SIZE);
    var maxTy = Math.floor((top + vp.h) / TILE_SIZE);
    var maxTile = Math.pow(2, zoom);
    var needed = {};

    for (var ty = minTy; ty <= maxTy; ty++) {
      if (ty < 0 || ty >= maxTile) continue;
      for (var tx = minTx; tx <= maxTx; tx++) {
        var wtx = ((tx % maxTile) + maxTile) % maxTile;
        var key = zoom + '/' + tx + '/' + ty;
        needed[key] = true;
        var img = tileCache[key];
        if (!img) {
          img = document.createElement('img');
          img.className = 'tile';
          img.decoding = 'async';
          img.src = TILE_TEMPLATE.replace('{z}', zoom).replace('{x}', wtx).replace('{y}', ty);
          tileCache[key] = img;
          tilesEl.appendChild(img);
        }
        img.style.left = Math.round(tx * TILE_SIZE - left) + 'px';
        img.style.top = Math.round(ty * TILE_SIZE - top) + 'px';
      }
    }

    var keys = Object.keys(tileCache);
    for (var k = 0; k < keys.length; k++) {
      var tk = keys[k];
      if (!needed[tk]) {
        if (tileCache[tk].parentNode) {
          tileCache[tk].parentNode.removeChild(tileCache[tk]);
        }
        delete tileCache[tk];
      }
    }
  }

  function renderClusters(vp) {
    var data = getData();
    var left = centerX - vp.w / 2;
    var top = centerY - vp.h / 2;
    var ws = worldSize(zoom);
    var cells = {};
    var cellKeys = [];

    for (var i = 0; i < data.length; i++) {
      var d = data[i];
      var p = latLonToWorld(d.lat, d.lon, zoom);
      var sx = p.x - left;
      if (sx < -ws / 2) sx += ws;
      if (sx > ws / 2) sx -= ws;
      var gx = Math.floor((p.x) / CELL_SIZE);
      var gy = Math.floor(p.y / CELL_SIZE);
      var ck = zoom + ':' + gx + ':' + gy;
      var cl = cells[ck];
      if (!cl) {
        cl = { sumX: 0, sumY: 0, count: 0, ids: [], thumb: '', cx: 0, cy: 0 };
        cells[ck] = cl;
        cellKeys.push(ck);
      }
      cl.sumX += sx;
      cl.sumY += (p.y - top);
      cl.count += 1;
      cl.ids.push(d.id);
      if (!cl.thumb && d.thumb) {
        cl.thumb = d.thumb;
      }
    }

    var activeKeys = {};
    for (var j = 0; j < cellKeys.length; j++) {
      var key = cellKeys[j];
      var c = cells[key];
      var cx = c.sumX / c.count;
      var cy = c.sumY / c.count;
      c.cx = cx;
      c.cy = cy;

      if (cx < -CELL_SIZE || cx > vp.w + CELL_SIZE || cy < -CELL_SIZE || cy > vp.h + CELL_SIZE) {
        continue;
      }
      activeKeys[key] = true;

      var entry = pinCache[key];
      if (!entry) {
        var pin = document.createElement('div');
        pin.className = 'pin';
        
        var inner = document.createElement('div');
        inner.className = 'pin-inner';
        pin.appendChild(inner);

        var tip = document.createElement('div');
        tip.className = 'pin-tip';
        pin.appendChild(tip);

        var badge = document.createElement('div');
        badge.className = 'pin-count';
        pin.appendChild(badge);

        entry = { pin: pin, inner: inner, badge: badge, img: null, dot: null, thumb: '', ids: [] };
        
        (function(entry) {
          pin.addEventListener('click', function(ev) {
            ev.stopPropagation();
            if (typeof dragMoved !== 'undefined' && dragMoved) return;
            postMsg({ type: 'place', ids: entry.ids });
          });
        })(entry);

        pinCache[key] = entry;
        markersEl.appendChild(pin);
      }

      entry.ids = c.ids;
      entry.pin.style.left = Math.round(c.cx) + 'px';
      entry.pin.style.top = Math.round(c.cy) + 'px';

      var badgeText = String(c.count);
      if (entry.badge.textContent !== badgeText) {
        entry.badge.textContent = badgeText;
      }

      if (c.thumb) {
        if (entry.dot) {
          entry.inner.removeChild(entry.dot);
          entry.dot = null;
        }
        if (!entry.img) {
          var im = document.createElement('img');
          im.className = 'pin-img';
          im.decoding = 'async';
          im.onerror = function() {
            this.style.display = 'none';
          };
          entry.img = im;
          entry.inner.appendChild(im);
        }
        if (entry.thumb !== c.thumb) {
          entry.thumb = c.thumb;
          entry.img.style.display = '';
          entry.img.src = c.thumb;
        }
      } else {
        if (entry.img) {
          entry.inner.removeChild(entry.img);
          entry.img = null;
          entry.thumb = '';
        }
        if (!entry.dot) {
          var dot = document.createElement('div');
          dot.className = 'pin-dot';
          entry.dot = dot;
          entry.inner.appendChild(dot);
        }
      }
    }

    var cachedKeys = Object.keys(pinCache);
    for (var k = 0; k < cachedKeys.length; k++) {
      var rk = cachedKeys[k];
      if (!activeKeys[rk]) {
        markersEl.removeChild(pinCache[rk].pin);
        delete pinCache[rk];
      }
    }
  }

  function render() {
    var vp = getViewport();
    renderTiles(vp);
    renderClusters(vp);
  }

  function emitZone() {
    var data = getData();
    var vp = getViewport();
    var left = centerX - vp.w / 2;
    var top = centerY - vp.h / 2;
    var ws = worldSize(zoom);
    var visibleIds = [];
    for (var i = 0; i < data.length; i++) {
      var d = data[i];
      var p = latLonToWorld(d.lat, d.lon, zoom);
      var sx = p.x - left;
      if (sx < -ws / 2) sx += ws;
      if (sx > ws / 2) sx -= ws;
      var sy = p.y - top;
      if (sx >= 0 && sx <= vp.w && sy >= 0 && sy <= vp.h) {
        visibleIds.push(d.id);
      }
    }
    postMsg({ type: 'zone', ids: visibleIds });
  }

  function zoomBy(delta) {
    var nextZoom = clamp(zoom + delta, MIN_ZOOM, MAX_ZOOM);
    if (nextZoom === zoom) return;
    var factor = Math.pow(2, nextZoom - zoom);
    centerX = wrapX(centerX * factor, nextZoom);
    centerY = clampY(centerY * factor, nextZoom);
    zoom = nextZoom;
    render();
    emitZone();
  }

  function getTwoPointers() {
    var p1 = pointers[pointerOrder[0]];
    var p2 = pointers[pointerOrder[1]];
    var dx = p2.x - p1.x;
    var dy = p2.y - p1.y;
    return {
      dist: Math.max(Math.sqrt(dx * dx + dy * dy), 1),
      midX: (p1.x + p2.x) / 2,
      midY: (p1.y + p2.y) / 2
    };
  }

  function beginPinch() {
    var g = getTwoPointers();
    isPinching = true;
    isDragging = false;
    dragMoved = true;
    gestureActive = true;
    pinchStartDist = g.dist;
    pinchStartMidX = g.midX;
    pinchStartMidY = g.midY;
    pinchCurMidX = g.midX;
    pinchCurMidY = g.midY;
    pinchStartZoom = zoom;
    pinchStartCenterX = centerX;
    pinchStartCenterY = centerY;
    pinchScale = 1;
  }

  function commitPinch() {
    if (!isPinching) return;
    var vp = getViewport();
    var origScreenX = (vp.w / 2 - pinchCurMidX) / pinchScale + pinchStartMidX;
    var origScreenY = (vp.h / 2 - pinchCurMidY) / pinchScale + pinchStartMidY;
    var worldX = pinchStartCenterX + (origScreenX - vp.w / 2);
    var worldY = pinchStartCenterY + (origScreenY - vp.h / 2);
    var targetZoom = clamp(
      Math.round(pinchStartZoom + Math.log(pinchScale) / Math.LN2),
      MIN_ZOOM,
      MAX_ZOOM
    );
    var factor = Math.pow(2, targetZoom - pinchStartZoom);
    zoom = targetZoom;
    centerX = wrapX(worldX * factor, zoom);
    centerY = clampY(worldY * factor, zoom);
    isPinching = false;
    stageEl.style.transform = '';
    render();
  }

  function bindEvents() {
    controlsEl.addEventListener('pointerdown', function(e) {
      e.stopPropagation();
    });
    btnPlus.addEventListener('click', function(e) {
      e.stopPropagation();
      zoomBy(1);
    });
    btnMinus.addEventListener('click', function(e) {
      e.stopPropagation();
      zoomBy(-1);
    });

    mapEl.addEventListener('pointerdown', function(e) {
      if (e.target && e.target.closest && e.target.closest('#controls')) return;
      pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
      if (pointerOrder.indexOf(e.pointerId) === -1) {
        pointerOrder.push(e.pointerId);
      }
      if (pointerOrder.length === 1) {
        isDragging = true;
        dragMoved = false;
        gestureActive = false;
        lastPanX = e.clientX;
        lastPanY = e.clientY;
      } else if (pointerOrder.length === 2) {
        beginPinch();
      }
    });

    window.addEventListener('pointermove', function(e) {
      if (!pointers[e.pointerId]) return;
      pointers[e.pointerId] = { x: e.clientX, y: e.clientY };
      if (isPinching && pointerOrder.length >= 2) {
        var g = getTwoPointers();
        var rawScale = g.dist / pinchStartDist;
        var minScale = Math.pow(2, MIN_ZOOM - pinchStartZoom - 0.3);
        var maxScale = Math.pow(2, MAX_ZOOM - pinchStartZoom + 0.3);
        pinchScale = clamp(rawScale, minScale, maxScale);
        pinchCurMidX = g.midX;
        pinchCurMidY = g.midY;
        var tx = pinchCurMidX - pinchStartMidX * pinchScale;
        var ty = pinchCurMidY - pinchStartMidY * pinchScale;
        stageEl.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + pinchScale + ')';
      } else if (isDragging && pointerOrder.length === 1) {
        var dx = e.clientX - lastPanX;
        var dy = e.clientY - lastPanY;
        if (!dragMoved && (Math.abs(dx) > 4 || Math.abs(dy) > 4)) {
          dragMoved = true;
          gestureActive = true;
        }
        if (dragMoved) {
          centerX = wrapX(centerX - dx, zoom);
          centerY = clampY(centerY - dy, zoom);
          lastPanX = e.clientX;
          lastPanY = e.clientY;
          render();
        }
      }
    });

    function onPointerEnd(e) {
      if (!pointers[e.pointerId]) return;
      delete pointers[e.pointerId];
      var idx = pointerOrder.indexOf(e.pointerId);
      if (idx !== -1) pointerOrder.splice(idx, 1);

      if (isPinching && pointerOrder.length < 2) {
        commitPinch();
        if (pointerOrder.length === 1) {
          var rem = pointers[pointerOrder[0]];
          isDragging = true;
          lastPanX = rem.x;
          lastPanY = rem.y;
        }
      }

      if (pointerOrder.length === 0) {
        isDragging = false;
        if (gestureActive) {
          gestureActive = false;
          emitZone();
        }
        setTimeout(function() {
          dragMoved = false;
        }, 50);
      }
    }

    window.addEventListener('pointerup', onPointerEnd);
    window.addEventListener('pointercancel', onPointerEnd);
    window.addEventListener('resize', function() {
      render();
    });
  }

  window.emitZone = emitZone;

  window.initMap = function() {
    if (!initialized) {
      initialized = true;
      bindEvents();
      fitBounds();
      render();
      emitZone();
      return;
    }
    if (!hasFitted && getData().length > 0) {
      fitBounds();
      render();
      emitZone();
      return;
    }
    var fitReq = window.mapFitRequest || 0;
    if (fitReq !== lastFitRequest) {
      lastFitRequest = fitReq;
      if (getData().length > 0) {
        fitBounds();
      }
      render();
      emitZone();
      return;
    }
    render();
  };
})();
</script>
</body>
</html>`;
}

export function tieneGpsValido(item) {
    const g = item?.gps;
    return !!g && Number.isFinite(g.lat) && Number.isFinite(g.lon) &&
        g.lat >= -90 && g.lat <= 90 && g.lon >= -180 && g.lon <= 180;
}

export function Thumbnail({ item, onPress, onLongPress, customWidth, showContextTag, selectionMode, isSelected }) {
    const [src, setSrc] = useState(null);
    const [failed, setFailed] = useState(false);
    
    const name = item?.name || 'archivo';
    const ext = name.split('.').pop().toLowerCase();
    const isVideo = ['mp4', 'mov', 'm4v', 'avi', 'mkv', 'webm'].includes(ext);
    const mostrarGps = !isVideo && tieneGpsValido(item);
    const gpsBadge = mostrarGps ? (
        <View style={styles.gpsBadge} pointerEvents="none" accessibilityLabel="Con ubicación GPS">
            <MaterialCommunityIcons name="map-marker" size={13} color="#38bdf8" />
        </View>
    ) : null;

    useEffect(() => {
        api.getThumbUrl(item)
            .then(s => setSrc(s))
            .catch(() => setFailed(true));
    }, [item]);

    const renderOverlay = () => {
        if (isVideo) {
            return (
                <View style={styles.videoOverlay}>
                    <Text style={styles.videoIcon}>▶</Text>
                </View>
            );
        }
        return null;
    };

    if (failed || !src) {
        return (
            <TouchableOpacity style={[styles.imageContainer, customWidth && { width: customWidth, height: customWidth }, selectionMode && !isSelected && { opacity: 0.5 }]} onPress={onPress} onLongPress={onLongPress}>
                <View style={styles.filePlaceholder}>
                    <Text style={styles.fileIcon}>{isVideo ? '🎬' : '📄'}</Text>
                    <Text style={styles.fileNameText} numberOfLines={2}>{item.name}</Text>
                </View>
                {gpsBadge}
                {isSelected && (
                    <View style={styles.selectedOverlay}>
                        <MaterialCommunityIcons name="check-circle" size={24} color="#d4af37" />
                    </View>
                )}
            </TouchableOpacity>
        );
    }

    return (
        <TouchableOpacity style={[styles.imageContainer, customWidth && { width: customWidth, height: customWidth }, selectionMode && !isSelected && { opacity: 0.5 }]} onPress={onPress} onLongPress={onLongPress}>
            <Image 
                source={src} 
                style={styles.thumbnail} 
                resizeMode="cover" 
                onError={() => setFailed(true)}
            />
            {renderOverlay()}
            {gpsBadge}
            {showContextTag && (
                <View style={[styles.contextTag, mostrarGps && { top: 28 }]}>
                    <Text style={styles.contextTagText} numberOfLines={1}>{item.context}</Text>
                </View>
            )}
            {isSelected && (
                <View style={styles.selectedOverlay}>
                    <MaterialCommunityIcons name="check-circle" size={24} color="#d4af37" />
                </View>
            )}
        </TouchableOpacity>
    );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#002e1a' },
  content: { padding: 30, justifyContent: 'center', flex: 1 },
  title: { fontSize: 28, fontWeight: 'bold', color: '#fff', marginBottom: 5 },
  subtitle: { fontSize: 16, color: '#94a3b8', marginBottom: 40 },
  input: { backgroundColor: '#004d2b', borderRadius: 12, padding: 15, color: '#fff', marginBottom: 15, borderWidth: 1, borderColor: '#0a5c36' },
  inputPin: { backgroundColor: '#004d2b', borderRadius: 12, padding: 15, color: '#d4af37', fontSize: 24, fontWeight: 'bold', textAlign: 'center', marginBottom: 25, borderWidth: 1, borderColor: '#d4af37' },
  button: { backgroundColor: '#d4af37', borderRadius: 12, padding: 18, alignItems: 'center' },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  buttonScan: { backgroundColor: '#10b981', borderRadius: 12, padding: 18, alignItems: 'center', marginBottom: 20 },
  buttonDisabled: { backgroundColor: '#475569' },
  errorText: { color: '#ef4444', marginBottom: 15, textAlign: 'center', fontWeight: 'bold' },
  avisoConexion: {
    backgroundColor: '#004d2b',
    padding: 12,
    marginHorizontal: 16,
    marginTop: 8,
    borderRadius: 8,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  avisoConexionTexto: {
    color: '#ffffff',
    fontSize: 14,
    flex: 1,
    marginRight: 8,
  },
  avisoConexionBoton: {
    backgroundColor: '#d4af37',
    paddingHorizontal: 12,
    paddingVertical: 6,
    borderRadius: 6,
  },
  avisoConexionBotonTexto: {
    color: '#ffffff',
    fontSize: 14,
    fontWeight: '600',
  },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 20, paddingBottom: 15, borderBottomWidth: 1, borderBottomColor: '#004d2b' },
  headerTitle: { fontSize: 22, fontWeight: 'bold', color: '#fff' },
  folderSelectorContainer: { borderBottomWidth: 1, borderBottomColor: '#004d2b' },
  folderSelector: { flexDirection: 'row', alignItems: 'center', padding: 10 },
  addFolderBtn: { width: 36, height: 36, borderRadius: 18, backgroundColor: '#d4af37', justifyContent: 'center', alignItems: 'center', marginLeft: 10 },
  addFolderText: { color: '#fff', fontSize: 20, fontWeight: 'bold' },
  folderChip: { paddingHorizontal: 15, paddingVertical: 8, borderRadius: 20, backgroundColor: '#004d2b', marginRight: 10, borderWidth: 1, borderColor: '#0a5c36' },
  folderChipActive: { backgroundColor: '#d4af37', borderColor: '#d4af37' },
  folderChipText: { color: '#94a3b8', fontSize: 13, fontWeight: '600' },
  folderChipTextActive: { color: '#fff' },
  filterBar: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 15, paddingBottom: 10 },
  filterLabel: { color: '#64748b', fontSize: 11, fontWeight: 'bold', marginRight: 10 },
  filterOpt: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: 4, backgroundColor: '#002e1a', marginRight: 5 },
  filterOptActive: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: 4, backgroundColor: '#004d2b', marginRight: 5 },
  filterOptText: { color: '#475569', fontSize: 11 },
  filterOptTextActive: { color: '#d4af37', fontSize: 11, fontWeight: 'bold' },
  folderActions: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 15, paddingBottom: 10 },
  folderPathText: { color: '#64748b', fontSize: 11 },
  deleteFolderBtn: { padding: 5 },
  deleteFolderText: { color: '#ef4444', fontSize: 11, fontWeight: 'bold' },
  gallery: { padding: 2, paddingBottom: 100 },
  emptyStateContainer: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    paddingHorizontal: 24,
    paddingTop: 60,
    paddingBottom: 60,
  },
  emptyStateText: {
    color: '#94a3b8',
    fontSize: 16,
    textAlign: 'center',
    marginTop: 16,
    marginBottom: 24,
  },
  emptyStateActions: {
    flexDirection: 'row',
    gap: 12,
    flexWrap: 'wrap',
    justifyContent: 'center',
  },
  emptyActionBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#d4af37',
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderRadius: 8,
  },
  emptyActionBtnSecondary: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#0a5c36',
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderRadius: 8,
  },
  emptyActionText: {
    color: '#ffffff',
    fontSize: 14,
    fontWeight: '600',
  },
  imageContainer: { margin: 2, width: ITEM_WIDTH, height: ITEM_WIDTH, borderRadius: 8, overflow: 'hidden', backgroundColor: '#004d2b' },
  thumbnail: { width: '100%', height: '100%' },
  gpsBadge: { position: 'absolute', top: 4, right: 4, backgroundColor: 'rgba(15,23,42,0.75)', borderRadius: 10, padding: 3, zIndex: 3 },
  statsContainer: { padding: 20, gap: 15 },
  statCard: { backgroundColor: '#004d2b', padding: 20, borderRadius: 16, borderWidth: 1, borderColor: '#0a5c36' },
  statLabel: { color: '#94a3b8', fontSize: 14, textTransform: 'uppercase', fontWeight: 'bold', marginBottom: 5 },
  statValue: { color: '#fff', fontSize: 32, fontWeight: 'bold' },
  statSub: { color: '#64748b', fontSize: 12, marginTop: 5 },
  logoutButton: { marginTop: 40, padding: 20, alignItems: 'center', borderWidth: 1, borderColor: '#ef4444', borderRadius: 12 },
  logoutText: { color: '#ef4444', fontWeight: 'bold' },
  divider: { marginVertical: 20, alignItems: 'center', borderBottomWidth: 1, borderBottomColor: '#004d2b' },
  dividerText: { backgroundColor: '#002e1a', paddingHorizontal: 10, position: 'absolute', top: -10, color: '#64748b', fontSize: 11, fontWeight: 'bold' },
  scannerOverlay: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(0,0,0,0.7)', justifyContent: 'center', alignItems: 'center' },
  scannerBox: { width: 250, height: 250, borderWidth: 2, borderColor: '#d4af37', borderRadius: 12 },
  fabContainer: { position: 'absolute', right: 25, alignItems: 'center', zIndex: 999, elevation: 10 },
  fab: { width: 60, height: 60, borderRadius: 30, backgroundColor: '#d4af37', justifyContent: 'center', alignItems: 'center', shadowColor: '#000', shadowOffset: {width:0,height:4}, shadowOpacity:0.3, shadowRadius:4, elevation:8, zIndex: 1000 },
  fabIcon: { fontSize: 28, color: '#fff' },
  galleryHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', padding: 15, borderBottomWidth: 1, borderBottomColor: '#004d2b', backgroundColor: '#002e1a' },
  modalBg: { flex: 1, backgroundColor: '#001a0f', justifyContent: 'center', alignItems: 'center' },
  modalClose: { position: 'absolute', right: 20, zIndex: 10, padding: 10, backgroundColor: '#004d2b', borderRadius: 8 },
  modalCloseText: { color: '#fff', fontWeight: 'bold' },
  modalImage: { width: '100%', height: '100%' },
  modalImageContainer: { width: '90%', height: '70%', borderRadius: 12, overflow: 'hidden', backgroundColor: '#004d2b', justifyContent: 'center', alignItems: 'center' },
  spinner: { position: 'absolute' },
  modalActionsRow: { flexDirection: 'row', gap: 15, position: 'absolute', alignSelf: 'center', width: 'auto', backgroundColor: 'rgba(0,46,26,0.88)', borderRadius: 28, paddingVertical: 10, paddingHorizontal: 18, borderWidth: 1, borderColor: 'rgba(212,175,55,0.45)', justifyContent: 'center' },
  modalSmallBtn: { flex: 1, maxWidth: 180, backgroundColor: '#d4af37', padding: 18, borderRadius: 16, alignItems: 'center' },
  modalActionCircle: { width: 60, height: 60, borderRadius: 30, backgroundColor: '#d4af37', justifyContent: 'center', alignItems: 'center', shadowColor: '#000', shadowOffset: {width:0,height:2}, shadowOpacity:0.3, shadowRadius:4, elevation:5 },
  promptCard: { backgroundColor: '#004d2b', padding: 25, borderRadius: 16, width: '85%', borderWidth: 1, borderColor: '#0a5c36' },
  promptTitle: { color: '#fff', fontSize: 18, fontWeight: 'bold', marginBottom: 20 },
  qrCard: { backgroundColor: '#fff', padding: 30, borderRadius: 24, width: '85%', alignItems: 'center' },
  qrTitle: { fontSize: 22, fontWeight: 'bold', color: '#002e1a', marginBottom: 15 },
  qrText: { textAlign:'center', color:'#475569', marginBottom: 20 },
  qrPin: { fontSize: 40, fontWeight: 'bold', color: '#d4af37', letterSpacing: 5 },
  filePlaceholder: { flex: 1, backgroundColor: '#004d2b', justifyContent: 'center', alignItems: 'center', padding: 10 },
  fileIcon: { fontSize: 32, marginBottom: 5 },
  fileNameText: { color: '#94a3b8', fontSize: 10, textAlign: 'center', fontWeight: 'bold' },
  videoOverlay: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(0,0,0,0.3)', justifyContent: 'center', alignItems: 'center' },
  videoIcon: { color: '#fff', fontSize: 24, opacity: 0.8 },
  selectedOverlay: { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(212, 175, 55, 0.3)', justifyContent: 'center', alignItems: 'center', borderWidth: 2, borderColor: '#d4af37', borderRadius: 8 },
  unsupportedCard: { backgroundColor: '#004d2b', padding: 40, borderRadius: 20, alignItems: 'center', width: '80%' },
  unsupportedIcon: { fontSize: 64, marginBottom: 20 },
  unsupportedText: { color: '#fff', fontSize: 18, fontWeight: 'bold', textAlign: 'center' },
  unsupportedSub: { color: '#64748b', fontSize: 14, marginTop: 10, textAlign: 'center' },
  contextTag: { position: 'absolute', top: 4, right: 4, backgroundColor: 'rgba(212, 175, 55, 0.9)', paddingHorizontal: 6, paddingVertical: 2, borderRadius: 4, maxWidth: '80%' },
  contextTagText: { color: '#fff', fontSize: 8, fontWeight: 'bold' },
  // Drawer Styles
  drawerContainer: { flex: 1, flexDirection: 'row' },
  drawerOverlay: { flex: 1, backgroundColor: 'rgba(0,0,0,0.5)' },
  drawerContent: { width: 280, height: '100%', backgroundColor: '#004d2b', paddingHorizontal: 25 },
  drawerHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 40 },
  drawerTitle: { fontSize: 24, fontWeight: 'bold', color: '#fff' },
  drawerUserInfo: { marginBottom: 30 },
  drawerRoleLabel: { color: '#64748b', fontSize: 12, textTransform: 'uppercase', marginBottom: 5 },
  drawerRoleValue: { color: '#fff', fontSize: 18, fontWeight: 'bold' },
  drawerDivider: { height: 1, backgroundColor: '#0a5c36', marginBottom: 20 },
  drawerItem: { flexDirection: 'row', alignItems: 'center', paddingVertical: 18, paddingHorizontal: 15, marginBottom: 8, backgroundColor: '#2d3748', borderRadius: 12 },
  drawerItemIcon: { marginRight: 15 },
  drawerItemText: { color: '#e2e8f0', fontSize: 16, fontWeight: 'bold' },
  drawerFooter: { borderTopWidth: 1, borderTopColor: '#0a5c36', paddingTop: 20, alignItems: 'center' },
  drawerFooterText: { color: '#475569', fontSize: 12 },
  // Stats Progress Bar
  progressBarBg: { height: 8, backgroundColor: '#002e1a', borderRadius: 4, marginVertical: 10, overflow: 'hidden' },
  progressBarFill: { height: '100%', borderRadius: 4 },
  // Extra
  promptSub: { color: '#94a3b8', fontSize: 14, marginBottom: 10 },
  folderSelectItem: { flexDirection:'row', justifyContent:'space-between', padding: 15, backgroundColor: '#002e1a', borderRadius: 8, marginBottom: 8 },
  folderSelectItemActive: { backgroundColor: '#d4af37' },
  folderSelectItemText: { color: '#94a3b8' },
  folderSelectItemTextActive: { color: '#fff', fontWeight: 'bold' },
  
  // New Styles for Timeline & Folders
  typeMarkerContainer: { flexDirection: 'row', alignItems: 'center', width: '100%', paddingHorizontal: 15, marginVertical: 15 },
  typeMarkerText: { color: '#64748b', fontSize: 12, fontWeight: 'bold', marginRight: 10, backgroundColor: '#002e1a', paddingRight: 10 },
  typeMarkerLine: { flex: 1, height: 1, backgroundColor: '#004d2b' },
  
  rowContainer: { flexDirection: 'row' },
  rowItemsContainer: { flex: 1, flexDirection: 'row', justifyContent: 'flex-start' },
  
  sideMarkerContainer: { width: 45, alignItems: 'center', marginRight: 5 },
  sideMarkerContent: { alignItems: 'center', flex: 1 },
  sideMarkerDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: '#d4af37', marginTop: 10 },
  sideMarkerText: { color: '#94a3b8', fontSize: 10, fontWeight: 'bold', marginTop: 5, textAlign: 'center' },
  sideMarkerLine: { width: 2, flex: 1, backgroundColor: '#004d2b', marginTop: 5 },
  
  folderCard: { margin: 2, borderRadius: 8, backgroundColor: '#004d2b', borderWidth: 1, borderColor: '#0a5c36', justifyContent: 'center', alignItems: 'center', padding: 5 },
  folderCardTitle: { color: '#fff', fontSize: 12, fontWeight: 'bold', marginTop: 5, textAlign: 'center' },
  folderCardSub: { color: '#64748b', fontSize: 9, marginTop: 2 },
  
  sortMenuBtn: { flexDirection: 'row', alignItems: 'center', marginLeft: 15, backgroundColor: '#004d2b', paddingHorizontal: 8, paddingVertical: 4, borderRadius: 6, borderWidth: 1, borderColor: '#0a5c36' },
  sortMenuBtnText: { color: '#94a3b8', fontSize: 11, fontWeight: 'bold' },
  sortMenuDropdown: { position: 'absolute', top: 30, left: 100, backgroundColor: '#004d2b', borderRadius: 8, borderWidth: 1, borderColor: '#0a5c36', padding: 5, zIndex: 100, elevation: 10, shadowColor: '#000', shadowOffset: {width: 0, height: 4}, shadowOpacity: 0.3, shadowRadius: 4 },
  sortMenuItem: { flexDirection: 'row', alignItems: 'center', padding: 10, minWidth: 120 },
  sortMenuItemText: { color: '#cbd5e1', fontSize: 12, fontWeight: 'bold' },
  
  // Navigation & Info Styles
  navBtnLeft: { position: 'absolute', left: 10, top: '45%', zIndex: 10, padding: 10, backgroundColor: 'rgba(0, 46, 26, 0.6)', borderRadius: 30 },
  navBtnRight: { position: 'absolute', right: 10, top: '45%', zIndex: 10, padding: 10, backgroundColor: 'rgba(0, 46, 26, 0.6)', borderRadius: 30 },
  infoLabel: { color: '#64748b', fontSize: 12, textTransform: 'uppercase', fontWeight: 'bold', marginBottom: 2 },
  infoValue: { color: '#fff', fontSize: 16 },
  
  // App Version Badge
  versionBadge: { backgroundColor: '#1e3a8a', paddingHorizontal: 8, paddingVertical: 3, borderRadius: 12, borderWidth: 1, borderColor: '#38bdf8' },
  versionBadgeText: { color: '#38bdf8', fontSize: 11, fontWeight: 'bold' },

  placeSheet: {
    position: 'absolute',
    left: 0,
    right: 0,
    backgroundColor: '#002e1a',
    borderTopLeftRadius: 16,
    borderTopRightRadius: 16,
    borderTopWidth: 1,
    borderColor: '#d4af37',
    overflow: 'hidden',
    zIndex: 20,
    elevation: 8,
  },
  sheetHandleArea: {
    height: 36,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sheetHandle: {
    width: 40,
    height: 4,
    borderRadius: 2,
    backgroundColor: '#d4af37',
    alignSelf: 'center',
  },
  sheetHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingHorizontal: 14,
    paddingBottom: 8,
    borderBottomWidth: 1,
    borderBottomColor: '#004d2b',
  },
  sheetHeaderTouch: {
    flex: 1,
    paddingTop: 8,
  },
  sheetHeaderTextWrap: {
    marginTop: 6,
  },
  sheetTitle: {
    color: '#fff',
    fontSize: 15,
    fontWeight: '700',
  },
  sheetSubtitle: {
    color: '#a7c4b5',
    fontSize: 12,
    marginTop: 2,
  },
  sheetCloseBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    backgroundColor: '#004d2b',
    borderWidth: 1,
    borderColor: '#d4af37',
    alignItems: 'center',
    justifyContent: 'center',
    marginLeft: 10,
  },
  sheetStripContent: {
    paddingHorizontal: 12,
    paddingVertical: 10,
    alignItems: 'center',
  },
  sheetStripItem: {
    marginRight: 8,
  },
  sheetGridScroll: {
    flex: 1,
  },
  sheetGridContent: {
    paddingHorizontal: 12,
    paddingTop: 8,
    paddingBottom: 16,
  },
  sheetDayBlock: {
    marginBottom: 12,
  },
  sheetDayLabel: {
    color: '#d4af37',
    fontSize: 13,
    fontWeight: '600',
    marginBottom: 6,
  },
  sheetDayGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
  },
  sheetGridItem: {
    marginRight: 8,
    marginBottom: 8,
  },
  sheetEmpty: {
    color: '#a7c4b5',
    fontSize: 13,
    textAlign: 'center',
    paddingVertical: 20,
  },
  bottomNav: {
  position: 'absolute',
  left: 0,
  right: 0,
  bottom: 0,
  flexDirection: 'row',
  alignItems: 'flex-end',
  justifyContent: 'space-around',
  backgroundColor: '#002e1a',
  borderTopWidth: 1,
  borderTopColor: 'rgba(212, 175, 55, 0.25)',
  paddingTop: 8,
  paddingHorizontal: 6,
  elevation: 12,
  shadowColor: '#000',
  shadowOffset: { width: 0, height: -2 },
  shadowOpacity: 0.25,
  shadowRadius: 6,
},
bottomNavItem: {
  flex: 1,
  alignItems: 'center',
  justifyContent: 'center',
  paddingVertical: 4,
},
bottomNavUploadSlot: {
  flex: 1,
  alignItems: 'center',
  justifyContent: 'flex-end',
  marginTop: -20,
  paddingBottom: 4,
},
bottomNavUploadBtn: {
  width: 48,
  height: 48,
  borderRadius: 24,
  backgroundColor: '#d4af37',
  alignItems: 'center',
  justifyContent: 'center',
  borderWidth: 3,
  borderColor: '#002e1a',
  elevation: 6,
  shadowColor: '#000',
  shadowOffset: { width: 0, height: 2 },
  shadowOpacity: 0.3,
  shadowRadius: 4,
},
bottomNavUploadBtnActive: {
  borderColor: '#f3d97d',
},
bottomNavLabel: {
  fontSize: 11,
  fontWeight: '500',
  color: '#a7c4b5',
  marginTop: 2,
},
bottomNavLabelActive: {
  color: '#d4af37',
  fontWeight: '700',
},

  uploadMenu: { position: 'absolute', bottom: 70, right: 0, backgroundColor: '#004d2b', borderRadius: 12, padding: 8, borderWidth: 1, borderColor: '#0a5c36', elevation: 12, shadowColor: '#000', shadowOffset: { width: 0, height: 2 }, shadowOpacity: 0.25, shadowRadius: 3.84, minWidth: 200, maxWidth: '86%', zIndex: 1001 },
  uploadMenuItem: { flexDirection: 'row', alignItems: 'center', padding: 12, gap: 10 },
  uploadMenuText: { color: '#fff', fontSize: 14, fontWeight: '500', flexShrink: 1 },
});

export default function App() {
  return (
    <SafeAreaProvider>
      <MainApp />
    </SafeAreaProvider>
  );
}
