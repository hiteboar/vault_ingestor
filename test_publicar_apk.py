import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

_SCRIPT = Path(__file__).parent / "scripts" / "publicar_apk.py"
_SPEC = importlib.util.spec_from_file_location("publicar_apk", _SCRIPT)
publicar_apk = importlib.util.module_from_spec(_SPEC)
sys.modules["publicar_apk"] = publicar_apk
_SPEC.loader.exec_module(publicar_apk)


class TestPublicarApk(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_version(self):
        self.assertEqual(publicar_apk.validar_version("1.2.3"), "1.2.3")
        for invalida in ("v1.2.3", "1.2", "01.2.3"):
            with self.assertRaises(publicar_apk.ErrorPublicacion):
                publicar_apk.validar_version(invalida)
        self.assertEqual(publicar_apk.comparar_version("1.2.4", "1.2.3"), 1)
        self.assertEqual(publicar_apk.comparar_version("1.2.3", "1.2.3"), 0)
        self.assertEqual(publicar_apk.comparar_version("1.2.3", "1.2.4"), -1)

    def test_bump(self):
        mobile = self.tmp / "vault_mobile"
        mobile.mkdir(parents=True)
        app_json = mobile / "app.json"
        pkg_json = mobile / "package.json"
        app_js = mobile / "App.js"
        app_json.write_text(
            json.dumps({"expo": {"version": "1.4.5", "android": {"versionCode": 19}}}),
            encoding="utf-8",
        )
        pkg_json.write_text(json.dumps({"version": "1.4.5"}), encoding="utf-8")
        app_js.write_text("const APP_VERSION='1.4.5';\n", encoding="utf-8")

        res = publicar_apk.bump_archivos(self.tmp, "1.4.6", False)
        self.assertEqual(res["version_code"], 20)
        datos_app = json.loads(app_json.read_text(encoding="utf-8"))
        self.assertEqual(datos_app["expo"]["version"], "1.4.6")
        self.assertEqual(datos_app["expo"]["android"]["versionCode"], 20)
        self.assertEqual(
            json.loads(pkg_json.read_text(encoding="utf-8"))["version"], "1.4.6"
        )
        self.assertIn("APP_VERSION='1.4.6'", app_js.read_text(encoding="utf-8"))

        res_rep = publicar_apk.bump_archivos(self.tmp, "1.4.6", False)
        self.assertEqual(res_rep["version_code"], 20)

        with self.assertRaises(publicar_apk.ErrorPublicacion):
            publicar_apk.bump_archivos(self.tmp, "1.4.0", False)

        res_dry = publicar_apk.bump_archivos(self.tmp, "1.4.7", dry_run=True)
        self.assertEqual(res_dry["version_code"], 21)
        datos_tras_dry = json.loads(app_json.read_text(encoding="utf-8"))
        self.assertEqual(datos_tras_dry["expo"]["version"], "1.4.6")
        self.assertEqual(datos_tras_dry["expo"]["android"]["versionCode"], 20)

    def test_plantillas(self):
        pr = publicar_apk.plantilla_pr("1.4.6", "abc", 1024, "OK")
        for esperado in ("1.4.6", "abc", "condición 3", "Pixel"):
            self.assertIn(esperado, pr)
        rel = publicar_apk.plantilla_release("1.4.6", "abc", 1024)
        for esperado in ("1.4.6", "abc"):
            self.assertIn(esperado, rel)

    def test_retencion(self):
        import time
        mtimes = [1000, 2000, 3000, 4000]
        for i, m in enumerate(mtimes, start=1):
            p = self.tmp / f"vault-mobile-v1.0.{i}.apk"
            p.write_bytes(b"data")
            __import__('os').utime(p, (m, m))
        
        sobrantes = publicar_apk.apk_a_borrar(self.tmp, 2)
        nombres = [p.name for p in sobrantes]
        self.assertEqual(nombres, ["vault-mobile-v1.0.2.apk", "vault-mobile-v1.0.1.apk"])
        
        publicar_apk.fase_limpiar(self.tmp, 2, dry_run=True)
        self.assertTrue((self.tmp / "vault-mobile-v1.0.1.apk").exists())
        
        publicar_apk.fase_limpiar(self.tmp, 2, dry_run=False)
        self.assertFalse((self.tmp / "vault-mobile-v1.0.1.apk").exists())
        self.assertFalse((self.tmp / "vault-mobile-v1.0.2.apk").exists())
        self.assertTrue((self.tmp / "vault-mobile-v1.0.3.apk").exists())
        self.assertTrue((self.tmp / "vault-mobile-v1.0.4.apk").exists())

    def test_buscar_url(self):
        url = publicar_apk._buscar_url_apk({'a': [{'artifacts': {'buildUrl': 'https://x/y.apk'}}]})
        self.assertEqual(url, 'https://x/y.apk')
        res_none = publicar_apk._buscar_url_apk({'a': 1})
        self.assertIsNone(res_none)

    def test_publicar_simulacion(self):
        apk = self.tmp / 'vault-mobile-v1.4.6.apk'
        apk.write_bytes(b'x')
        res = publicar_apk.fase_publicar(self.tmp, '1.4.6', apk, self.tmp, 999, False, True)
        self.assertFalse(res['publicado'])

    def test_build_local(self):
        destino = self.tmp / 'vault-mobile-v1.4.6.apk'
        cmd_local = publicar_apk.comando_build(destino, local=True)
        self.assertIn('--local', cmd_local)
        self.assertEqual(cmd_local[cmd_local.index('--output') + 1], str(destino))
        self.assertIn('preview', cmd_local)
        cmd_cloud = publicar_apk.comando_build(destino, local=False)
        self.assertNotIn('--local', cmd_cloud)
        # dry-run local no ejecuta nada y devuelve el destino
        res = publicar_apk.fase_build(self.tmp, '1.4.6', self.tmp, True, local=True)
        self.assertEqual(res, destino)
        code = publicar_apk.main(['--fase', 'build', '--version', '1.4.6',
                                  '--local', '--dry-run',
                                  '--tmp-dir', str(self.tmp),
                                  '--repo-dir', str(self.tmp)])
        self.assertEqual(code, 0)

    def test_retencion_releases(self):
        def rel(tag):
            return {"id": tag, "tag_name": tag,
                    "assets": [{"name": f"vault-mobile-{tag}.apk"}]}
        releases = [rel("v1.4.3"), rel("v1.4.6"), rel("v1.4.5"),
                    rel("v1.4.4"), {"id": 9, "tag_name": "v9.9.9",
                                     "assets": [{"name": "notas.txt"}]}]
        eliminar = publicar_apk.releases_a_eliminar(releases, conservar=2)
        self.assertEqual([r["tag_name"] for r in eliminar],
                         ["v1.4.4", "v1.4.3"])

    def test_main(self):
        code_dry = publicar_apk.main(['--fase', 'limpiar', '--dry-run', '--tmp-dir', str(self.tmp)])
        self.assertEqual(code_dry, 0)
        code_err = publicar_apk.main([])
        self.assertEqual(code_err, 1)

if __name__ == '__main__':
    unittest.main()
