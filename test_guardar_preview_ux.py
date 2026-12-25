from pathlib import Path

def test_guardar_preview_ux():
    app_js_path = Path("vault_mobile/App.js")
    assert app_js_path.exists(), "App.js no existe"
    code = app_js_path.read_text(encoding="utf-8")

    # 1. Verificar estado previewActionBusy
    assert "previewActionBusy" in code, "Falta el estado previewActionBusy"

    # 2. Acotar bloque de funciones para verificar su contenido sin mezclar con el lote
    try:
        start_idx = code.index("const handleSavePreview")
        end_idx = code.index("const handleNext", start_idx)
        handlers_block = code[start_idx:end_idx]
    except ValueError:
        # Fallback si cambia la estructura posterior
        handlers_block = code

    assert "requestPermissionsAsync" in handlers_block, "handleSavePreview debe pedir permisos"
    assert "saveToLibraryAsync" in handlers_block, "handleSavePreview debe guardar en galería"
    assert "Formato no compatible" in handlers_block, "handleSavePreview debe validar extensiones"
    assert "Sharing.shareAsync" in handlers_block, "handleSharePreview debe compartir"

    # Verificar que handleDownload clásico ya no está
    assert "handleDownload" not in code, "handleDownload antiguo sigue presente en el código"

    # 3. Acotar zona del modal de preview
    try:
        modal_start = code.index("modalActionsRow")
        modal_end = code.index("{/* Info Modal */}", modal_start)
        modal_block = code[modal_start:modal_end]
    except ValueError:
        modal_block = code

    assert "onPress={handleSavePreview}" in modal_block, "El botón de guardar debe invocar handleSavePreview"
    assert "onPress={handleSharePreview}" in modal_block, "El botón de compartir debe invocar handleSharePreview"
    assert 'name="share-variant"' in modal_block, "Debe usarse el icono share-variant"
    assert 'accessibilityLabel="Guardar en galería"' in modal_block, "Falta accessibilityLabel de Guardar"
    assert 'accessibilityLabel="Compartir"' in modal_block, "Falta accessibilityLabel de Compartir"
    assert "disabled={!previewSrc || previewActionBusy}" in modal_block, "Los botones deben deshabilitarse si está ocupado o sin preview"
    assert ">Guardar<" in modal_block, "Falta la etiqueta visual 'Guardar'"
    assert ">Compartir<" in modal_block, "Falta la etiqueta visual 'Compartir'"

    print("¡Test de UX de guardado y compartir preview pasado con éxito!")
