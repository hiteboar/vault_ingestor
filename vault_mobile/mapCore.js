// vault_mobile/mapCore.js
const TILE_SIZE = 256;
const DEFAULT_CELL_PX = 72;
const MAX_LAT = 85.05112878;
const MESES_ES = [
  'ene', 'feb', 'mar', 'abr', 'may', 'jun',
  'jul', 'ago', 'sep', 'oct', 'nov', 'dic'
];

function isValidGps(gps) {
  if (!gps || typeof gps !== 'object') return false;
  const { lat, lon } = gps;
  if (typeof lat !== 'number' || typeof lon !== 'number') return false;
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return false;
  return lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180;
}

function project(lat, lon, zoom) {
  const z = typeof zoom === 'number' && Number.isFinite(zoom) ? zoom : 0;
  const worldSize = TILE_SIZE * Math.pow(2, z);
  const clampedLat = Math.max(-MAX_LAT, Math.min(MAX_LAT, lat));
  const sinLat = Math.sin((clampedLat * Math.PI) / 180);
  const x = ((lon + 180) / 360) * worldSize;
  const y = (0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI)) * worldSize;
  return { x, y };
}

function clusterItems(items, zoom, cellPx = DEFAULT_CELL_PX) {
  if (!Array.isArray(items) || items.length === 0) return [];
  const cell = typeof cellPx === 'number' && Number.isFinite(cellPx) && cellPx > 0
    ? cellPx
    : DEFAULT_CELL_PX;

  const buckets = new Map();

  for (const item of items) {
    if (!item || !isValidGps(item.gps)) continue;
    const { lat, lon } = item.gps;
    const { x, y } = project(lat, lon, zoom);
    const gx = Math.floor(x / cell);
    const gy = Math.floor(y / cell);
    const key = `${gx}:${gy}`;

    let bucket = buckets.get(key);
    if (!bucket) {
      bucket = {
        gx,
        gy,
        sumLat: 0,
        sumLon: 0,
        ids: []
      };
      buckets.set(key, bucket);
    }

    bucket.sumLat += lat;
    bucket.sumLon += lon;
    bucket.ids.push(item.id);
  }

  const clusters = [];
  for (const bucket of buckets.values()) {
    const count = bucket.ids.length;
    const thumbId = bucket.ids[0];
    clusters.push({
      id: count === 1 ? String(thumbId) : `cluster_${bucket.gx}_${bucket.gy}`,
      lat: bucket.sumLat / count,
      lon: bucket.sumLon / count,
      count,
      ids: bucket.ids,
      thumbId
    });
  }

  return clusters;
}

function resumenLugar(items) {
  if (!Array.isArray(items) || items.length === 0) {
    return {
      count: 0,
      desde: null,
      hasta: null,
      nombre: 'Lugar'
    };
  }

  const contextCounts = new Map();
  const validDates = [];

  for (const item of items) {
    if (!item || typeof item !== 'object') continue;

    if (typeof item.context === 'string') {
      const ctx = item.context.trim();
      if (ctx && ctx.toLowerCase() !== 'root') {
        contextCounts.set(ctx, (contextCounts.get(ctx) || 0) + 1);
      }
    }

    if (typeof item.timestamp === 'string') {
      const ts = item.timestamp.trim();
      if (ts) {
        const ms = Date.parse(ts);
        if (!Number.isNaN(ms)) {
          validDates.push({ ts, ms });
        }
      }
    }
  }

  let nombre = 'Lugar';
  let maxCount = 0;
  for (const [ctx, count] of contextCounts.entries()) {
    if (count > maxCount) {
      maxCount = count;
      nombre = ctx;
    }
  }

  validDates.sort((a, b) => (a.ms !== b.ms ? a.ms - b.ms : a.ts.localeCompare(b.ts)));

  const desde = validDates.length > 0 ? validDates[0].ts : null;
  const hasta = validDates.length > 0 ? validDates[validDates.length - 1].ts : null;

  return {
    count: items.length,
    desde,
    hasta,
    nombre
  };
}

