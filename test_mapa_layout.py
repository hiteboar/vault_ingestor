import unittest
import subprocess
import shutil
import os
import re

class TestMapaLayout(unittest.TestCase):
    
    @classmethod
    def setUpClass(cls):
        cls.node_path = shutil.which("node")
        cls.repo_dir = "."
        cls.core_path = os.path.join("vault_mobile", "mapLayoutCore.js")
        cls.app_path = os.path.join("vault_mobile", "App.js")

    def test_map_layout_core_and_integration(self):
        # 1. Si hay Node, ejecutamos mapLayoutCore.js y verificamos constantes y salidas
        if self.node_path:
            cmd = [
                self.node_path, 
                "-e", 
                f"const core = require('./vault_mobile/mapLayoutCore.js'); "
                f"console.log(JSON.stringify({{"
                f"  PANEL_BOTTOM: core.PANEL_BOTTOM,"
                f"  ZOOM_TOP_PX: core.ZOOM_TOP_PX,"
                f"  ZOOM_BOTTOM_PX: core.ZOOM_BOTTOM_PX,"
                f"  alturaRetraido: core.alturaPanel('retraido', 650),"
                f"  alturaMedio: core.alturaPanel('medio', 650),"
                f"  alturaExpandido650: core.alturaPanel('expandido', 650),"
                f"  alturaExpandido800: core.alturaPanel('expandido', 800),"
                f"  alturaExpandido915: core.alturaPanel('expandido', 915)"
                f"}}));"
            ]
            
            result = subprocess.run(cmd, cwd=self.repo_dir, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, f"Error ejecutando node: {result.stderr}")
            
            import json
            data = json.loads(result.stdout.strip())
            
            # Asserts requeridos
            self.assertEqual(data["PANEL_BOTTOM"], 0)
            self.assertEqual(data["ZOOM_TOP_PX"], 148)
            self.assertEqual(data["ZOOM_BOTTOM_PX"], 236)
            self.assertEqual(data["alturaRetraido"], 36)
            self.assertEqual(data["alturaMedio"], 190)
            
            # Validaciones para cada altura de ventana (wh) probadas en el script node
            test_whs = [650, 800, 915]
            for wh in test_whs:
                exp_key = f"alturaExpandido{wh}"
                expandido = data[exp_key]
                mapaEstimado = max(320, wh - 190)
                
                # Comprobaciones lógicas solicitadas
                self.assertTrue(expandido == 190 or (mapaEstimado - expandido) >= 244)

        else:
            self.skipTest("Node.js no está disponible en el entorno. Se omite la ejecución real de mapLayoutCore.js")

    def test_app_js_source_code_constraints(self):
        # 2. Verificaciones estáticas sobre vault_mobile/App.js
        self.assertTrue(os.path.exists(self.app_path), "El archivo App.js no existe en la ruta esperada.")
        
        with open(self.app_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Asserts requeridos sobre App.js
        self.assertIn("column-reverse", content, "App.js debe contener 'column-reverse'.")
        self.assertIn("top: OVERLAY_TOP", content, "App.js debe usar 'top: OVERLAY_TOP'.")
        self.assertIn("bottom: PANEL_BOTTOM", content, "App.js debe usar 'bottom: PANEL_BOTTOM'.")
        
        # Comprobar que no existan patrones prohibidos
        self.assertNotIn("insets.top + 8", content, "App. جائزے no debe contener 'insets.top + 8'.")
        self.assertNotIn("top: 52px", content, "App.js no debe contener 'top: 52px' hardcodeado.")
        
        # Comprobar llamadas e importaciones requeridas
        self.assertIn("getMapHtml(ZOOM_TOP_PX, TILE_URL_TEMPLATE, MAX_ZOOM_MAPA)", content, "App.js debe invocar getMapHtml(ZOOM_TOP_PX, TILE_URL_TEMPLATE, MAX_ZOOM_MAPA).")
        
        # Verificar que mapLayoutCore esté importado
        import_pattern = r"(require\(['\"].*mapLayoutCore['\"]\)|\bimport\b.*mapLayoutCore)"
        self.assertTrue(
            re.search(import_pattern, content), 
            "App.js debe importar 'mapLayoutCore'."
        )

if __name__ == "__main__":
    unittest.main()
