import unittest
import os

class TestMapaFlickering(unittest.TestCase):
    def test_app_js_render_clusters(self):
        app_path = os.path.join('vault_mobile', 'App.js')
        self.assertTrue(os.path.exists(app_path), "vault_mobile/App.js debe existir")
        
        with open(app_path, 'r', encoding='utf-8') as f:
            content = f.read()
            
        start_idx = content.find('function renderClusters(')
        self.assertNotEqual(start_idx, -1, "Debe existir renderClusters")
        
        end_idx = content.find('function render(', start_idx)
        if end_idx == -1:
            segment = content[start_idx:]
        else:
            segment = content[start_idx:end_idx]
            
        # 1. No innerHTML en renderClusters
        self.assertNotIn('markersEl.innerHTML', segment, "No se debe usar innerHTML en renderClusters")
        
        # 2. pinCache presente
        self.assertIn('pinCache', content, "pinCache debe estar definido en el archivo")
        self.assertIn('pinCache', segment, "pinCache debe usarse en renderClusters")
        
        # 3. Clave por mundo usando sx ajustado / gx basado en celda de mundo
        self.assertIn('zoom + \':\' + gx + \':\' + gy', segment, "La clave del cluster debe incluir zoom, gx y gy estables")
        
        # 4. Guarda de src por thumb y reutilización
        self.assertIn('entry.thumb !== c.thumb', segment, "Debe validar si el thumb cambió antes de reasignar src")
        
        # 5. Retirada de obsoletos
        self.assertIn('markersEl.removeChild', segment, "Debe retirar los marcadores obsoletos del DOM")
        self.assertIn('delete pinCache', segment, "Debe limpiar del pinCache las claves no usadas")

if __name__ == '__main__':
    unittest.main()
