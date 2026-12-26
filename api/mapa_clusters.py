"""Módulo de procesamiento geoespacial para mapas, clusters, lugares y viajes.

Implementa lógica pura sin dependencias externas compatible con Python 3.10+.
"""

from datetime import datetime, timezone
import math

TILE_SIZE = 256
CELL_PX = 72
MAX_LAT = 85.05112878
ZOOM_LUGAR = 12
MIN_ITEMS_LUGAR = 5


def gps_valido(gps: dict) -> bool:
    """Valida que el diccionario contenga lat y lon numéricas finitas y dentro de rango."""
    if not isinstance(gps, dict):
        return False
    lat = gps.get("lat")
    lon = gps.get("lon")

    if isinstance(lat, bool) or isinstance(lon, bool):
        return False

    try:
        f_lat = float(lat)
        f_lon = float(lon)
    except (TypeError, ValueError):
        return False

    if not math.isfinite(f_lat) or not math.isfinite(f_lon):
        return False

    return -90.0 <= f_lat <= 90.0 and -180.0 <= f_lon <= 180.0


def proyectar(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Proyecta coordenadas geográficas a coordenadas cartesianas Web Mercator."""
    lat_val = max(-MAX_LAT, min(MAX_LAT, float(lat)))
    world_size = TILE_SIZE * (2**zoom)
    x = (float(lon) + 180.0) / 360.0 * world_size
    sin_lat = math.sin(math.radians(lat_val))
    y = (
        (0.5 - math.log((1.0 + sin_lat) / (1.0 - sin_lat)) / (4.0 * math.pi))
        * world_size
    )
    return x, y


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calcula la distancia en kilómetros entre dos puntos usando la fórmula de Haversine."""
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(
        math.radians(lat2)
    ) * math.sin(dlon / 2) ** 2
    c = 2 * math.asin(math.sqrt(a))
    return 6371.0 * c


def _ts(item: dict) -> str:
    """Extrae el timestamp o received_at del ítem, retornando cadena vacía si no existe."""
    return item.get("timestamp") or item.get("received_at") or ""


def _parse_iso_ts(ts_str: str) -> datetime | None:
    """Parsea una cadena de fecha ISO (aceptando sufijo Z) a datetime UTC."""
    if not ts_str or not isinstance(ts_str, str):
        return None
    try:
        clean_str = ts_str.strip()
        if clean_str.endswith("Z"):
            clean_str = clean_str[:-1] + "+00:00"
        dt = datetime.fromisoformat(clean_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def agrupar_clusters(
    items: list[dict], zoom: int, cell_px: int = CELL_PX
) -> list[dict]:
    """Agrupa ítems en clusters espaciales basados en celdas de píxeles para un zoom dado."""
    if not isinstance(zoom, int) or zoom < 0:
        zoom = 0
    elif zoom > 18:
        zoom = 18

    if not isinstance(cell_px, (int, float)) or cell_px <= 0:
        cell_px = CELL_PX

    grid = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        gps = item.get("gps")
        if not gps_valido(gps):
            continue

        lat = float(gps["lat"])
        lon = float(gps["lon"])
        x, y = proyectar(lat, lon, zoom)

        gx = math.floor(x / cell_px)
        gy = math.floor(y / cell_px)
        key = (gx, gy)

        if key not in grid:
            grid[key] = []
        grid[key].append((item, lat, lon, x, y))

    clusters = []
    for (gx, gy), group in grid.items():
        count = len(group)
        sum_lat = sum(g[1] for g in group)
        sum_lon = sum(g[2] for g in group)
        mean_lat = sum_lat / count
        mean_lon = sum_lon / count

        # Encontrar thumb_id: item más reciente (timestamp mayor; desempate id)
        best_item = None
        best_ts = ""
        best_id = ""

        timestamps = []
        for item, _, _, _, _ in group:
            t = _ts(item)
            if t:
                timestamps.append(t)
            i_id = str(item.get("id", ""))

            if (
                best_item is None
                or t > best_ts
                or (t == best_ts and i_id > best_id)
            ):
                best_item = item
                best_ts = t
                best_id = i_id

        desde = min(timestamps) if timestamps else None
        hasta = max(timestamps) if timestamps else None

        cluster_id = (
            str(best_item.get("id"))
            if count == 1 and best_item and "id" in best_item
            else f"cluster_{gx}_{gy}"
        )

        clusters.append(
            {
                "id": cluster_id,
                "gx": gx,
                "gy": gy,
                "lat": mean_lat,
                "lon": mean_lon,
                "count": count,
                "thumb_id": best_item.get("id") if best_item else None,
                "desde": desde,
                "hasta": hasta,
            }
        )

    clusters.sort(key=lambda c: (-c["count"], str(c["id"])))
    return clusters


def lugares_frecuentes(
    items: list[dict],
    nombres: dict | None = None,
    min_items: int = MIN_ITEMS_LUGAR,
    zoom: int = ZOOM_LUGAR,
) -> list[dict]:
    """Identifica lugares frecuentes filtrando clusters con un mínimo de ítems."""
    if nombres is None:
        nombres = {}

    clusters = agrupar_clusters(items, zoom=zoom)
    lugares = []

    for c in clusters:
        if c["count"] >= min_items:
            gx = c["gx"]
            gy = c["gy"]
            lugar_id = f"lugar_{gx}_{gy}"
            lugares.append(
                {
                    "id": lugar_id,
                    "nombre": nombres.get(lugar_id) or None,
                    "lat": c["lat"],
                    "lon": c["lon"],
                    "count": c["count"],
                    "thumb_id": c["thumb_id"],
                    "desde": c["desde"],
                    "hasta": c["hasta"],
                }
            )

    lugares.sort(key=lambda l: -l["count"])
    return lugares


def deducir_viajes(items: list[dict]) -> list[dict]:
    """Segmenta los ítems en viajes basados en saltos temporales (>48h) o geográficos (>300km)."""
    valid_items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        gps = item.get("gps")
        if not gps_valido(gps):
            continue
        ts_str = _ts(item)
        dt = _parse_iso_ts(ts_str)
        if dt is None:
            continue
        valid_items.append((dt, item, float(gps["lat"]), float(gps["lon"])))

    if not valid_items:
        return []

    valid_items.sort(key=lambda x: x[0])

    viajes_raw = []
    current_trip = [valid_items[0]]

    for i in range(1, len(valid_items)):
        prev_dt, prev_item, prev_lat, prev_lon = valid_items[i - 1]
        curr_dt, curr_item, curr_lat, curr_lon = valid_items[i]

        diff_hours = (curr_dt - prev_dt).total_seconds() / 3600.0
        dist_km = haversine_km(prev_lat, prev_lon, curr_lat, curr_lon)

        if diff_hours > 48.0 or dist_km > 300.0:
            if len(current_trip) >= 3:
                viajes_raw.append(current_trip)
            current_trip = [valid_items[i]]
        else:
            current_trip.append(valid_items[i])

    if len(current_trip) >= 3:
        viajes_raw.append(current_trip)

    viajes = []
    for trip in viajes_raw:
        count = len(trip)
        sum_lat = sum(t[2] for t in trip)
        sum_lon = sum(t[3] for t in trip)
        centroide_lat = sum_lat / count
        centroide_lon = sum_lon / count

        timestamps = [_ts(t[1]) for t in trip if _ts(t[1])]
        desde_ts = min(timestamps) if timestamps else _ts(trip[0][1])
        hasta_ts = max(timestamps) if timestamps else _ts(trip[-1][1])

        trip_items = [t[1] for t in trip]
        lugares_viaje = lugares_frecuentes(
            trip_items, min_items=2, zoom=ZOOM_LUGAR
        )
        if len(lugares_viaje) > 5:
            lugares_viaje = lugares_viaje[:5]

        viaje_id = f"viaje_{desde_ts}" if desde_ts else "viaje_desconocido"
        viajes.append(
            {
                "id": viaje_id,
                "desde": desde_ts if desde_ts else None,
                "hasta": hasta_ts if hasta_ts else None,
                "count": count,
                "lat": centroide_lat,
                "lon": centroide_lon,
                "lugares": lugares_viaje,
            }
        )

    viajes.sort(key=lambda v: v.get("desde") or "", reverse=True)
    return viajes
