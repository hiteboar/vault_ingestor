// tileCore.js - Soporte de teselas para mapa en VaultIngestor
// Términos de uso OSM: Uso libre bajo atribución, sin clave API requerida,
// limitado a renderizado de viewport actual (sin prefetch masivo ni almacenamiento offline persistente),
// reliance en caché HTTP estándar del motor, atribución visible obligatoria en UI, y comportamiento best-effort.

const TILE_URL_TEMPLATE = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
const ATRIBUCION_MAPA = '© OpenStreetMap contributors';
const MAX_ZOOM_MAPA = 18;

function tileUrl(z, x, y) {
  return TILE_URL_TEMPLATE
    .replace('{z}', z)
    .replace('{x}', x)
    .replace('{y}', y);
}

function userAgentMapa(version) {
  const versionSanitizada = typeof version === 'string' && /^[0-9]+(\.[0-9]+){0,2}$/.test(version)
    ? version
    : '1.4.0';
  return `VaultIngestor/${versionSanitizada} (family photo map)`;
}

module.exports = {
  TILE_URL_TEMPLATE,
  ATRIBUCION_MAPA,
  MAX_ZOOM_MAPA,
  tileUrl,
  userAgentMapa,
};
