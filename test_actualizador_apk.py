"""Tarea 40: «Instalar ahora» no reaccionaba al actualizar la APK.

Sin Node en mcserver, las comprobaciones sobre el móvil (React
Native/Expo) son estáticas: verifican que la descarga se valida, que
el intent de instalación es el específico sin FLAG_ACTIVITY_NEW_TASK
(que con startActivityForResult volvía cancelado sin mostrar el
instalador), que una cancelación inmediata produce error claro, que
el modal se cierra antes de lanzar el instalador y que los fallbacks
no tragan errores. La verificación final la hace Francisco en la APK.
"""
import pathlib
import re

RAIZ = pathlib.Path(__file__).parent
UPDATER = (RAIZ / "vault_mobile" / "updater.js").read_text(encoding="utf-8")
APP_JS = (RAIZ / "vault_mobile" / "App.js").read_text(encoding="utf-8")
APP_JSON = (RAIZ / "vault_mobile" / "app.json").read_text(encoding="utf-8")


def _seccion(texto, inicio, fin=None):
    i = texto.index(inicio)
    j = len(texto) if fin is None else texto.index(fin, i)
    return texto[i:j]


def test_permiso_instalacion_declarado():
    assert "android.permission.REQUEST_INSTALL_PACKAGES" in APP_JSON
    assert '"package": "com.pccom.vaultingestor"' in APP_JSON


def test_descarga_valida_estado_tamano_y_cabecera():
    descarga = _seccion(UPDATER, "export const downloadApk",
                        "export const cancelDownload")
    assert "expectedSize = 0" in descarga
    assert "result.status < 200 || result.status >= 300" in descarga
    assert "info.size !== expectedSize" in descarga
    assert "cabecera.startsWith('UEsD')" in descarga
    assert "currentDownloadResumable = null" in descarga
    assert "finally" in descarga


def test_instalacion_intent_especifico_sin_new_task():
    instalacion = _seccion(UPDATER, "export const installApk",
                           "export const openInstallPermissionSettings")
    assert "contentUri.startsWith('content://')" in instalacion
    assert instalacion.index("android.intent.action.INSTALL_PACKAGE") < \
        instalacion.index("android.intent.action.VIEW")
    assert "flags: FLAG_GRANT_READ_URI_PERMISSION" in instalacion
    assert "268435456" not in instalacion
    assert "FLAG_ACTIVITY_NEW_TASK" not in instalacion
    assert "'android.intent.extra.RETURN_RESULT': true" in instalacion
    assert "application/vnd.android.package-archive" in UPDATER


def test_cancelacion_inmediata_error_claro_no_silencio():
    instalacion = _seccion(UPDATER, "export const installApk",
                           "export const openInstallPermissionSettings")
    assert "UMBRAL_CANCELACION_INMEDIATA_MS = 900" in UPDATER
    assert "resultado.resultCode === 0" in instalacion
    assert "duracion < UMBRAL_CANCELACION_INMEDIATA_MS" in instalacion
    assert "Android no abrió el instalador" in instalacion
    assert "Instalar aplicaciones desconocidas" in instalacion


def test_fallbacks_no_tragan_errores():
    ajustes = _seccion(UPDATER, "export const openInstallPermissionSettings",
                       "export const shareApk")
    compartir = _seccion(UPDATER, "export const shareApk")
    assert "MANAGE_UNKNOWN_APP_SOURCES" in ajustes
    assert "throw new Error" in ajustes
    assert "package:com.pccom.vaultingestor" in ajustes
    assert "throw new Error" in compartir
    assert "Sharing.isAvailableAsync" in compartir


def test_app_cierra_modal_antes_de_instalar_y_no_duplica():
    manejador = _seccion(APP_JS, "const handleInstallUpdate",
                         "const handleStartDownloadUpdate")
    assert "if (installingRef.current) return;" in manejador
    assert "resultado.resultCode === 0" in manejador
    assert manejador.index("setUpdateModalVisible(false)") < \
        manejador.index("await updater.installApk(targetUri)")
    assert "updateDownloadState.downloadedUri" in manejador
    # Ajustes/compartir con await y alerta si fallan.
    assert "await updater.openInstallPermissionSettings()" in manejador
    assert "await updater.shareApk(targetUri)" in manejador
    assert manejador.count("Alert.alert('Error'") >= 2


def test_app_pasa_tamano_esperado_y_boton_con_feedback():
    assert "}, updateInfo.apkSize || 0);" in APP_JS
    assert "disabled={isInstalling}" in APP_JS
    assert "Instalando..." in APP_JS
    assert "Instalar ahora" in APP_JS
