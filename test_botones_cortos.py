import unittest
class TestBotonesCortos(unittest.TestCase):
    def test_textos(self):
        app=open("vault_mobile/App.js",encoding="utf-8").read()
        for texto in [">Subir<",">Invitar<",">Dispositivos<",">Desvincular<",">Revocar otros<","Buscar actualizaciones"]:
            self.assertIn(texto,app)
        for texto in [">Subir en segundo plano<",">Cerrar Sesión y Desvincular<",">Revocar todos menos este<"]:
            self.assertNotIn(texto,app)
if __name__=="__main__":
    unittest.main()
