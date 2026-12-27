import unittest
import subprocess
import os
from pathlib import Path

# Determinar si Node.js está disponible para ejecutar pruebas sobre JavaScript
def node_is_available():
    try:
        result = subprocess.run(['node', '-v'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return result.returncode == 0
    except Exception:
        return False

HAS_NODE = node_is_available()

class TestRedisenoFase5(unittest.TestCase):
    
    @classmethod
    def setUpClass(cls):
        cls.repo_root = Path(__file__).parent.resolve()
        cls.core_path = cls.repo_root / 'vault_mobile' / 'familiaCore.js'
        cls.app_path = cls.repo_root / 'vault_mobile' / 'App.js'
        
        # Verificar existencia de archivos en rutas relativas correctas
        assert cls.core_path.exists(), f"No se encuentra familiaCore.js en {cls.core_path}"
        assert cls.app_path.exists(), f"No se encuentra App.js en {cls.app_path}"

    def run_node(self, js_code):
        if not HAS_NODE:
            self.skipTest("Node.js no está instalado o no disponible")
            
        full_code = f"""
        const path = require('path');
        const corePath = {repr(str(self.core_path))};
        const familiaCore = require(corePath);
        
        try {{
            const result = (function() {{
                {js_code}
            }})();
            if (result !== undefined) {{
                console.log(JSON.stringify(result));
            }}
        }} catch (e) {{
            console.error(e.message);
            process.exit(1);
        }}
        """
        result = subprocess.run(['node', '-e', full_code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if result.returncode != 0:
            raise Exception(f"Error ejecutando Node.js: {result.stderr.strip()}")
        
        out = result.stdout.strip()
        if not out:
            return None
        import json
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out

    def test_01_familia_core_existe_y_exporta(self):
        code = """
        return typeof familiaCore === 'object' && 
               typeof familiaCore.agruparPersonas === 'function' &&
               typeof familiaCore.colorAvatar === 'function' &&
               typeof familiaCore.resumenCompartida === 'function';
        """
        res = self.run_node(code)
        self.assertTrue(res)

    def test_02_agrupar_personas_forma_real(self):
        code = """
        const devices = [
            {id: 1, name: 'Francisco', role: 'admin', user_id: 'u1', allowed_folders: ['*'], private_folder: 'privado_f', last_seen: '2026-12-26T10:00:00Z'},
            {id: 2, name: 'Ana', role: 'user', user_id: 'u2', allowed_folders: ['Viajes', 'privado_ana'], private_folder: 'privado_ana', last_seen: '2026-12-25T10:00:00Z'},
            {id: 3, name: 'Ana', role: 'user', user_id: 'u2', allowed_folders: ['Viajes', 'Cumple'], private_folder: 'privado_ana', last_seen: '2026-12-26T09:00:00Z'}
        ];
        const personas = familiaCore.agruparPersonas(devices, 1);
        return personas;
        """
        personas = self.run_node(code)
        # Debe agrupar a u1 y u2 (2 personas)
        self.assertEqual(len(personas), 2)
        
        # Buscar Francisco (u1)
        francisco = next((p for p in personas if p['nombre'] == 'Francisco'), None)
        self.assertIsNotNone(francisco)
        self.assertTrue(francisco['esActual'])
        
        # Buscar Ana (u2)
        ana = next((p for p in personas if p['nombre'] == 'Ana'), None)
        self.assertIsNotNone(ana)
        self.assertEqual(ana['numDispositivos'], 2)
        self.assertIn('Viajes', ana['carpetasCompartidas'])
        self.assertIn('Cumple', ana['carpetasCompartidas'])
        self.assertEqual(ana['ultimaActividad'], '2026-12-26T09:00:00Z')
        # Comprobar que NO devuelve user_id directamente en el objeto persona
        self.assertNotIn('user_id', ana)

    def test_03_color_avatar_valido_y_deterministico(self):
        code = """
        const c1 = familiaCore.colorAvatar('Ana');
        const c2 = familiaCore.colorAvatar('Ana');
        const c3 = familiaCore.colorAvatar('Francisco');
        const hexRegex = /^#[0-9A-Fa-f]{6}$/;
        return {
            match1: hexRegex.test(c1),
            match2: hexRegex.test(c3),
            equal: c1 === c2,
            notDefault: c1 !== '#888888'
        };
        """
        res = self.run_node(code)
        self.assertTrue(res['match1'])
        self.assertTrue(res['match2'])
        self.assertTrue(res['equal'])
        self.assertTrue(res['notDefault'])

    def test_04_resumen_compartida_forma_real(self):
        code = """
        const items = [
            {id: 1, context: 'Viajes', timestamp: '2026-01-01T00:00:00Z'},
            {id: 2, context: 'Viajes', timestamp: '2026-06-01T00:00:00Z'},
            {id: 3, context: 'Otra', timestamp: '2026-07-01T00:00:00Z'}
        ];
        const devices = [
            {id: 2, name: 'Ana', role: 'user', allowed_folders: ['Viajes']},
            {id: 1, name: 'Francisco', role: 'admin', allowed_folders: ['Viajes']}
        ];
        return familiaCore.resumenCompartida(items, 'Viajes', devices);
        """
        res = self.run_node(code)
        # Personas = nombres (name) de dispositivos no-admin con 'Viajes' en allowed_folders -> Solo Ana (Francisco es admin)
        self.assertEqual(res['total'], 2)
        self.assertEqual(res['portadaId'], 2)
        self.assertIn('Ana', res['personas'])
        self.assertNotIn('Francisco', res['personas'])

    def test_05_iniciales_y_etiqueta_rol(self):
        code = """
        const ini1 = familiaCore.iniciales('Ana María Gómez');
        const rol1 = familiaCore.etiquetaRol('user');
        const rol2 = familiaCore.etiquetaRol('admin');
        return {ini1, rol1, rol2};
        """
        res = self.run_node(code)
        self.assertEqual(res['ini1'], 'AM')
        self.assertEqual(res['rol1'], 'Familia')
        self.assertEqual(res['rol2'], 'Administrador')

    def test_06_estatico_app_js_familia_core_y_ajustes(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn('familiaCore', app_content)
        self.assertIn('Ajustes', app_content)
        self.assertIn('cog', app_content)

    def test_07_estatico_app_js_agrupar_personas_y_invitar(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn('agruparPersonas', app_content)
        self.assertIn('Invitar a la familia', app_content)
        self.assertIn('pasosInvitar', app_content)

    def test_08_estatico_app_js_personas_dispositivos_y_resumen(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn('Personas y dispositivos', app_content)

    def test_09_estatico_app_js_sin_bloque_compartidas(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertNotIn('>Compartidas<', app_content)
        self.assertNotIn('+ Nueva carpeta', app_content)
        self.assertNotIn('Rejilla', app_content)
        self.assertIn('addFolderBtn', app_content)
        self.assertIn('folderActions', app_content)
        self.assertIn("currentFolder !== 'root'", app_content)
        self.assertIn('>Mapa<', app_content)
        self.assertIn('Compartir', app_content)
        self.assertIn('Nueva carpeta', app_content)

    def test_10_estatico_app_js_compartir_y_chip_mapa(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn('Compartir', app_content)
        self.assertIn('chipMapaCarpeta', app_content)

    def test_11_estatico_app_js_selected_invite_folders(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn('setSelectedInviteFolders', app_content)

    def test_12_estatico_app_js_sin_managing(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertNotIn('Managing:', app_content)

if __name__ == '__main__':
    unittest.main()
