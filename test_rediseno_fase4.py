import unittest
import shutil
import subprocess
import json
from pathlib import Path

# Comprobación de disponibilidad de Node.js
HAS_NODE = shutil.which('node') is not None

class TestRedisenoFase4(unittest.TestCase):
    
    @classmethod
    def setUpClass(cls):
        cls.repo_root = Path(__file__).parent
        cls.core_js_path = cls.repo_root / 'vault_mobile' / 'previewCore.js'
        cls.app_js_path = cls.repo_root / 'vault_mobile' / 'App.js'

    def run_node(self, snippet):
        if not HAS_NODE:
            self.skipTest("Node.js no está disponible en el PATH")
        
        # Script que carga previewCore.js y ejecuta el snippet que debe imprimir un JSON
        script = f"""
        const core = require({json.dumps(str(self.core_js_path))});
        try {{
            const result = (function() {{
                {snippet}
            }})();
            console.log(JSON.stringify(result !== undefined ? result : null));
        }} catch (e) {{
            console.log(JSON.stringify({{error: e.message}}));
        }}
        """
        res = subprocess.run(['node', '-e', script], capture_output=True, text=True)
        if res.returncode != 0:
            self.fail(f"Node execution failed: {res.stderr}")
        try:
            return json.loads(res.stdout.strip())
        except json.JSONDecodeError:
            self.fail(f"Invalid JSON from node: {res.stdout}")

    # ==================== TESTS DE PREVIEWCORE.JS (Dinámicos vía Node) ====================

    def test_fecha_humana(self):
        snippet = """
        return {
            valida: core.fechaHumana('2026-05-12T14:30:00'),
            nulo: core.fechaHumana(null),
            vacio: core.fechaHumana(''),
            basura: core.fechaHumana('basura')
        };
        """
        res = self.run_node(snippet)
        if res is None: return
        self.assertIn('12 de mayo de 2026', res['valida'])
        self.assertEqual(res['nulo'], 'Sin fecha')
        self.assertEqual(res['vacio'], 'Sin fecha')
        self.assertEqual(res['basura'], 'Sin fecha')

    def test_lugar_humano(self):
        snippet = """
        return {
            lugarStr: core.lugarHumano({lugar: 'Playa'}),
            gpsValido: core.lugarHumano({gps: {lat: 1, lon: 2}}),
            vacio: core.lugarHumano({}),
            nulo: core.lugarHumano(null),
            gpsInvalido: core.lugarHumano({gps: {lat: NaN, lon: 2}})
        };
        """
        res = self.run_node(snippet)
        if res is None: return
        self.assertEqual(res['lugarStr'], 'Playa')
        self.assertEqual(res['gpsValido'], 'Con ubicación')
        self.assertEqual(res['vacio'], 'Sin ubicación')
        self.assertEqual(res['nulo'], 'Sin ubicación')
        self.assertEqual(res['gpsInvalido'], 'Sin ubicación')

    def test_carpeta_humana(self):
        snippet = """
        return {
            timeline: core.carpetaHumana('root', null),
            miTimeline: core.carpetaHumana('privado_x', null),
            familia: core.carpetaHumana('Familia', null)
        };
        """
        res = self.run_node(snippet)
        if res is None: return
        self.assertEqual(res['timeline'], 'Timeline')
        self.assertEqual(res['miTimeline'], 'Mi timeline')
        self.assertEqual(res['familia'], 'Familia')

    def test_destino_subida(self):
        snippet = """
        return {
            root: core.destinoSubida('root', null),
            familia: core.destinoSubida('Familia', null)
        };
        """
        res = self.run_node(snippet)
        if res is None: return
        self.assertEqual(res['root'], 'Mi timeline')
        self.assertEqual(res['familia'], 'Familia')

    def test_miniatura_subida(self):
        snippet = """
        return {
            valida: core.miniaturaSubida({localUri: 'file:///a.jpg', mimeType: 'image/jpeg'}),
            video: core.miniaturaSubida({localUri: 'file:///a.mp4', mimeType: 'video/mp4'}),
            sinUri: core.miniaturaSubida({mimeType: 'image/jpeg'})
        };
        """
        res = self.run_node(snippet)
        if res is None: return
        self.assertEqual(res['valida'], 'file:///a.jpg')
        self.assertIsNone(res['video'])
        self.assertIsNone(res['sinUri'])

    def test_progreso_humano(self):
        snippet = """
        return {
            multiple: core.progresoHumano(150, 2, 5),
            simple: core.progresoHumano(40, 1, 1),
            cero: core.progresoHumano(null, 1, 1)
        };
        """
        res = self.run_node(snippet)
        if res is None: return
        self.assertIn('Archivo 2 de 5', res['multiple'])
        self.assertEqual(res['simple'], '40%')
        self.assertEqual(res['cero'], '0%')

    # ==================== TESTS ESTÁTICOS SOBRE APP.JS ====================

    def test_app_js_imports_and_calls(self):
        self.assertTrue(self.app_js_path.exists(), "Falta el archivo App.js")
        content = self.app_js_path.read_text(encoding='utf-8')
        
        self.assertIn("require('./previewCore')", content)
        self.assertIn("fechaHumana(previewItem.timestamp)", content)
        self.assertIn("lugarHumano(previewItem)", content)
        self.assertIn("carpetaHumana(previewItem.context", content)

    def test_app_js_destino_subida(self):
        content = self.app_js_path.read_text(encoding='utf-8')
        self.assertIn("Se guardará en", content)
        self.assertIn("destinoSubida(currentFolder", content)

    def test_app_js_miniatura_y_destino_texto(self):
        content = self.app_js_path.read_text(encoding='utf-8')
        self.assertIn("miniaturaSubida(actual)", content)
        self.assertIn("Destino: ", content)

    def test_app_js_progreso(self):
        content = self.app_js_path.read_text(encoding='utf-8')
        self.assertIn("progresoHumano(uploadState", content)

    def test_app_js_acciones(self):
        content = self.app_js_path.read_text(encoding='utf-8')
        self.assertIn(">Guardar</Text>", content)
        self.assertIn("Guardar", content)
        self.assertIn("Compartir", content)
        self.assertIn("Info", content)
        self.assertIn("Eliminar", content)
        self.assertIn('accessibilityLabel="Guardar en galería"', content)

    def test_app_js_zoom_intacto(self):
        content = self.app_js_path.read_text(encoding='utf-8')
        self.assertIn("zoomCore", content)
        self.assertIn("imagePanResponder", content)

    def test_app_js_modal_bg_y_idioma(self):
        content = self.app_js_path.read_text(encoding='utf-8')
        self.assertIn("#001a0f", content)
        self.assertNotIn("Download the file", content)

if __name__ == '__main__':
    unittest.main()
