import unittest
import os
import sys
import shutil

# Rutas RELATIVAS exigidas
TILE_CORE_PATH = os.path.join('vault_mobile', 'tileCore.js')
APP_JS_PATH = os.path.join('vault_mobile', 'App.js')

class TestTeselasMapa(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.has_node = shutil.which('node') is not None

    def test_tile_core_exists(self):
        self.assertTrue(os.path.exists(TILE_CORE_PATH), f"No existe {TILE_CORE_PATH}")

    def test_app_js_exists(self):
        self.assertTrue(os.path.exists(APP_JS_PATH), f"No existe {APP_JS_PATH}")

    def test_tile_core_logic_via_node(self):
        if not self.has_node:
            self.skipTest('Node.js no disponible')
        import subprocess
        # Evaluar tileCore usando node para verificar funciones y constantes
        script = """
        const tc = require('./vault_mobile/tileCore.js');
        console.log(tc.TILE_URL_TEMPLATE);
        console.log(tc.tileUrl(12, 2075, 1525));
        console.log(tc.ATRIBUCION_MAPA);
        console.log(tc.userAgentMapa('1.4.0'));
        console.log(tc.userAgentMapa('invalido.abc'));
        console.log(tc.MAX_ZOOM_MAPA);
        """
        res = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
        lines = res.stdout.strip().split('\n')
        
        self.assertEqual(lines[0], 'https://tile.openstreetmap.org/{z}/{x}/{y}.png')
        self.assertEqual(lines[1], 'https://tile.openstreetmap.org/12/2075/1525.png')
        self.assertEqual(lines[2], '© OpenStreetMap contributors')
        self.assertEqual(lines[3], 'VaultIngestor/1.4.0 (family photo map)')
        self.assertEqual(lines[4], 'VaultIngestor/1.4.0 (family photo map)') # version invalida usa defecto 1.4.0
        self.assertEqual(lines[5], '18')

    def test_app_js_content(self):
        with open(APP_JS_PATH, 'r', encoding='utf-8') as f:
            content = f.read()
            
        # Comprobaciones en App.js
        self.assertNotIn('cartocdn', content, "App.js no debe contener referencias a cartocdn")
        self.assertNotIn('SUBS', content, "App.js no debe contener el array SUBS antiguo")
        
        self.assertIn('userAgent={userAgentMapa(APP_VERSION)}', content)
        self.assertIn('cacheEnabled={true}', content)
        self.assertIn('{ATRIBUCION_MAPA}', content)
        self.assertIn('getMapHtml(ZOOM_TOP_PX, TILE_URL_TEMPLATE, MAX_ZOOM_MAPA)', content)

if __name__ == '__main__':
    unittest.main()
