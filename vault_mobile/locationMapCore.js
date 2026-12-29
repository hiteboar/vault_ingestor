function getLocationMapHtml({ lat, lon, editable = false, tileTemplate = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', maxZoom = 19, attribution = '&copy; OpenStreetMap' }) {
    const safeLat = typeof lat === 'number' && !isNaN(lat) ? lat : 0;
    const safeLon = typeof lon === 'number' && !isNaN(lon) ? lon : 0;
    const safeEditable = Boolean(editable);
    const safeTileTemplate = JSON.stringify(tileTemplate);
    const safeMaxZoom = Math.max(2, Math.min(19, Number(maxZoom) || 19));
    const safeAttribution = JSON.stringify(attribution);

    return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<style>
  html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: #e5e3df;
    font-family: sans-serif;
    -webkit-touch-callout: none;
    -webkit-user-select: none;
    user-select: none;
  }
  #map {
    position: relative;
    width: 100%;
    height: 100%;
    overflow: hidden;
    touch-action: none;
  }
  .tile {
    position: absolute;
    width: 256px;
    height: 256px;
    will-change: transform;
    pointer-events: none;
  }
  #marker {
    position: absolute;
    width: 28px;
    height: 28px;
    margin-left: -14px;
    margin-top: -28px;
    background: #ffd700;
    border: 2px solid #b8860b;
    border-radius: 50% 50% 50% 0;
    transform: rotate(-45deg);
    box-shadow: 0 3px 5px rgba(0,0,0,0.3);
    pointer-events: none;
    z-index: 1000;
    will-change: transform;
    transition: transform 0.05s linear;
  }
  #attribution {
    position: absolute;
    bottom: 2px;
    right: 4px;
    background: rgba(255,255,255,0.8);
    padding: 2px 6px;
    font-size: 10px;
    color: #333;
    border-radius: 3px;
    z-index: 1001;
    pointer-events: none;
    max-width: 80%;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .ctrl-btn {
    position: absolute;
    right: 12px;
    width: 40px;
    height: 40px;
    background: #fff;
    border: 1px solid #ccc;
    border-radius: 4px;
    font-size: 22px;
    font-weight: bold;
    color: #333;
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 2px 5px rgba(0,0,0,0.2);
    z-index: 1001;
    cursor: pointer;
  }
  #btn-in { bottom: 64px; }
  #btn-out { bottom: 16px; }
</style>
</head>
<body>
<div id="map">
  <div id="marker"></div>
  <div id="attribution"></div>
  <div id="btn-in" class="ctrl-btn">+</div>
  <div id="btn-out" class="ctrl-btn">-</div>
