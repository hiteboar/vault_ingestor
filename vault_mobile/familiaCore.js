'use strict';

// Paleta cálida de 6 tonos que armonizan con fondo #002e1a y dorado #d4af37
const PALETA_AVATAR = [
  '#b85c38', // terracota
  '#5c7a3e', // oliva
  '#b5892e', // ocre
  '#9e4736', // teja
  '#4a7c66', // salvia
  '#7a4468', // ciruela
];

// Normaliza allowed_folders cuando llega como array, cadena JSON o lista separada por comas
function normalizarCarpetas(valor) {
  if (Array.isArray(valor)) {
    return valor
      .map((item) => (typeof item === 'string' ? item.trim() : ''))
      .filter(Boolean);
  }
  if (typeof valor === 'string') {
    const limpio = valor.trim();
    if (!limpio) return [];
    if (limpio.startsWith('[')) {
      try {
        const parsed = JSON.parse(limpio);
        if (Array.isArray(parsed)) {
          return parsed
            .map((item) => (typeof item === 'string' ? item.trim() : ''))
            .filter(Boolean);
        }
      } catch (_) {
        // Si no es JSON válido, se procesa como texto separado por comas
      }
    }
    return limpio
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
  }
  return [];
}

// Compara dos fechas (ISO o numéricas); devuelve >0 si a es más reciente que b
function compararFechas(a, b) {
  if (typeof a === 'number' && typeof b === 'number') {
    return a - b;
  }
  const ta = typeof a === 'number' ? a : Date.parse(a);
  const tb = typeof b === 'number' ? b : Date.parse(b);
  if (!Number.isNaN(ta) && !Number.isNaN(tb)) {
    return ta - tb;
  }
  return String(a).localeCompare(String(b));
}

function esRolAdmin(rol) {
  return typeof rol === 'string' && rol.trim().toLowerCase() === 'admin';
}

// Devuelve hasta 2 iniciales en mayúscula; '?' si el nombre está vacío o no es texto
function iniciales(nombre) {
  if (typeof nombre !== 'string') return '?';
  const limpio = nombre.trim();
  if (!limpio) return '?';
  const partes = limpio.split(/\s+/).filter(Boolean);
  if (partes.length === 0) return '?';
  return partes
    .slice(0, 2)
    .map((parte) => Array.from(parte)[0])
    .join('')
    .toUpperCase();
}

// Color hex determinista según el nombre; vacío devuelve el primer color de la paleta
function colorAvatar(nombre) {
  const texto = typeof nombre === 'string' ? nombre.trim().toLowerCase() : '';
  if (!texto) return PALETA_AVATAR[0];
  let hash = 0;
  for (let i = 0; i < texto.length; i += 1) {
    hash = (hash * 31 + texto.charCodeAt(i)) >>> 0;
  }
  return PALETA_AVATAR[hash % PALETA_AVATAR.length];
}

// Convierte el rol interno a etiqueta legible:
// 'admin' -> 'Administrador'; 'user'/'usuario'/'family'/'familia' -> 'Familia';
// cualquier otro rol no vacío -> 'Invitado'; vacío o nulo -> '—'.
function etiquetaRol(rol) {
  if (typeof rol !== 'string') return '—';
  const limpio = rol.trim().toLowerCase();
  if (!limpio) return '—';
  if (limpio === 'admin') return 'Administrador';
  if (
    limpio === 'user' ||
    limpio === 'usuario' ||
    limpio === 'family' ||
    limpio === 'familia'
  ) {
    return 'Familia';
  }
  return 'Invitado';
}

