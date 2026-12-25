#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from pathlib import Path
import re

def test_galeria_refresh_y_vacio():
    app_js_path = Path(__file__).parent / "vault_mobile" / "App.js"
    assert app_js_path.exists(), "App.js no existe"
    code = app_js_path.read_text(encoding="utf-8")

    # 1. Verificar import de RefreshControl en bloque react-native
    assert "RefreshControl" in code, "Falta el componente RefreshControl en App.js"
    assert re.search(r"import\s+\{[^}]*RefreshControl[^}]*\}\s+from\s+'react-native';", code), "RefreshControl no está importado desde 'react-native'"

    # 2. Verificar estado refreshing y onRefresh con loadData(false)
    assert "const [refreshing, setRefreshing] = useState(false);" in code, "Falta estado refreshing"
    assert "const onRefresh = async () => {" in code, "Falta la función onRefresh"
    assert "await loadData(false);" in code, "onRefresh no invoca await loadData(false)"
    assert "setRefreshing(false);" in code, "onRefresh no restablece setRefreshing(false)"

    # 3. Verificar bloque galería principal y FlatList
    flatlist_match = re.search(r"<FlatList\s+data\=\{getProcessedItems\(\)\}.*?windowSize=\{7\}", code, re.DOTALL)
    if not flatlist_match:
        # Fallotolerancia si windowSize no está pegado exactamente, buscamos un bloque mayor de FlatList
        flatlist_match = re.search(r"<FlatList\s+data\=\{getProcessedItems\(\)\}.*?renderItem=\{renderRow\}", code, re.DOTALL)
    
    assert flatlist_match, "No se encontró el bloque FlatList principal con getProcessedItems"
    flatlist_block = flatlist_match.group(0)

    assert "refreshControl={" in flatlist_block, "FlatList no contiene refreshControl"
    assert "refreshing={refreshing}" in flatlist_block, "refreshing={refreshing} ausente en FlatList"
    assert "onRefresh={onRefresh}" in flatlist_block, "onRefresh={onRefresh} ausente en FlatList"
    assert "colors={['#3b82f6']}" in flatlist_block or "colors={["#3b82f6"]}" in flatlist_block, "Color de refresh incorrecto"
    assert "tintColor="#3b82f6"" in flatlist_block or "tintColor='#3b82f6'" in flatlist_block, "tintColor incorrecto"
    assert "flexGrow: 1" in flatlist_block, "contentContainerStyle no incluye flexGrow: 1"

    # 4. Verificar textos y acciones del estado vacío
    assert "No files in this folder" not in code, "El texto antiguo en inglés sigue presente"
    assert "No hay archivos en esta carpeta" in code, "Falta el texto de estado vacío en español"
    assert "folder-open-outline" in code, "Falta icono folder-open-outline"
    
    assert "Subir archivos" in code, "Falta el botón 'Subir archivos'"
    assert "setUploadMenuVisible(true)" in code, "El botón 'Subir archivos' no abre el menú de subida"
    assert 'accessibilityLabel="Subir archivos"' in code, "Falta accessibilityLabel en Subir archivos"

    assert "Crear carpeta" in code, "Falta el botón 'Crear carpeta'"
    assert "setNewFolderModal(true)" in code, "El botón 'Crear carpeta' no abre el modal de carpeta"
    assert 'accessibilityLabel="Crear carpeta"' in code, "Falta accessibilityLabel en Crear carpeta"

    # 5. Verificar estilos
    assert "emptyStateContainer:" in code, "Falta estilo emptyStateContainer"
    assert "emptyStateText:" in code, "Falta estilo emptyStateText"
    assert "emptyStateActions:" in code, "Falta estilo emptyStateActions"
    assert "emptyActionBtn:" in code, "Falta estilo emptyActionBtn"
    assert "emptyActionBtnSecondary:" in code, "Falta estilo emptyActionBtnSecondary"
    assert "emptyActionText:" in code, "Falta estilo emptyActionText"

    print("¡Todas las verificaciones del test de galería refresh y vacío han pasado con éxito!")

if __name__ == "__main__":
    test_galeria_refresh_y_vacio()
