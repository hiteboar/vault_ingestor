import json
import os
import re
import shutil
import subprocess
import unittest


class TestMapaLayout(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.node_path = shutil.which("node")
        cls.repo_dir = "."
        cls.core_path = os.path.join("vault_mobile", "mapLayoutCore.js")
        cls.app_path = os.path.join("vault_mobile", "App.js")

    def test_map_layout_core_and_integration(self):
        self.assertTrue(
            os.path.exists(self.core_path),
            "El archivo mapLayoutCore.js no existe en la ruta relativa esperada.",
        )

        if not self.node_path:
            self.skipTest(
                "Node.js no está disponible en el entorno. Se omite la ejecución real de mapLayoutCore.js."
            )

        cmd = [
            self.node_path,
            "-e",
            (
                "const core = require('./vault_mobile/mapLayoutCore.js'); "
                "console.log(JSON.stringify({"
                "  PANEL_BOTTOM: core.PANEL_BOTTOM,"
                "  ZOOM_TOP_PX: core.ZOOM_TOP_PX,"
                "  ZOOM_BOTTOM_PX: core.ZOOM_BOTTOM_PX,"
                "  alturaRetraido: core.alturaPanel('retraido', 650),"
                "  alturaMedio: core.alturaPanel('medio', 650),"
                "  alturaExpandido650: core.alturaPanel('expandido', 650),"
                "  alturaExpandido800: core.alturaPanel('expandido', 800),"
                "  alturaExpandido915: core.alturaPanel('expandido', 915)"
                "}));"
            ),
        ]

        result = subprocess.run(
            cmd, cwd=self.repo_dir, capture_output=True, text=True
        )
        self.assertEqual(
            result.returncode, 0, f"Error ejecutando node: {result.stderr}"
        )

        data = json.loads(result.stdout.strip())

        self.assertEqual(data["PANEL_BOTTOM"], 0)
        self.assertEqual(data["ZOOM_TOP_PX"], 56)
        self.assertEqual(data["ZOOM_BOTTOM_PX"], 144)
        self.assertEqual(data["alturaRetraido"], 36)
        self.assertEqual(data["alturaMedio"], 190)

        for wh in (650, 800, 915):
            expandido = data[f"alturaExpandido{wh}"]
            mapa_estimado = max(320, wh - 190)
            self.assertTrue(
                expandido == 190 or (mapa_estimado - expandido) >= 152,
                f"Altura expandida inválida ({expandido}) para wh={wh} y mapaEstimado={mapa_estimado}.",
            )

    def test_app_js_source_code_constraints(self):
        self.assertTrue(
            os.path.exists(self.app_path),
            "El archivo App.js no existe en la ruta relativa esperada.",
        )

        with open(self.app_path, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertIn(
            "top: OVERLAY_TOP",
            content,
            "App.js debe usar 'top: OVERLAY_TOP'.",
        )
        self.assertRegex(content, r"top: OVERLAY_TOP,\s+left: 0,\s+right: 0,")
        self.assertIn("paddingHorizontal: 0", content)
        self.assertRegex(content, r"left: 0,\s+zIndex: 21,")
        self.assertIn("bottom: sheetHeight,", content)
        self.assertNotIn("+ 84 + (panelState", content)
        self.assertIn(
            "bottom: PANEL_BOTTOM",
            content,
            "App.js debe usar 'bottom: PANEL_BOTTOM'.",
        )
        self.assertIn(
            "getMapHtml(ZOOM_TOP_PX, TILE_URL_TEMPLATE, MAX_ZOOM_MAPA)",
            content,
            "App.js debe invocar getMapHtml(ZOOM_TOP_PX, TILE_URL_TEMPLATE, MAX_ZOOM_MAPA).",
        )

        import_pattern = r"(require\(['\"].*mapLayoutCore['\"]\)|\bimport\b.*mapLayoutCore)"
        self.assertTrue(
            re.search(import_pattern, content),
            "App.js debe importar 'mapLayoutCore'.",
        )

        for forbidden in (
            "insets.top + 8",
            "top: 52px",
            "column-reverse",
            "mapPeriodo",
            "sliderAncho",
            "periodosDisponibles",
        ):
            self.assertNotIn(
                forbidden,
                content,
                f"App.js no debe contener '{forbidden}'.",
            )

        for required in (
            "chipsCarpetas",
            "mapFitRequest",
            "solicitarAjusteMapa",
            "window.mapFitRequest",
            "lastFitRequest",
            "cambiarChip",
        ):
            self.assertIn(
                required,
                content,
                f"App.js debe contener '{required}'.",
            )


if __name__ == "__main__":
    unittest.main()