// Agrupa dispositivos por persona (user_id o name+role) y ordena: actual, admin, alfabético es
function agruparPersonas(devices, currentDeviceId) {
  if (!Array.isArray(devices)) return [];

  const grupos = new Map();

  for (let i = 0; i < devices.length; i += 1) {
    const dev = devices[i];
    if (!dev || typeof dev !== 'object') continue;

    const nombreLimpio =
      typeof dev.name === 'string' && dev.name.trim()
        ? dev.name.trim()
        : 'Sin nombre';
    const rolLimpio =
      typeof dev.role === 'string' ? dev.role.trim().toLowerCase() : '';
    const tieneUserId =
      dev.user_id !== null &&
      dev.user_id !== undefined &&
      String(dev.user_id).trim() !== '';

    const clave = tieneUserId
      ? String(dev.user_id).trim()
      : `${nombreLimpio.toLowerCase()}::${rolLimpio}`;

    let grupo = grupos.get(clave);
    if (!grupo) {
      grupo = {
        clave,
        nombre: nombreLimpio,
        rol: rolLimpio,
        esActual: false,
        dispositivos: [],
        ultimaActividad: null,
        carpetasRaw: new Set(),
        carpetasPrivadas: new Set(),
      };
      grupos.set(clave, grupo);
    }

    if (grupo.nombre === 'Sin nombre' && nombreLimpio !== 'Sin nombre') {
      grupo.nombre = nombreLimpio;
    }
    if (rolLimpio === 'admin' || (!grupo.rol && rolLimpio)) {
      grupo.rol = rolLimpio;
    }

    if (
      currentDeviceId !== null &&
      currentDeviceId !== undefined &&
      currentDeviceId !== '' &&
      dev.id === currentDeviceId
    ) {
      grupo.esActual = true;
    }

    grupo.dispositivos.push(dev);

    const actividad = dev.last_seen || dev.linked_at || null;
    if (
      actividad !== null &&
      actividad !== '' &&
      (grupo.ultimaActividad === null ||
        compararFechas(actividad, grupo.ultimaActividad) > 0)
    ) {
      grupo.ultimaActividad = actividad;
    }

    if (typeof dev.private_folder === 'string' && dev.private_folder.trim()) {
      grupo.carpetasPrivadas.add(dev.private_folder.trim());
    }

    const permitidas = normalizarCarpetas(dev.allowed_folders);
    for (let j = 0; j < permitidas.length; j += 1) {
      grupo.carpetasRaw.add(permitidas[j]);
    }
  }

  const resultado = Array.from(grupos.values()).map((grupo) => {
    const carpetasCompartidas = Array.from(grupo.carpetasRaw)
      .filter(
        (carpeta) =>
          carpeta !== 'root' &&
          !carpeta.startsWith('privado_') &&
          !grupo.carpetasPrivadas.has(carpeta)
      )
      .sort((a, b) => a.localeCompare(b, 'es', { sensitivity: 'base' }));

    return {
      clave: grupo.clave,
      nombre: grupo.nombre,
      rol: grupo.rol,
      etiquetaRol: etiquetaRol(grupo.rol),
      iniciales: iniciales(grupo.nombre),
      color: colorAvatar(grupo.nombre),
      esActual: grupo.esActual,
      numDispositivos: grupo.dispositivos.length,
      dispositivos: grupo.dispositivos,
      ultimaActividad: grupo.ultimaActividad,
      carpetasCompartidas,
    };
  });

  resultado.sort((a, b) => {
    if (a.esActual !== b.esActual) return a.esActual ? -1 : 1;
    const aAdmin = esRolAdmin(a.rol);
    const bAdmin = esRolAdmin(b.rol);
    if (aAdmin !== bAdmin) return aAdmin ? -1 : 1;
    const cmpNombre = a.nombre.localeCompare(b.nombre, 'es', {
      sensitivity: 'base',
    });
    if (cmpNombre !== 0) return cmpNombre;
    return a.clave.localeCompare(b.clave, 'es');
  });

  return resultado;
}

