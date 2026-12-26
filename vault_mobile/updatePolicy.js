'use strict';

const CLAVE_ULTIMA_COMPROBACION = 'vault_update_last_check_ms';
const MS_POR_DIA = 24 * 60 * 60 * 1000;

function parsearTimestampMs(valor) {
  if (valor === null || valor === undefined || typeof valor === 'boolean') {
    return null;
  }
  if (typeof valor === 'number') {
    return Number.isFinite(valor) && valor > 0 ? valor : null;
  }
  if (typeof valor === 'string') {
    const limpio = valor.trim();
    if (!limpio) return null;
    const num = Number(limpio);
    return Number.isFinite(num) && num > 0 ? num : null;
  }
  return null;
}

function debeComprobarAuto(ultimaMs, ahoraMs) {
  const ahora =
    typeof ahoraMs === 'number' && Number.isFinite(ahoraMs)
      ? ahoraMs
      : Date.now();
  const ultima = parsearTimestampMs(ultimaMs);
  if (ultima === null) {
    return true;
  }
  if (ahora < ultima) {
    return false;
  }
  return ahora - ultima >= MS_POR_DIA;
}

function formatearVersion(version) {
  if (typeof version !== 'string') return '';
  const limpia = version.trim();
  if (!limpia) return '';
  return /^v/i.test(limpia) ? limpia : `v${limpia}`;
}

function textoEstadoActualizacion(estado, versionActual, versionNueva) {
  const vActual = formatearVersion(versionActual);
  const vNueva = formatearVersion(versionNueva);

  switch (estado) {
    case 'buscando':
      return 'Buscando actualizaciones…';
    case 'al-dia':
      return vActual ? `Estás al día (${vActual})` : 'Estás al día';
    case 'nueva':
      return vNueva
        ? `Nueva versión ${vNueva} disponible`
        : 'Nueva versión disponible';
    case 'error':
      return 'No se pudo comprobar si hay actualizaciones';
    case 'sin-comprobar':
    default:
      return 'Sin comprobar todavía';
  }
}

module.exports = {
  CLAVE_ULTIMA_COMPROBACION,
  MS_POR_DIA,
  debeComprobarAuto,
  textoEstadoActualizacion,
};
