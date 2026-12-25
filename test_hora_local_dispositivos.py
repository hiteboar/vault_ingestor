"""
Test para la Tarea 81 vault_ingestor: «UX: hora local en la lista de dispositivos vinculados».
Verifica que las fechas `last_seen` e `linked_at` (recibidas en UTC ISO con Z desde el backend)
se formateen correctamente en hora local utilizando el helper formatDeviceActivity,
incorporando un fallback seguro para entornos sin soporte completo de Intl y umbrales relativos.
La verificación visual final de la APK la realiza Francisco en el dispositivo físico.
"""

import pathlib
import pytest

RAIZ = pathlib.Path(__file__).parent
APP_JS = RAIZ / "vault_mobile" / "App.js"


def test_helper_existe_y_valida_fecha():
    assert APP_JS.exists(), "El archivo vault_mobile/App.js debe existir"
    contenido = APP_JS.read_text(encoding="utf-8")

    # Extraer el cuerpo del helper formatDeviceActivity para aislar sus aserciones
    inicio = contenido.find("function formatDeviceActivity(isoValue)")
    assert inicio != -1, "El helper formatDeviceActivity debe estar definido en App.js"
    
    fin = contenido.find("function safeDecodeURIComponent", inicio)
    assert fin != -1, "Debe encontrarse la función safeDecodeURIComponent tras el helper"
    
    helper_code = contenido[inicio:fin]

    assert "function formatDeviceActivity(isoValue)" in helper_code
    assert "new Date(isoValue)" in helper_code
    assert "Number.isNaN(date.getTime())" in helper_code
    assert "return '—'" in helper_code


def test_helper_formato_local_es_es():
    contenido = APP_JS.read_text(encoding="utf-8")
    inicio = contenido.find("function formatDeviceActivity(isoValue)")
    fin = contenido.find("function safeDecodeURIComponent", inicio)
    helper_code = contenido[inicio:fin]

    # Comprobaciones del bloque try con toLocaleString en es-ES y el fallback local
    assert "toLocaleString('es-ES'" in helper_code
    assert "day: '2-digit'" in helper_code
    assert "month: '2-digit'" in helper_code
    assert "year: 'numeric'" in helper_code
    assert "hour: '2-digit'" in helper_code
    assert "minute: '2-digit'" in helper_code
    assert "hour12: false" in helper_code
    assert "date.getHours()" in helper_code
    assert "date.getMinutes()" in helper_code


def test_helper_umbrales_relativos_y_futuro():
    contenido = APP_JS.read_text(encoding="utf-8")
    inicio = contenido.find("function formatDeviceActivity(isoValue)")
    fin = contenido.find("function safeDecodeURIComponent", inicio)
    helper_code = contenido[inicio:fin]

    assert "diffMs < 0" in helper_code
    assert "ahora mismo" in helper_code
    assert "diffMin < 60" in helper_code
    assert "diffH < 24" in helper_code


def test_render_item_dispositivos_usa_helper():
    contenido = APP_JS.read_text(encoding="utf-8")

    assert "const lastActivity = formatDeviceActivity(item.last_seen || item.linked_at);" in contenido
    assert "const lastActivity = item.last_seen || item.linked_at || '—';" not in contenido
    assert "Última actividad: {lastActivity}" in contenido