function formatMesAnio(iso) {
  if (typeof iso !== 'string' || !iso.trim()) return null;
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return null;
  const d = new Date(ms);
  return `${MESES_ES[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

function formatRangoFechas(desde, hasta) {
  const fDesde = formatMesAnio(desde);
  const fHasta = formatMesAnio(hasta);

  if (!fDesde && !fHasta) return 'Sin fecha';
  if (fDesde && !fHasta) return fDesde;
  if (!fDesde && fHasta) return fHasta;
  if (fDesde === fHasta) return fDesde;
  return `${fDesde} \u2013 ${fHasta}`;
}

function clavePeriodo(item) {
  if (!item || typeof item.timestamp !== 'string') return null;
  const ts = item.timestamp.trim();
  if (ts.length < 10) return null;
  const yyyy = ts.slice(0, 4);
  const mm = ts.slice(5, 7);
  const dd = ts.slice(8, 10);
  const sep1 = ts.charAt(4);
  const sep2 = ts.charAt(7);
  if (sep1 !== '-' || sep2 !== '-') return null;
  if (!/^\d{4}$/.test(yyyy) || !/^\d{2}$/.test(mm) || !/^\d{2}$/.test(dd)) return null;
  const mesNum = parseInt(mm, 10);
  const diaNum = parseInt(dd, 10);
  if (mesNum < 1 || mesNum > 12 || diaNum < 1 || diaNum > 31) return null;
  return `${yyyy}-${mm}`;
}

function periodosDisponibles(items) {
  const mapa = {};
  let sinFecha = 0;
  if (!Array.isArray(items)) {
    return { periodos: [], sinFecha: 0 };
  }
  for (const item of items) {
    const cp = clavePeriodo(item);
    if (!cp) {
      sinFecha++;
    } else {
      if (!mapa[cp]) {
        mapa[cp] = 0;
      }
      mapa[cp]++;
    }
  }
  const claves = Object.keys(mapa).sort();
  const periodos = claves.map(clave => {
    const anio = clave.slice(0, 4);
    const mm = clave.slice(5, 7);
    const mesIndex = parseInt(mm, 10) - 1;
    const nombreMes = MESES_ES[mesIndex] || mm;
    const etiqueta = `${nombreMes} ${anio}`;
    return {
      clave,
      anio,
      mes: mm,
      etiqueta,
      count: mapa[clave]
    };
  });
  return { periodos, sinFecha };
}

function chipsCarpetas(items, privateFolder = null, role = null) {
  const lista = Array.isArray(items) ? items.filter((item) => item != null) : [];
  const tienePrivada = typeof privateFolder === 'string' && privateFolder.length > 0;
  let countMia = 0;
  let countSinUbicacion = 0;
  const compartidas = new Map();

  for (const item of lista) {
    const ctx = item.context;

    if (tienePrivada && ctx === privateFolder) {
      countMia++;
    } else if (
      typeof ctx === 'string' &&
      ctx !== '' &&
      ctx !== 'root' &&
      !ctx.startsWith('privado_')
    ) {
      compartidas.set(ctx, (compartidas.get(ctx) || 0) + 1);
    }

    if (!isValidGps(item.gps)) {
      countSinUbicacion++;
    }
  }

  const chips = [{ id: 'todo', label: role && role !== 'admin' ? 'Mi timeline' : 'Todo', count: lista.length }];

  if (tienePrivada && (!role || role === 'admin')) {
    chips.push({ id: 'mia', label: 'Mi timeline', count: countMia });
  }

  const nombresCompartidas = Array.from(compartidas.keys()).sort((a, b) =>
    a.localeCompare(b, 'es')
  );
  for (const nombre of nombresCompartidas) {
    chips.push({ id: nombre, label: nombre, count: compartidas.get(nombre) });
  }

  chips.push({ id: 'sin-ubicacion', label: 'Sin ubicación', count: countSinUbicacion });

  return chips;
}

function filtrarItemsMapa(items, opciones = {}) {
  if (!Array.isArray(items)) return [];
  const { chip = 'todo', privateFolder = null, periodo = null } = opciones || {};
  const chipActivo = chip == null ? 'todo' : chip;
  const tienePrivada = typeof privateFolder === 'string' && privateFolder.length > 0;

  return items.filter((item) => {
    if (item == null) return false;

    if (chipActivo === 'mia') {
      if (!tienePrivada || item.context !== privateFolder) return false;
    } else if (chipActivo === 'sin-ubicacion') {
      if (isValidGps(item.gps)) return false;
    } else if (chipActivo !== 'todo') {
      if (item.context !== chipActivo) return false;
    }

    if (periodo !== null && periodo !== undefined && periodo !== '') {
      const p = clavePeriodo(item);
      if (periodo === 'sin-fecha') {
        if (p !== 'sin-fecha' && p) return false;
      } else if (p !== periodo) {
        return false;
      }
    }

    return true;
  });
}
function agruparPorDia(items) {
  const arr = Array.isArray(items) ? items : [];
  const mapaDias = {};
  const sinFechaItems = [];

  for (const item of arr) {
    if (!item) continue;
    const ts = typeof item.timestamp === 'string' ? item.timestamp.trim() : '';
    if (ts.length >= 10 && ts.charAt(4) === '-' && ts.charAt(7) === '-') {
      const dayStr = ts.slice(0, 10);
      const yyyy = dayStr.slice(0, 4);
      const mm = dayStr.slice(5, 7);
      const dd = dayStr.slice(8, 10);
      if (/^\d{4}$/.test(yyyy) && /^\d{2}$/.test(mm) && /^\d{2}$/.test(dd)) {
        const mesNum = parseInt(mm, 10);
        const diaNum = parseInt(dd, 10);
        if (mesNum >= 1 && mesNum <= 12 && diaNum >= 1 && diaNum <= 31) {
          if (!mapaDias[dayStr]) {
            mapaDias[dayStr] = [];
          }
          mapaDias[dayStr].push(item);
          continue;
        }
      }
    }
    sinFechaItems.push(item);
  }

  const diasOrdenados = Object.keys(mapaDias).sort((a, b) => b.localeCompare(a));
  const resultado = diasOrdenados.map(day => {
    const grupoItems = mapaDias[day];
    grupoItems.sort((a, b) => {
      const tsa = typeof a.timestamp === 'string' ? a.timestamp : '';
      const tsb = typeof b.timestamp === 'string' ? b.timestamp : '';
      return tsb.localeCompare(tsa);
    });
    return {
      day,
      items: grupoItems
    };
  });

  if (sinFechaItems.length > 0) {
    sinFechaItems.sort((a, b) => {
      const tsa = typeof a.timestamp === 'string' ? a.timestamp : '';
      const tsb = typeof b.timestamp === 'string' ? b.timestamp : '';
      return tsb.localeCompare(tsa);
    });
    resultado.push({
      day: 'Sin fecha',
      items: sinFechaItems
    });
  }

  return resultado;
}

module.exports = {
  TILE_SIZE,
  DEFAULT_CELL_PX,
  project,
  isValidGps,
  clusterItems,
  resumenLugar,
  formatRangoFechas,
  clavePeriodo,
  periodosDisponibles,
  chipsCarpetas,
  filtrarItemsMapa,
  agruparPorDia
};
