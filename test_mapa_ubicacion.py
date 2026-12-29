import unittest
import os
import shutil
import subprocess

# Rutas RELATIVAS exigidas (patron test_teselas_mapa.py)
LOCATION_CORE_PATH = os.path.join('vault_mobile', 'locationMapCore.js')
APP_JS_PATH = os.path.join('vault_mobile', 'App.js')


class TestMapaUbicacion(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.has_node = shutil.which('node') is not None

    def test_location_core_exists(self):
        self.assertTrue(os.path.exists(LOCATION_CORE_PATH), f"No existe {LOCATION_CORE_PATH}")

    def test_app_js_exists(self):
        self.assertTrue(os.path.exists(APP_JS_PATH), f"No existe {APP_JS_PATH}")

    def test_location_core_logic_via_node(self):
        if not self.has_node:
            self.skipTest('Node.js no disponible')
        script = """
        const core = require('./vault_mobile/locationMapCore.js');
        console.log(core.esGpsValido(41.3874, 2.1686));
        console.log(core.esGpsValido(90, 180));
        console.log(core.esGpsValido(-90, -180));
        console.log(core.esGpsValido(90.1, 0));
        console.log(core.esGpsValido(0, 180.1));
        console.log(core.esGpsValido(NaN, 0));
        console.log(core.esGpsValido('41', 2));
        console.log(core.esGpsValido(null, null));
        const mini = core.getLocationMapHtml({ lat: 41.3874, lon: 2.1686, editable: false, tileTemplate: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', maxZoom: 18, attribution: '© OpenStreetMap contributors' });
        console.log(mini.includes('id="marker"'));
        console.log(mini.includes('41.3874') && mini.includes('2.1686'));
        console.log(mini.includes('tile.openstreetmap.org'));
        console.log(mini.includes('const editable = false'));
        const editor = core.getLocationMapHtml({ lat: 41.3874, lon: 2.1686, editable: true });
        console.log(editor.includes('const editable = true'));
        console.log(editor.includes('location-selected'));
        console.log(editor.includes('ReactNativeWebView.postMessage'));
        """
        res = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
        lines = res.stdout.strip().split('\n')
        self.assertEqual(lines, ['true', 'true', 'true', 'false', 'false', 'false',
                                 'false', 'false', 'true', 'true', 'true', 'true',
                                 'true', 'true', 'true'])

    def test_app_js_content(self):
        with open(APP_JS_PATH, 'r', encoding='utf-8') as f:
            content = f.read()

        # Require del core tras tileCore
        self.assertIn("require('./locationMapCore')", content)
        self.assertLess(content.index("require('./tileCore')"),
                        content.index("require('./locationMapCore')"))

        # Estados del editor tras gpsSaving
        self.assertIn('const [showLocationEditor, setShowLocationEditor] = useState(false);', content)
        self.assertIn('const [selectedGps, setSelectedGps] = useState(null);', content)
        self.assertLess(content.index('gpsSaving, setGpsSaving'),
                        content.index('showLocationEditor, setShowLocationEditor'))

        # Info con GPS valido: mini mapa 180 no editable + boton solo admin/propio
        self.assertIn('height: 180', content)
        self.assertIn('editable: false', content)
        self.assertIn('Editar Ubicación', content)
        self.assertIn("role === 'admin' || previewItem?.owner === myUserId", content)
        self.assertIn('setSelectedGps(fileInfo.gps); setShowLocationEditor(true);', content)

        # Sin GPS se mantienen los inputs actuales
        self.assertIn('Latitud (-90 a 90)', content)
        self.assertIn('Longitud (-180 a 180)', content)

        # Editor: mapa editable, toque selecciona, Cancelar/Guardar con la API
        self.assertIn('editable: true', content)
        self.assertIn("'location-selected'", content)
        self.assertIn('setSelectedGps({ lat: data.lat, lon: data.lon });', content)
        self.assertIn('api.updateItemGps(previewItem.id, lat, lon)', content)
        self.assertIn('setShowLocationEditor(false)', content)


if __name__ == '__main__':
    unittest.main()
