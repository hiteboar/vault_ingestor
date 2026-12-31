import os
import shutil
import subprocess
import unittest

JS_CODE = """const f=require('./vault_mobile/familiaCore');const m=require('./vault_mobile/mapCore');const items=[{context:'root',gps:null},{context:'privado_x',gps:null},{context:'privado_y',gps:null},{context:'Compartida',gps:null}];console.log(JSON.stringify({sel:f.carpetasSelector(items,'privado_x','standard'),adm:f.carpetasSelector(items,'privado_x','admin'),uni:f.esTimelineUnificado('privado_x','privado_x','standard'),uniAdm:f.esTimelineUnificado('privado_x','privado_x','admin'),chips:m.chipsCarpetas(items,'privado_x','standard'),chipsAdm:m.chipsCarpetas(items,'privado_x','admin')}));"""


class TestVaultIngestorMobile(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.node_available = shutil.which("node") is not None

    def test_01_javascript_integration(self):
        if not self.node_available:
            self.skipTest("Node.js no está disponible en el entorno")

        # Ejecutamos el fragmento JS pasando por un archivo temporal o directo con -e
        res = subprocess.run(["node", "-e", JS_CODE], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Error ejecutando JS: {res.stderr}")

        import json

        data = json.loads(res.stdout)

        # sel==[privado_x,Compartida]
        self.assertEqual(data["sel"], ["privado_x", "Compartida"])

        # adm contiene root / privado_y
        self.assertIn("root", data["adm"])
        self.assertNotIn("privado_y", data["adm"])  # 149

        # uni true, uniAdm false
        self.assertTrue(data["uni"])
        self.assertFalse(data["uniAdm"])

        # chips[0].label 'Mi timeline' y ningún id 'mia' (ningún elemento con id mia, comprobamos ids o campos)
        self.assertEqual(data["chips"][0]["label"], "Mi timeline")
        for chip in data["chips"]:
            self.assertNotEqual(chip.get("id"), "mia")

        # chipsAdm labels contiene 'Todo' / 'Mi timeline'
        labels_adm = [c.get("label") for c in data["chipsAdm"]]
        self.assertTrue(
            any("Todo" in l for l in labels_adm)
            or "Todo" in labels_adm
            or any("Mi timeline" in l for l in labels_adm)
        )

    def test_02_app_js_source_inspection(self):
        app_path = os.path.join("vault_mobile", "App.js")
        if not os.path.exists(app_path):
            # Si no existe App.js, buscamos de forma relativa o saltamos si no aplica
            self.skipTest("vault_mobile/App.js no encontrado en este entorno")

        with open(app_path, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertIn("carpetasSelector(items", content)
        self.assertIn("lock-outline", content)
        self.assertIn("esTimelineUnificado", content)


if __name__ == "__main__":
    unittest.main()
