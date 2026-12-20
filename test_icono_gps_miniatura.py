"""Tarea 41: icono GPS arriba a la derecha en miniaturas con ubicación.

Sin Node en mcserver, las comprobaciones sobre el móvil (React Native)
y el escritorio (JS dentro de console_ui.py) son estáticas: verifican
la condición de GPS válido, la posición, que el icono no bloquea
toques y que solo aparece en imágenes. La verificación visual final
la hace Francisco en la APK.
"""
import pathlib
import re

RAIZ = pathlib.Path(__file__).parent
APP_JS = (RAIZ / "vault_mobile" / "App.js").read_text(encoding="utf-8")
CONSOLE_UI = (RAIZ / "version_desktop" / "console_ui.py").read_text(
    encoding="utf-8")


def test_movil_helper_gps_valido():
    assert "export function tieneGpsValido(item)" in APP_JS
    assert "Number.isFinite(g.lat)" in APP_JS
    assert "Number.isFinite(g.lon)" in APP_JS
    assert "g.lat >= -90 && g.lat <= 90" in APP_JS
    assert "g.lon >= -180 && g.lon <= 180" in APP_JS


def test_movil_icono_solo_imagenes_con_gps():
    assert "const mostrarGps = !isVideo && tieneGpsValido(item);" in APP_JS
    assert 'name="map-marker"' in APP_JS
    assert 'accessibilityLabel="Con ubicación GPS"' in APP_JS


def test_movil_icono_arriba_derecha_sin_bloquear():
    badge = re.search(r"gpsBadge: \{([^}]*)\}", APP_JS)
    assert badge, "falta el estilo gpsBadge"
    estilo = badge.group(1)
    assert "position: 'absolute'" in estilo
    assert "top: 4" in estilo
    assert "right: 4" in estilo
    assert 'pointerEvents="none"' in APP_JS


def test_movil_icono_en_ambas_ramas_y_contexto_baja():
    # Placeholder (miniatura fallida) y rama normal.
    assert APP_JS.count("{gpsBadge}") == 2
    assert "mostrarGps && { top: 28 }" in APP_JS


def test_escritorio_icono_solo_imagenes_con_gps():
    assert "const hasGps = isImage && item.gps" in CONSOLE_UI
    assert "Number.isFinite(item.gps.lat)" in CONSOLE_UI
    assert "Number.isFinite(item.gps.lon)" in CONSOLE_UI
    assert "item.gps.lat >= -90 && item.gps.lat <= 90" in CONSOLE_UI
    assert "item.gps.lon >= -180 && item.gps.lon <= 180" in CONSOLE_UI


def test_escritorio_icono_arriba_derecha_sin_bloquear():
    assert "gpsBadgeHtml" in CONSOLE_UI
    assert "absolute top-3 right-3 z-10 pointer-events-none" in CONSOLE_UI
    assert 'title="Con ubicación GPS"' in CONSOLE_UI
    assert "${gpsBadgeHtml}" in CONSOLE_UI


def test_escritorio_contexto_baja_con_gps():
    assert "${hasGps ? 'top-11' : 'top-3'}" in CONSOLE_UI