</div>
<script>
(function() {
    const tileTemplate = ${safeTileTemplate};
    const maxZoom = ${safeMaxZoom};
    const minZoom = 2;
    const editable = ${safeEditable};
    const attrText = ${safeAttribution};

    document.getElementById('attribution').textContent = attrText;

    let center = { lat: ${safeLat}, lon: ${safeLon} };
    let marker = { lat: center.lat, lon: center.lon };
    let zoom = 15;
    
    const mapEl = document.getElementById('map');
    const markerEl = document.getElementById('marker');
    
    let width = mapEl.clientWidth;
    let height = mapEl.clientHeight;

    const DEG_TO_RAD = Math.PI / 180;
    const RAD_TO_DEG = 180 / Math.PI;

    function clamp(val, min, max) {
        return Math.max(min, Math.min(max, val));
    }

    function latLonToXY(lat, lon, z) {
        const latClamped = clamp(lat, -85.05112878, 85.05112878);
        const sinLat = Math.sin(latClamped * DEG_TO_RAD);
        const scale = 256 * Math.pow(2, z);
        const x = (lon + 180) / 360 * scale;
        const y = (0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI)) * scale;
        return { x: x, y: y };
    }

    function xyToLatLon(x, y, z) {
        const scale = 256 * Math.pow(2, z);
        const lon = (x / scale) * 360 - 180;
        const n = Math.PI - (2 * Math.PI * y) / scale;
        const lat = (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
        return { lat: clamp(lat, -85.05112878, 85.05112878), lon: ((lon + 180) % 360 + 360) % 360 - 180 };
    }

    let tiles = {};

    function updateView() {
        width = mapEl.clientWidth;
        height = mapEl.clientHeight;

        const currentZ = Math.floor(zoom);
        const scaleDiff = Math.pow(2, zoom - currentZ);
        const centerXY = latLonToXY(center.lat, center.lon, currentZ);
        
        const pixelOriginX = centerXY.x - (width / 2) / scaleDiff;
        const pixelOriginY = centerXY.y - (height / 2) / scaleDiff;

        const numTiles = 1 << currentZ;
        const tileSize = 256;

        const minTileX = Math.floor(pixelOriginX / tileSize);
        const maxTileX = Math.floor((pixelOriginX + width / scaleDiff) / tileSize);
        const minTileY = Math.floor(pixelOriginY / tileSize);
        const maxTileY = Math.floor((pixelOriginY + height / scaleDiff) / tileSize);

        let activeKeys = {};

        for (let x = minTileX; x <= maxTileX; x++) {
            for (let y = minTileY; y <= maxTileY; y++) {
                if (y < 0 || y >= numTiles) continue;
                const wrappedX = ((x % numTiles) + numTiles) % numTiles;
                const key = currentZ + '_' + x + '_' + y;
                activeKeys[key] = true;

                let tile = tiles[key];
                if (!tile) {
                    tile = document.createElement('img');
                    tile.className = 'tile';
                    tile.src = tileTemplate
                        .replace('{z}', currentZ)
                        .replace('{x}', wrappedX)
                        .replace('{y}', y);
                    tile.onerror = function() { tile.style.visibility = 'hidden'; };
                    mapEl.insertBefore(tile, markerEl);
                    tiles[key] = tile;
                }

                const tx = (x * tileSize - pixelOriginX) * scaleDiff;
                const ty = (y * tileSize - pixelOriginY) * scaleDiff;
                tile.style.transform = 'translate(' + tx + 'px, ' + ty + 'px) scale(' + scaleDiff + ')';
                tile.style.transformOrigin = '0 0';
                tile.style.display = 'block';
            }
        }

        for (let k in tiles) {
            if (!activeKeys[k]) {
                tiles[k].style.display = 'none';
            }
        }

        // Posicionar marcador
        const markerXY = latLonToXY(marker.lat, marker.lon, currentZ);
        const markerScreenX = (markerXY.x - pixelOriginX) * scaleDiff;
        const markerScreenY = (markerXY.y - pixelOriginY) * scaleDiff;
        markerEl.style.transform = 'translate(' + markerScreenX + 'px, ' + markerScreenY + 'px)' + ' rotate(-45deg)';
    }

    // Interacción táctil de 1 dedo para pan
    let isDragging = false;
    let startX = 0, startY = 0;
    let startCenterXY = { x: 0, y: 0 };
    let hasMoved = false;

    mapEl.addEventListener('touchstart', function(e) {
        if (e.touches.length === 1) {
            isDragging = true;
            hasMoved = false;
            startX = e.touches[0].clientX;
            startY = e.touches[0].clientY;
            const currentZ = Math.floor(zoom);
            startCenterXY = latLonToXY(center.lat, center.lon, currentZ);
        }
    }, {passive: true});

    mapEl.addEventListener('touchmove', function(e) {
        if (!isDragging || e.touches.length !== 1) return;
        const dx = e.touches[0].clientX - startX;
        const dy = e.touches[0].clientY - startY;
        if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
            hasMoved = true;
        }
        const currentZ = Math.floor(zoom);
        const scaleDiff = Math.pow(2, zoom - currentZ);
        
        const newX = startCenterXY.x - dx / scaleDiff;
        const newY = startCenterXY.y - dy / scaleDiff;
        
        center = xyToLatLon(newX, newY, currentZ);
        updateView();
    }, {passive: true});

    mapEl.addEventListener('touchend', function(e) {
        if (isDragging && !hasMoved && editable) {
            const currentZ = Math.floor(zoom);
            const scaleDiff = Math.pow(2, zoom - currentZ);
            const centerXY = latLonToXY(center.lat, center.lon, currentZ);
            const pixelOriginX = centerXY.x - (width / 2) / scaleDiff;
            const pixelOriginY = centerXY.y - (height / 2) / scaleDiff;
            
            const clientX = e.changedTouches[0].clientX;
            const clientY = e.changedTouches[0].clientY;
            
            const targetX = pixelOriginX + clientX / scaleDiff;
            const targetY = pixelOriginY + clientY / scaleDiff;
            
            marker = xyToLatLon(targetX, targetY, currentZ);
            updateView();

            if (window.ReactNativeWebView && typeof window.ReactNativeWebView.postMessage === 'function') {
                window.ReactNativeWebView.postMessage(JSON.stringify({
                    type: 'location-selected',
                    lat: marker.lat,
                    lon: marker.lon
                }));
            }
        }
        isDragging = false;
    }, {passive: true});

    // Controles de zoom
    document.getElementById('btn-in').addEventListener('click', function() {
        if (zoom < maxZoom) {
            zoom = Math.min(maxZoom, zoom + 1);
            updateView();
        }
    });

    document.getElementById('btn-out').addEventListener('click', function() {
        if (zoom > minZoom) {
            zoom = Math.max(minZoom, zoom - 1);
            updateView();
        }
    });

    window.addEventListener('resize', function() {
        updateView();
    });

    updateView();
})();
</script>
</body>
</html>`;
}

function esGpsValido(lat, lon) {
    if (typeof lat !== 'number' || typeof lon !== 'number') return false;
    if (isNaN(lat) || isNaN(lon)) return false;
    if (lat < -90 || lat > 90) return false;
    if (lon < -180 || lon > 180) return false;
    return true;
}

module.exports = {
    getLocationMapHtml,
    esGpsValido
};
