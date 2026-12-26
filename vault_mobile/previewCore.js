'use strict';

// Funciones puras para formatear fechas, ubicaciones, carpetas y progreso
// de vista previa y subidas en vault_mobile (sin dependencias ni Intl).

const MESES = [
  'enero',
  'febrero',
  'marzo',
  'abril',
  'mayo',
  'junio',
  'julio',
  'agosto',
  'septiembre',
  'octubre',
  'noviembre',
  'diciembre',
];

function pad2(num) {
  return num < 10 ? '0' + num : String(num);
}

function esMismoDiaLocal(a, b) {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

function fechaHumana(timestamp) {
  if (typeof timestamp !== 'string') {
    return 'Sin fecha';
  }
  const texto = timestamp.trim();
  if (!texto) {
    return 'Sin fecha';
  }
  const fecha = new Date(texto);
  if (Number.isNaN(fecha.getTime())) {
    return 'Sin fecha';
  }

  const hora = pad2(fecha.getHours()) + ':' + pad2(fecha.getMinutes());
  const hoy = new Date();
  if (esMismoDiaLocal(fecha, hoy)) {
    return 'Hoy · ' + hora;
  }

  const ayer = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() - 1);
  if (esMismoDiaLocal(fecha, ayer)) {
    return 'Ayer · ' + hora;
  }

  return (
    fecha.getDate() +
    ' de ' +
    MESES[fecha.getMonth()] +
    ' de ' +
    fecha.getFullYear() +
    ' · ' +
    hora
  );
}

function lugarHumano(item) {
  if (!item || typeof item !== 'object') {
    return 'Sin ubicación';
  }

  const candidatos = [item.lugar, item.place, item.location_name];
  for (let i = 0; i < candidatos.length; i += 1) {
    const valor = candidatos[i];
    if (typeof valor === 'string') {
      const recortado = valor.trim();
      if (recortado) {
        return recortado;
      }
    }
  }

  const gps = item.gps;
  if (
    gps &&
    typeof gps === 'object' &&
    typeof gps.lat === 'number' &&
    Number.isFinite(gps.lat) &&
    typeof gps.lon === 'number' &&
    Number.isFinite(gps.lon)
  ) {
    return 'Con ubicación';
  }

  return 'Sin ubicación';
}

function carpetaHumana(context, privateFolder) {
  if (typeof context !== 'string') {
    return 'Timeline';
  }
  const limpio = context.trim();
  if (!limpio || limpio === 'root') {
    return 'Timeline';
  }
  if (
    typeof privateFolder === 'string' &&
    privateFolder.length > 0 &&
    context === privateFolder
  ) {
    return 'Mi timeline';
  }
  if (context.startsWith('privado_')) {
    return 'Mi timeline';
  }
  return context;
}

function destinoSubida(currentFolder, privateFolder) {
  if (typeof currentFolder !== 'string') {
    return 'Timeline';
  }
  const limpio = currentFolder.trim();
  if (!limpio || limpio === 'root') {
    return 'Timeline';
  }
  if (
    typeof privateFolder === 'string' &&
    privateFolder.length > 0 &&
    currentFolder === privateFolder
  ) {
    return 'Mi timeline';
  }
  if (currentFolder.startsWith('privado_')) {
    return 'Mi timeline';
  }
  return currentFolder;
}

function miniaturaSubida(entry) {
  if (!entry || typeof entry !== 'object') {
    return null;
  }
  if (typeof entry.localUri !== 'string' || !entry.localUri.trim()) {
    return null;
  }
  if (typeof entry.mimeType !== 'string') {
    return null;
  }
  if (!entry.mimeType.toLowerCase().startsWith('image/')) {
    return null;
  }
  return entry.localUri;
}

function progresoHumano(percent, current, total) {
  const bruto =
    typeof percent === 'number' && Number.isFinite(percent)
      ? Math.round(percent)
      : 0;
  const p = Math.max(0, Math.min(100, bruto));

  if (
    typeof total === 'number' &&
    Number.isFinite(total) &&
    total > 1 &&
    typeof current === 'number' &&
    Number.isFinite(current) &&
    current >= 1
  ) {
    return 'Archivo ' + current + ' de ' + total + ' · ' + p + '%';
  }

  return p + '%';
}

module.exports = {
  fechaHumana,
  lugarHumano,
  carpetaHumana,
  destinoSubida,
  miniaturaSubida,
  progresoHumano,
};
