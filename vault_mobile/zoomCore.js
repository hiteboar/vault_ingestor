// vault_mobile/zoomCore.js
const MIN_SCALE = 1;
const MAX_SCALE = 4;
const DOUBLE_TAP_SCALE = 2.5;

function clampScale(scale) {
  if (scale < MIN_SCALE) return MIN_SCALE;
  if (scale > MAX_SCALE) return MAX_SCALE;
  return scale;
}

function clampOffset(offset, scale, containerWidth, containerHeight) {
  if (scale <= 1) {
    return { x: 0, y: 0 };
  }
  const maxX = (containerWidth * (scale - 1)) / 2;
  const maxY = (containerHeight * (scale - 1)) / 2;

  let x = offset.x;
  let y = offset.y;

  if (x > maxX) x = maxX;
  if (x < -maxX) x = -maxX;
  if (y > maxY) y = maxY;
  if (y < -maxY) y = -maxY;

  return { x, y };
}

function pinchDistance(touches) {
  if (!touches || touches.length < 2) return 0;
  const [t1, t2] = touches;
  const dx = t1.pageX - t2.pageX;
  const dy = t1.pageY - t2.pageY;
  return Math.sqrt(dx * dx + dy * dy);
}

function nextDoubleTapScale(current) {
  return current > 1 ? MIN_SCALE : DOUBLE_TAP_SCALE;
}

function isZoomed(scale) {
  return scale > 1.01;
}

module.exports = {
  MIN_SCALE,
  MAX_SCALE,
  DOUBLE_TAP_SCALE,
  clampScale,
  clampOffset,
  pinchDistance,
nextDoubleTapScale,
  isZoomed
};
