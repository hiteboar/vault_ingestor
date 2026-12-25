from pathlib import Path

def test_seleccion_multiple_ux():
    repo_dir = Path(__file__).parent
    app_js_path = repo_dir / "vault_mobile" / "App.js"
    assert app_js_path.exists(), "App.js debe existir"

    content = app_js_path.read_text(encoding="utf-8")

    # Aislar la sección del header de selección para aserciones específicas
    start_idx = content.find("{selectionMode ? (")
    end_idx = content.find("\n      ) : (\n        <View style={[styles.header, { paddingTop: Math.max(insets.top, 16) + 10 }]}>", start_idx)
    assert start_idx != -1 and end_idx != -1, "Debe encontrarse el bloque de selectionMode"
    
    header_section = content[start_idx:end_idx]

    # Aserciones lógicas sobre funciones
    assert "const getVisibleSelectableItems = () => getProcessedItems().flatMap(r => r.type === 'row' ? r.items : []).filter(i => !i.isFolder);" in content
    assert "const selectAllVisible = () => {" in content
    assert "const selectNone = () => {" in content
    assert "visible.forEach(i => next.add(i.id));" in content
    assert "visibleIds.forEach(id => next.delete(id));" in content
    assert "deleting || downloading" in content

    # Aserciones sobre UI / Header de selección
    assert "selectAllVisible" in header_section
    assert "selectNone" in header_section
    assert "Todo" in header_section
    assert "Ninguno" in header_section
    assert 'accessibilityLabel="Seleccionar todo lo visible"' in header_section
    assert 'accessibilityLabel="Deseleccionar todo lo visible"' in header_section
    assert 'accessibilityLabel="Descargar seleccionados"' in header_section
    assert 'accessibilityLabel="Eliminar seleccionados"' in header_section
    assert "Descargar" in header_section
    assert "Eliminar" in header_section
    assert "handleBulkDownload" in header_section
    assert "handleBulkDelete" in header_section
