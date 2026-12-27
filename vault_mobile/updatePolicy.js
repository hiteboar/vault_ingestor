'use strict';

const CLAVE_ULTIMA_COMPROBACION = 'vault_update_last_check_ms';
const CLAVE_VERSION_AVISADA = 'vault_update_notified_version';

function normalizarVersion(version) {
  return typeof version === 'string' ? version.trim().replace(/^v/i, '') : '';
}

function debeAvisarVersion(versionAvisada, versionNueva) {
  const nueva = normalizarVersion(versionNueva);
  return nueva !== '' && nueva !== normalizarVersion(versionAvisada);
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
  CLAVE_VERSION_AVISADA,
  debeAvisarVersion,
  normalizarVersion,
  textoEstadoActualizacion,
};
