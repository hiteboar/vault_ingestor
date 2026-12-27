import json
import re
import subprocess
import unittest
from pathlib import Path


def node_is_available():
    try:
        result = subprocess.run(
            ['node', '-v'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        return result.returncode == 0
    except Exception:
        return False


HAS_NODE = node_is_available()


class TestActualizaciones(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.repo_root = Path(__file__).parent.resolve()
        cls.policy_path = cls.repo_root / 'vault_mobile' / 'updatePolicy.js'
        cls.app_path = cls.repo_root / 'vault_mobile' / 'App.js'

        assert cls.policy_path.exists(), f"No se encuentra updatePolicy.js en {cls.policy_path}"
        assert cls.app_path.exists(), f"No se encuentra App.js en {cls.app_path}"

    def run_node(self, js_code):
        if not HAS_NODE:
            self.skipTest("Node.js no está instalado o no disponible")

        full_code = f"""
        const policyPath = {repr(str(self.policy_path))};
        const updatePolicy = require(policyPath);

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
        result = subprocess.run(
            ['node', '-e', full_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if result.returncode != 0:
            raise Exception(f"Error ejecutando Node.js: {result.stderr.strip()}")

        out = result.stdout.strip()
        if not out:
            return None
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out

    def test_01_update_policy_exporta_api(self):
        code = """
        return {
            claveTipo: typeof updatePolicy.CLAVE_ULTIMA_COMPROBACION,
            claveNoVacia: typeof updatePolicy.CLAVE_ULTIMA_COMPROBACION === 'string' && updatePolicy.CLAVE_ULTIMA_COMPROBACION.length > 0,
            claveValidaSecureStore: /^[A-Za-z0-9._-]+$/.test(updatePolicy.CLAVE_ULTIMA_COMPROBACION),
            claveAvisadaValida: /^[A-Za-z0-9._-]+$/.test(updatePolicy.CLAVE_VERSION_AVISADA || ''),
            tieneDebeAvisar: typeof updatePolicy.debeAvisarVersion === 'function',
            tieneNormalizar: typeof updatePolicy.normalizarVersion === 'function',
            tieneTextoEstado: typeof updatePolicy.textoEstadoActualizacion === 'function',
        };
        """
        res = self.run_node(code)
        self.assertEqual(res['claveTipo'], 'string')
        self.assertTrue(res['claveNoVacia'])
        self.assertTrue(res['claveValidaSecureStore'])
        self.assertTrue(res['claveAvisadaValida'])
        self.assertTrue(res['tieneDebeAvisar'])
        self.assertTrue(res['tieneNormalizar'])
        self.assertTrue(res['tieneTextoEstado'])

    def test_02_debe_avisar_version_una_vez_por_version(self):
        code = """
        return {
            ausente: updatePolicy.debeAvisarVersion(null, '1.4.3'),
            vacia: updatePolicy.debeAvisarVersion('', '1.4.3'),
            igual: updatePolicy.debeAvisarVersion('1.4.3', '1.4.3'),
            igualConV: updatePolicy.debeAvisarVersion('v1.4.3', '1.4.3'),
            distinta: updatePolicy.debeAvisarVersion('1.4.2', 'v1.4.3'),
            nuevaVacia: updatePolicy.debeAvisarVersion('1.4.2', ''),
            nuevaNula: updatePolicy.debeAvisarVersion('1.4.2', null),
            normalizada: updatePolicy.normalizarVersion(' v1.4.3 '),
        };
        """
        res = self.run_node(code)
        self.assertTrue(res['ausente'])
        self.assertTrue(res['vacia'])
        self.assertFalse(res['igual'])
        self.assertFalse(res['igualConV'])
        self.assertTrue(res['distinta'])
        self.assertFalse(res['nuevaVacia'])
        self.assertFalse(res['nuevaNula'])
        self.assertEqual(res['normalizada'], '1.4.3')

    def test_04_texto_estado_actualizacion_todos_los_estados(self):
        code = """
        return {
            buscando: updatePolicy.textoEstadoActualizacion('buscando', '1.3.0', null),
            alDia: updatePolicy.textoEstadoActualizacion('al-dia', '1.3.0', null),
            nueva: updatePolicy.textoEstadoActualizacion('nueva', '1.3.0', '1.4.0'),
            nuevaConV: updatePolicy.textoEstadoActualizacion('nueva', '1.3.0', 'v1.4.0'),
            error: updatePolicy.textoEstadoActualizacion('error', '1.3.0', null),
            sinComprobar: updatePolicy.textoEstadoActualizacion('sin-comprobar', '1.3.0', null),
        };
        """
        res = self.run_node(code)
        self.assertIn('Buscando', res['buscando'])
        self.assertIn('al día', res['alDia'].lower())
        self.assertIn('1.3.0', res['alDia'])
        self.assertIn('1.4.0', res['nueva'])
        self.assertNotIn('vv1.4.0', res['nuevaConV'])
        self.assertIn('No se pudo comprobar', res['error'])
        self.assertIn('Sin comprobar', res['sinComprobar'])

    def test_05_estatico_app_js_imports_y_secure_store(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn("require('./updatePolicy')", app_content)
        self.assertIn("expo-secure-store", app_content)
        self.assertIn("SecureStore.getItemAsync(CLAVE_ULTIMA_COMPROBACION)", app_content)
        self.assertIn("SecureStore.setItemAsync(CLAVE_ULTIMA_COMPROBACION", app_content)
        self.assertIn("SecureStore.getItemAsync(CLAVE_VERSION_AVISADA)", app_content)
        self.assertIn("SecureStore.setItemAsync(CLAVE_VERSION_AVISADA", app_content)
        self.assertIn("debeAvisarVersion(", app_content)
        self.assertNotIn("debeComprobarAuto", app_content)
        self.assertIn("textoEstadoActualizacion(", app_content)

    def test_06_estatico_app_js_sin_modal_en_auto(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        match = re.search(
            r"const handleCheckUpdate = async \(manual = false\) => \{(.*?)^\s*\};",
            app_content,
            flags=re.DOTALL | re.MULTILINE,
        )
        self.assertIsNotNone(match, "No se encontró handleCheckUpdate en App.js")
        cuerpo = match.group(1)
        self.assertIn("if (manual)", cuerpo)
        self.assertRegex(
            cuerpo,
            r"if\s*\(\s*manual\s*\)\s*\{\s*setUpdateModalVisible\(true\)",
        )
        self.assertNotIn("handleStartDownloadUpdate", cuerpo)
        self.assertNotIn("downloadApk", cuerpo)

    def test_07_estatico_app_js_tarjeta_primera_boton_y_punto_ajustes(self):
        app_content = self.app_path.read_text(encoding='utf-8')
        self.assertIn("Buscar actualizaciones", app_content)
        self.assertIn("Nueva versión {updateInfo.latestVersion} disponible", app_content)
        self.assertIn("Actualización disponible", app_content)

        self.assertIn("<ScrollView", app_content)
        self.assertIn("contentContainerStyle={[styles.statsContainer", app_content)
        self.assertIn("showsVerticalScrollIndicator={true}", app_content)
        idx_stats = app_content.find("styles.statsContainer")
        idx_card = app_content.find("Actualizaciones App", idx_stats)
        idx_familia = app_content.find("{role === 'admin' && (", idx_stats)
        self.assertGreater(idx_stats, -1)
        self.assertGreater(idx_card, idx_stats)
        self.assertGreater(idx_familia, idx_card, "La tarjeta de Actualizaciones debe ir primero en statsContainer")


if __name__ == '__main__':
    unittest.main()
