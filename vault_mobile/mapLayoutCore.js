// 1) vault_mobile/mapLayoutCore.js
const OVERLAY_TOP = 8;
const TIMELINE_HEIGHT = 84;
const CHIPS_HEIGHT = 36;
const GAP = 8;
const ZOOM_GAP = 12;
const ZOOM_BUTTON = 40;
const ZOOM_GAP_BUTTONS = 8;
const ZOOM_TOP_PX = OVERLAY_TOP + TIMELINE_HEIGHT + GAP + CHIPS_HEIGHT + ZOOM_GAP; // 148
const ZOOM_BOTTOM_PX = ZOOM_TOP_PX + (2 * ZOOM_BUTTON) + ZOOM_GAP_BUTTONS; // 236
const PANEL_BOTTOM = 0;
const PANEL_RETRAIDO = 36;
const PANEL_MEDIO = 190;
const CHROME_ESTIMADO = 190;

function alturaPanelExpandido(windowHeight) {
  const mapaEstimado = Math.max(320, windowHeight - CHROME_ESTIMADO);
  const calculado = Math.round(mapaEstimado * 0.62);
  const limiteMaximo = mapaEstimado - (ZOOM_BOTTOM_PX + GAP);
  return Math.max(PANEL_MEDIO, Math.min(calculado, limiteMaximo));
}

function alturaPanel(estado, windowHeight) {
  if (estado === 'retraido') return PANEL_RETRAIDO;
  if (estado === 'medio') return PANEL_MEDIO;
  if (estado === 'expandido') return alturaPanelExpandido(windowHeight);
  return PANEL_MEDIO;
}

module.exports = {
  OVERLAY_TOP,
  TIMELINE_HEIGHT,
  CHIPS_HEIGHT,
  GAP,
  ZOOM_GAP,
  ZOOM_BUTTON,
  ZOOM_GAP_BUTTONS,
  ZOOM_TOP_PX,
  ZOOM_BOTTOM_PX,
  PANEL_BOTTOM,
  PANEL_RETRAIDO,
  PANEL_MEDIO,
  CHROME_ESTIMADO,
  alturaPanelExpandido,
  alturaPanel
};
