from pathlib import Path

def test_rediseno_fase1():
    # Contexto: pytest raiz repo, lee Path(__file__).parent/vault_mobile/App.js.
    app_js_path = Path(__file__).parent / "vault_mobile" / "App.js"
    
    assert app_js_path.exists(), f"El archivo {app_js_path} no existe."
    
    content = app_js_path.read_text(encoding="utf-8")

    # Assert: #002e1a y #d4af37 presentes
    assert "#002e1a" in content, "El color #002e1a debe estar presente en el rediseño."
    assert "#d4af37" in content, "El color #d4af37 debe estar presente en el rediseño."

    # Assert: #0f172a #1e293b #3b82f6 ausentes
    assert "#0f172a" not in content, "El color obsoleto #0f172a no debe estar presente."
    assert "#1e293b" not in content, "El color obsoleto #1e293b no debe estar presente."
    assert "#3b82f6" not in content, "El color obsoleto #3b82f6 no debe estar presente."

    # Assert: drawerOpen y Side Menu Drawer ausentes
    assert "drawerOpen" not in content, "La lógica 'drawerOpen' debe estar ausente."
    assert "Side Menu Drawer" not in content, "El componente 'Side Menu Drawer' debe estar ausente."

    # Assert: etiquetas Inicio Carpetas Subir Recuerdos Familia y bottomNav presentes
    assert "Inicio" in content, "La etiqueta 'Inicio' debe estar presente."
    assert "Carpetas" in content, "La etiqueta 'Carpetas' debe estar presente."
    assert "Subir" in content, "La etiqueta 'Subir' debe estar presente."
    assert "Recuerdos" in content, "La etiqueta 'Recuerdos' debe estar presente."
    assert "Familia" in content, "La etiqueta 'Familia' debe estar presente."
    assert "bottomNav" in content, "El componente 'bottomNav' debe estar presente."

    # Assert: view inicial map
    assert "map" in content, "La vista inicial debe ser 'map'."

    assert "paddingBottom: insets.bottom + 84" in content
    assert "role === 'admin'" in content and "openInviteConfig" in content and "openDevices" in content