// Resume actividad y participantes no-admin de una carpeta compartida
function resumenCompartida(items, carpeta, devices) {
  const listaItems = Array.isArray(items) ? items : [];
  const listaDevices = Array.isArray(devices) ? devices : [];

  let total = 0;
  let ultimaFecha = null;
  let portadaId = null;
  let primerIdSinFecha = null;

  for (let i = 0; i < listaItems.length; i += 1) {
    const item = listaItems[i];
    if (!item || typeof item !== 'object') continue;
    if (item.context !== carpeta) continue;

    total += 1;
    const itemId = item.id !== undefined ? item.id : null;
    if (primerIdSinFecha === null && itemId !== null) {
      primerIdSinFecha = itemId;
    }

    const ts = item.timestamp;
    if (ts !== null && ts !== undefined && ts !== '') {
      if (ultimaFecha === null || compararFechas(ts, ultimaFecha) > 0) {
        ultimaFecha = ts;
        portadaId = itemId;
      }
    }
  }

  if (portadaId === null && primerIdSinFecha !== null) {
    portadaId = primerIdSinFecha;
  }

  const nombresUnicos = new Set();
  if (typeof carpeta === 'string' && carpeta.trim()) {
    for (let i = 0; i < listaDevices.length; i += 1) {
      const dev = listaDevices[i];
      if (!dev || typeof dev !== 'object') continue;
      if (esRolAdmin(dev.role)) continue;

      const permitidas = normalizarCarpetas(dev.allowed_folders);
      if (!permitidas.includes(carpeta)) continue;

      const nombre =
        typeof dev.name === 'string' && dev.name.trim()
          ? dev.name.trim()
          : 'Sin nombre';
      nombresUnicos.add(nombre);
    }
  }

  const personas = Array.from(nombresUnicos).sort((a, b) =>
    a.localeCompare(b, 'es', { sensitivity: 'base' })
  );

  return {
    carpeta,
    total,
    ultimaFecha,
    personas,
    portadaId,
  };
}

// Pasos guiados en lenguaje sencillo para invitar a un familiar
function pasosInvitar() {
  return [
    {
      numero: 1,
      titulo: 'Elige a quién invitar',
      texto: 'Escribe su nombre y selecciona las carpetas que podrá ver.',
    },
    {
      numero: 2,
      titulo: 'Genera el código',
      texto: 'Crea un código QR y un código corto para enviárselo.',
    },
    {
      numero: 3,
      titulo: 'Conecta su teléfono',
      texto:
        'La otra persona escanea el QR o abre el enlace y pulsa Conectar mi galería, sin contraseñas.',
    },
  ];
}

// Traduce el identificador de carpeta al chip del mapa ('todo', 'mia' o nombre)
function chipMapaCarpeta(carpeta, privateFolder) {
  if (typeof carpeta !== 'string' || !carpeta.trim()) return 'todo';
  if (carpeta === 'root') return 'todo';
  if (
    typeof privateFolder === 'string' &&
    privateFolder.trim() &&
    carpeta === privateFolder
  ) {
    return 'mia';
  }
  return carpeta;
}

function carpetasSelector(items, privateFolder, role) {
    const carpetas = new Set();
    if (role === 'admin') {
        carpetas.add('root');
        if (typeof privateFolder === 'string' && privateFolder.trim() !== '') carpetas.add(privateFolder);
        if (Array.isArray(items)) for (const item of items) {
            if (item && typeof item.context === 'string' && item.context.trim() !== '' && (!item.context.trim().startsWith('privado_') || item.context.trim() === privateFolder)) carpetas.add(item.context.trim());
        }
    } else {
        if (typeof privateFolder === 'string' && privateFolder.trim() !== '') carpetas.add(privateFolder);
        if (Array.isArray(items)) for (const item of items) {
            if (item && typeof item.context === 'string' && item.context.trim() !== '') {
                if (item.context !== 'root' && !item.context.startsWith('privado_')) carpetas.add(item.context);
            }
        }
    }
    return Array.from(carpetas);
}

function esTimelineUnificado(currentFolder, privateFolder, role) {
    return role !== 'admin' && typeof privateFolder === 'string' && privateFolder.trim() !== ''
        && currentFolder === privateFolder;
}

module.exports = {
  iniciales,
  colorAvatar,
  etiquetaRol,
  agruparPersonas,
  resumenCompartida,
  pasosInvitar,
  chipMapaCarpeta,
  carpetasSelector,
  esTimelineUnificado,
};
