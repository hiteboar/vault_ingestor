from pathlib import Path
import re


RAIZ = Path(__file__).parent


def _leer(ruta_relativa: str) -> str:
    return (RAIZ / ruta_relativa).read_text(encoding="utf-8")


def test_qr_js_existe():
    ruta = RAIZ / "vault_mobile" / "qr.js"
    assert ruta.exists(), "Falta el archivo vault_mobile/qr.js"


def test_qr_js_exporta_qrmatrix_y_qrcode():
    contenido = _leer("vault_mobile/qr.js")
    assert re.search(r"\bexport\b.*\bqrMatrix\b", contenido), (
        "vault_mobile/qr.js debe exportar qrMatrix"
    )
    assert re.search(r"\bexport\b.*\bQrCode\b", contenido), (
        "vault_mobile/qr.js debe exportar QrCode"
    )


def test_qr_js_no_contiene_urls_externas_ni_qrserver():
    contenido = _leer("vault_mobile/qr.js").lower()
    assert "http://" not in contenido, "vault_mobile/qr.js no debe contener 'http://'"
    assert "https://" not in contenido, "vault_mobile/qr.js no debe contener 'https://'"
    assert "qrserver" not in contenido, "vault_mobile/qr.js no debe contener 'qrserver'"


def test_app_js_no_contiene_qrserver_e_importa_qr_local():
    contenido = _leer("vault_mobile/App.js")
    assert "qrserver" not in contenido.lower(), (
        "vault_mobile/App.js no debe contener 'qrserver'"
    )
    assert "from './qr'" in contenido, (
        "vault_mobile/App.js debe importar el módulo local con \"from './qr'\""
    )


def test_app_js_contiene_flujo_de_invitacion_y_conexion():
    contenido = _leer("vault_mobile/App.js")
    assert "Conectar mi galería" in contenido, (
        "vault_mobile/App.js debe contener 'Conectar mi galería'"
    )
    assert "exchangeInvite" in contenido, (
        "vault_mobile/App.js debe contener 'exchangeInvite'"
    )
    assert "vault-mobile://connect" in contenido or "parseInviteLink" in contenido, (
        "vault_mobile/App.js debe contener 'vault-mobile://connect' o 'parseInviteLink'"
    )


def test_app_js_contiene_gestion_de_dispositivos():
    contenido = _leer("vault_mobile/App.js")
    assert "fetchDevices" in contenido or "Dispositivos" in contenido, (
        "vault_mobile/App.js debe contener 'fetchDevices' o 'Dispositivos'"
    )
    assert "revokeDevice" in contenido or "Revocar" in contenido, (
        "vault_mobile/App.js debe contener 'revokeDevice' o 'Revocar'"
    )


def test_api_js_contiene_funciones_y_rutas_de_autenticacion():
    contenido = _leer("vault_mobile/api.js")
    assert "exchangeInvite" in contenido, (
        "vault_mobile/api.js debe contener 'exchangeInvite'"
    )
    assert "fetchDevices" in contenido, (
        "vault_mobile/api.js debe contener 'fetchDevices'"
    )
    assert "revokeDevice" in contenido, (
        "vault_mobile/api.js debe contener 'revokeDevice'"
    )
    assert "/api/auth/exchange" in contenido, (
        "vault_mobile/api.js debe contener '/api/auth/exchange'"
    )
    assert "/api/auth/devices" in contenido, (
        "vault_mobile/api.js debe contener '/api/auth/devices'"
    )


def test_doc_login_un_toque_funnel_existe_y_documenta_requisitos():
    ruta = RAIZ / "docs" / "login-un-toque-funnel.md"
    assert ruta.exists(), "Falta el archivo docs/login-un-toque-funnel.md"
    contenido = ruta.read_text(encoding="utf-8")
    assert "tailscale funnel" in contenido.lower(), (
        "docs/login-un-toque-funnel.md debe contener 'tailscale funnel'"
    )
    assert "PUBLIC_URL" in contenido, (
        "docs/login-un-toque-funnel.md debe contener 'PUBLIC_URL'"
    )
    assert "aprobación" in contenido.lower(), (
        "docs/login-un-toque-funnel.md debe indicar que no se activa sin aprobación"
    )