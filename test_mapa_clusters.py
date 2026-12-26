# test_mapa_clusters.py
import json
import os
import subprocess
import unittest


class TestMapaClusters(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.map_core_path = os.path.join("vault_mobile", "mapCore.js")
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

        req_path = self.map_core_path.replace("\\", "/")
        script = f"""
        const mapCore = require('./{req_path}');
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
        return json.loads(res.stdout.strip())

    def test_01_cluster_items_zoom_bajo_y_alto(self):
        res = self.run_node_snippet("""
            const items = [
                { id: 'a', name: 'f1.jpg', context: 'Madrid', timestamp: '2025-12-01T10:00:00Z', gps: { lat: 40.4168, lon: -3.7038 } },
                { id: 'b', name: 'f2.jpg', context: 'Madrid', timestamp: '2025-12-02T10:00:00Z', gps: { lat: 40.4200, lon: -3.7000 } }
            ];
            return {
                low: mapCore.clusterItems(items, 4, 72),
                high: mapCore.clusterItems(items, 16, 72)
            };
        """)
        self.assertEqual(len(res["low"]), 1)
        cluster = res["low"][0]
        self.assertEqual(cluster["count"], 2)
        self.assertEqual(cluster["ids"], ["a", "b"])
        self.assertEqual(cluster["thumbId"], "a")
        self.assertAlmostEqual(cluster["lat"], (40.4168 + 40.4200) / 2, places=6)
        self.assertAlmostEqual(cluster["lon"], (-3.7038 + -3.7000) / 2, places=6)

        self.assertEqual(len(res["high"]), 2)
        self.assertEqual(sorted(c["count"] for c in res["high"]), [1, 1])

    def test_02_cluster_items_sin_gps_fuera(self):
        res = self.run_node_snippet("""
            const items = [
                { id: 'ok', name: 'ok.jpg', context: 'Viaje', timestamp: '2025-10-01T10:00:00Z', gps: { lat: 41.3874, lon: 2.1686 } },
                { id: 'no_gps', name: 'no.jpg', context: 'Viaje', timestamp: '2025-10-01T10:00:00Z' },
                { id: 'null_gps', name: 'n.jpg', context: 'Viaje', timestamp: '2025-10-01T10:00:00Z', gps: null },
                { id: 'bad_gps', name: 'b.jpg', context: 'Viaje', timestamp: '2025-10-01T10:00:00Z', gps: { lat: '41', lon: NaN } },
                { id: 'oor_gps', name: 'o.jpg', context: 'Viaje', timestamp: '2025-10-01T10:00:00Z', gps: { lat: 95, lon: 2 } }
            ];
            return mapCore.clusterItems(items, 10, 72);
        """)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["count"], 1)
        self.assertEqual(res[0]["ids"], ["ok"])
        self.assertEqual(res[0]["thumbId"], "ok")

    def test_03_resumen_lugar(self):
        res = self.run_node_snippet("""
            const conDatos = mapCore.resumenLugar([
                { id: '1', context: 'root', timestamp: '2026-01-15T12:00:00Z' },
                { id: '2', context: 'Asturias', timestamp: '2025-08-10T09:00:00Z' },
                { id: '3', context: 'root', timestamp: '2025-11-20T18:30:00Z' },
                { id: '4', context: 'Asturias', timestamp: '2025-09-05T08:00:00Z' },
                { id: '5', context: 'Madrid', timestamp: 'invalid-date' }
            ]);
            const soloRootSinFechas = mapCore.resumenLugar([
                { id: '6', context: 'root' },
                { id: '7', context: '' }
            ]);
            return { conDatos, soloRootSinFechas };
        """)
        self.assertEqual(res["conDatos"]["count"], 5)
        self.assertEqual(res["conDatos"]["nombre"], "Asturias")
        self.assertEqual(res["conDatos"]["desde"], "2025-08-10T09:00:00Z")
        self.assertEqual(res["conDatos"]["hasta"], "2026-01-15T12:00:00Z")

        self.assertEqual(res["soloRootSinFechas"]["count"], 2)
        self.assertEqual(res["soloRootSinFechas"]["nombre"], "Lugar")
        self.assertIsNone(res["soloRootSinFechas"]["desde"])
        self.assertIsNone(res["soloRootSinFechas"]["hasta"])

    def test_04_format_rango_fechas(self):
        res = self.run_node_snippet("""
            return {
                mismoMes: mapCore.formatRangoFechas('2025-12-01T10:00:00Z', '2025-12-28T20:00:00Z'),
                rango: mapCore.formatRangoFechas('2025-08-10T09:00:00Z', '2026-01-15T12:00:00Z'),
                sinFecha: mapCore.formatRangoFechas(null, null)
            };
        """)
        self.assertEqual(res["mismoMes"], "dic 2025")
        self.assertEqual(res["rango"], "ago 2025 \u2013 ene 2026")
        self.assertEqual(res["sinFecha"], "Sin fecha")

    def test_06_chips_y_filtrar(self):
        js = """
        const items = [
            { id: 'a', context: 'privado_francisco', timestamp: '2026-12-25T10:00:00Z', gps: { lat: 41, lon: 2 } },
            { id: 'b', context: 'Familia', timestamp: '2025-08-01T10:00:00Z', gps: { lat: 41, lon: 2 } },
            { id: 'c', context: 'privado_otra', timestamp: '2025-08-02T10:00:00Z', gps: { lat: 41, lon: 2 } },
            { id: 'd', context: 'root', timestamp: '2026-12-01T10:00:00Z', gps: null },
        ];
        const chips = mapCore.chipsCarpetas(items, 'privado_francisco');
        const mia = mapCore.filtrarItemsMapa(items, { chip: 'mia', privateFolder: 'privado_francisco' }).map(i => i.id);
        const familia = mapCore.filtrarItemsMapa(items, { chip: 'Familia', privateFolder: 'privado_francisco' }).map(i => i.id);
        const sin = mapCore.filtrarItemsMapa(items, { chip: 'sin-ubicacion', privateFolder: 'privado_francisco' }).map(i => i.id);
        return { chips, mia, familia, sin };
        """
        res = self.run_node_snippet(js)
        self.assertEqual([c["id"] for c in res["chips"]], ["todo", "mia", "Familia", "sin-ubicacion"])
        self.assertEqual([c["count"] for c in res["chips"]], [4, 1, 1, 1])
        self.assertEqual(res["mia"], ["a"])
        self.assertEqual(res["familia"], ["b"])
        self.assertEqual(res["sin"], ["d"])

    def test_05_static_app_structure(self):
        if not os.path.exists(self.app_path):
            self.skipTest("vault_mobile/App.js no encontrado en esta parte")

        with open(self.app_path, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertNotIn("unpkg", content, "App.js no debe depender de unpkg")
        self.assertIn("placeSheet", content, "App.js debe incluir placeSheet")
        self.assertIn("renderClusters", content, "App.js debe incluir lógica de cluster")


if __name__ == "__main__":
    unittest.main()
