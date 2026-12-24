from pathlib import Path

def test_timeout_tolerancia_fallos():
    base_dir = Path(__file__).resolve().parent
    api_path = base_dir / "vault_mobile" / "api.js"
    app_path = base_dir / "vault_mobile" / "App.js"

    assert api_path.exists(), "Falta api.js"
    assert app_path.exists(), "Falta App.js"

    api_content = api_path.read_text(encoding="utf-8")
    app_content = app_path.read_text(encoding="utf-8")

    assert "TIMEOUT" in api_content or "timeout" in api_content
    assert api_content.count("axios.create") == 1
    assert "uploadFileChunked" in api_content
    assert "uploadFileDirect" in api_content

    assert "datosCargadosRef" in app_content
    assert "setAvisoConexion" in app_content
    assert "handleLogout" in app_content

    assert "e.response?.status === 401" in app_content
    assert "Reintentar" in app_content
    assert "loadData(true)" in app_content
    assert "disabled={loading}" in app_content
    assert "opacity: 0.6" in app_content or "opacity:0.6" in app_content