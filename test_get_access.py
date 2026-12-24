# test_get_access.py
import sys
import unittest
from pathlib import Path

# Asegurar que la raíz está en el path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from scripts.get_access import parse_env, es_url_local, ejecutar

class TestGetAccess(unittest.TestCase):

    def test_parse_env(self):
        contenido = "API_PORT=8001\nPUBLIC_URL=https://mi.ts.net\nENABLE_REMOTE_ACCESS=true\n# Comentario\n"
        resultado = parse_env(contenido)
        self.assertEqual(resultado['API_PORT'], '8001')
        self.assertEqual(resultado['PUBLIC_URL'], 'https://mi.ts.net')
        self.assertEqual(resultado['ENABLE_REMOTE_ACCESS'], 'true')

    def test_es_url_local(self):
        self.assertTrue(es_url_local(""))
        self.assertTrue(es_url_local("http://localhost:8001"))
        self.assertTrue(es_url_local("http://127.0.0.1:8001"))
        self.assertTrue(es_url_local("http://192.168.1.50:8001"))
        self.assertTrue(es_url_local("http://10.0.0.5:8001"))
        self.assertFalse(es_url_local("https://mi-vault.ts.net"))

    def test_403_inmediato(self):
        llamadas = [0]
        def mock_fetch(url):
            llamadas[0] += 1
            return 403, {}
        
        def mock_sleep(secs):
            raise AssertionError("No se debe dormir en 403")

        env = {'API_PORT': '8001'}
        code, lines = ejecutar(env, mock_fetch, mock_sleep)
        self.assertEqual(code, 0)
        self.assertEqual(llamadas[0], 1)
        self.assertIn("ADMIN DEVICE ALREADY LINKED", lines[0])

    def test_200_con_public_url(self):
        def mock_fetch(url):
            return 200, {"pin": "123456", "url": "https://mi.ts.net", "expires_in": 300, "recovered": False}
        
        def mock_sleep(secs):
            raise AssertionError("No se debe dormir con PUBLIC_URL")

        env = {'API_PORT': '8001', 'PUBLIC_URL': 'https://mi.ts.net'}
        code, lines = ejecutar(env, mock_fetch, mock_sleep)
        self.assertEqual(code, 0)
        self.assertIn("URL: https://mi.ts.net", lines[0])
        self.assertIn("PIN: 123456", lines[1])

    def test_legado_remote_reintenta(self):
        respuestas = [
            (200, {"pin": "111", "url": "http://localhost:8001"}),
            (200, {"pin": "222", "url": "https://remoto.ts.net"})
        ]
        contador = [0]
        dormido = [0]

        def mock_fetch(url):
            r = respuestas[min(contador[0], len(respuestas)-1)]
            contador[0] += 1
            return r

        def mock_sleep(secs):
            dormido[0] += 1

        env = {'API_PORT': '8001', 'ENABLE_REMOTE_ACCESS': 'true'}
        code, lines = ejecutar(env, mock_fetch, mock_sleep)
        self.assertEqual(code, 0)
        self.assertGreater(dormido[0], 0)
        self.assertIn("URL: https://remoto.ts.net", lines[0])
        self.assertIn("PIN: 222", lines[1])

    def test_http_500_sin_reintentos(self):
        def mock_fetch(url):
            return 500, {}

        def mock_sleep(secs):
            raise AssertionError("No se debe dormir en HTTP 500")

        env = {'API_PORT': '8001'}
        code, lines = ejecutar(env, mock_fetch, mock_sleep)
        self.assertEqual(code, 1)
        self.assertIn("Error HTTP 500", lines[0])

    def test_conexion_persistente_acotada(self):
        def mock_fetch(url):
            raise ConnectionError("Refused")

        intentos_sleep = [0]
        def mock_sleep(secs):
            intentos_sleep[0] += 1

        env = {'API_PORT': '8001'}
        code, lines = ejecutar(env, mock_fetch, mock_sleep)
        self.assertEqual(code, 1)
        self.assertEqual(intentos_sleep[0], 9)  # 10 intentos total = 9 sleeps
        self.assertIn("Error de conexión con la API", lines[0])
        self.assertNotIn("Cloudflare", lines[0])
        self.assertNotIn("Timeout", lines[0])

if __name__ == '__main__':
    unittest.main()