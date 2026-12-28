import unittest
import subprocess
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class TestBotonMas(unittest.TestCase):
    def test_carpetas_core_accion_boton_mas(self):
        try:
            node_check = subprocess.run(["node", "-v"], capture_output=True, text=True)
            if node_check.returncode != 0:
                self.skipTest("Node no disponible")
        except FileNotFoundError:
            self.skipTest("Node no disponible")

        script = """
        const { accionBotonMas } = require('./vault_mobile/carpetasCore');
        console.log(accionBotonMas('carpetas', false, 0)); // crear
        console.log(accionBotonMas('carpetas', false, 1)); // subir
        console.log(accionBotonMas('carpetas', true, 0)); // subir
        console.log(accionBotonMas('recuerdos', false, 0)); // subir
        console.log(accionBotonMas('favoritos', false, 0)); // subir
        """
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, cwd=BASE_DIR)
        self.assertEqual(res.returncode, 0)
        lines = [l.strip() for l in res.stdout.strip().split('\n')]
        self.assertEqual(lines, ['crear', 'subir', 'subir', 'subir', 'subir'])

    def test_app_js_anchors(self):
        path = os.path.join(BASE_DIR, 'vault_mobile', 'App.js')
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
        self.assertIn("handleBotonMas", content)
        self.assertNotIn("destinoModalVisible", content)
        self.assertNotIn("¿En qué carpeta?", content)
        self.assertIn("tab === 'recuerdos' ? currentFolder", content)
        self.assertIn("uploadTargetFolder ?? currentFolder", content)

if __name__ == '__main__':
    unittest.main()
