import os
import unittest


class TestImagenesNombre(unittest.TestCase):

    def test_imagenes_nombre(self):
        current_dir = os.path.dirname(__file__)
        app_path = os.path.join(current_dir, "vault_mobile", "App.js")
        with open(app_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertNotIn("Recuerdos", content)
        self.assertIn("tab === 'recuerdos' ? 'Imágenes' : 'Inicio'", content)
        self.assertIn("\n      Imágenes\n", content)
        self.assertIn("tab === 'recuerdos'", content)


if __name__ == "__main__":
    unittest.main()
