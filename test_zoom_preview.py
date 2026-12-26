# test_zoom_preview.py
import subprocess
import os
import unittest

class TestZoomPreview(unittest.TestCase):
    
    @classmethod
    def setUpClass(cls):
        cls.zoom_core_path = os.path.join("vault_mobile", "zoomCore.js")
        cls.app_path = os.path.join("vault_mobile", "App.js")
        
        # Comprobar disponibilidad de Node.js
        try:
            res = subprocess.run(["node", "-v"], capture_output=True, text=True, timeout=5)
            cls.has_node = res.returncode == 0
        except Exception:
            cls.has_node = False

    def run_node_snippet(self, js_code):
        if not self.has_node:
            self.skipTest("Node.js no disponible en el entorno")
        
        script = f"""
        const zoomCore = require('./{self.zoom_core_path}');
        try {{
            const result = (function() {{
                {js_code}
            }})();
            console.log(JSON.stringify(result));
        }} catch (e) {{
            console.error(JSON.stringify({{ error: e.message }}));
            process.exit(1);
        }}
        """
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=5)
        if res.returncode != 0:
            raise RuntimeError(f"Error ejecutando Node: {res.stderr}")
        import json
        return json.loads(res.stdout.strip())

    def test_01_clamp_scale(self):
        res = self.run_node_snippet("""
            return {
                low: zoomCore.clampScale(0.5),
                normal: zoomCore.clampScale(2.5),
                high: zoomCore.clampScale(10)
            };
        """)
        self.assertEqual(res["low"], 1.0)
        self.assertEqual(res["normal"], 2.5)
        self.assertEqual(res["high"], 4.0)

    def test_02_clamp_offset(self):
        res = self.run_node_snippet("""
            return {
                scale1: zoomCore.clampOffset({x: 100, y: 100}, 1, 300, 300),
                scale2: zoomCore.clampOffset({x: 500, y: -500}, 3, 300, 300),
                normal: zoomCore.clampOffset({x: 20, y: 20}, 2, 300, 300)
            };
        """)
        # Escala 1 -> Offset forzado a 0,0
        self.assertEqual(res["scale1"], {"x": 0, "y": 0})
        # Escala 3 con contenedor 300x300 -> límites max: (300 * 2) / 2 = 300
        self.assertEqual(res["scale2"], {"x": 300, "y": -300})
        # Escala 2 con contenedor 300x300 -> límites max: (300 * 1) / 2 = 150 (20 está dentro)
        self.assertEqual(res["normal"], {"x": 20, "y": 20})

    def test_03_pinch_distance(self):
        res = self.run_node_snippet("""
            const t = [{pageX: 0, pageY: 0}, {pageX: 30, pageY: 40}];
            return zoomCore.pinchDistance(t);
        """)
        self.assertAlmostEqual(res, 50.0)

    def test_04_next_double_tap_scale(self):
        res = self.run_node_snippet("""
            return {
                fromMin: zoomCore.nextDoubleTapScale(1.0),
                fromZoomed: zoomCore.nextDoubleTapScale(2.5)
            };
        """)
        self.assertEqual(res["fromMin"], 2.5)
        self.assertEqual(res["fromMin"], 2.5)
        self.assertEqual(res["fromZoomed"], 1.0)

    def test_05_static_app_structure(self):
        """Verifica mediante análisis estático que App.js integre correctamente el zoom y la estructura requerida."""
        if not os.path.exists(self.app_path):
            self.skipTest("vault_mobile/App.js no encontrado en esta parte")
            
        with open(self.app_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 1. Comprobar require de zoomCore
        self.assertIn("zoomCore", content, "App.js debe requerir zoomCore")
        
        # 2. Comprobar uso de Animated y Animated.View transform
        self.assertIn("Animated", content, "App.js debe importar/usar Animated")
        self.assertIn("transform", content, "App.js debe usar transform en el visor de imagen")

        # 3. Comprobar función de reseteo / cierre de preview
        self.assertIn("resetPreviewZoom", content, "App.js debe definir resetPreviewZoom")
        
        # 4. Comprobar integridad de vídeo con useNativeControls
        self.assertIn("useNativeControls", content, "El reproductor de vídeo debe conservar useNativeControls intacto")

if __name__ == "__main__":
    unittest.main()
