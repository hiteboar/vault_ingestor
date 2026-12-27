import unittest
import os

class TestBotonesAnadir(unittest.TestCase):
    def setUp(self):
        self.app_path = 'vault_mobile/App.js'
        if os.path.exists(self.app_path):
            with open(self.app_path, 'r', encoding='utf-8') as f:
                self.content = f.read()
        else:
            self.content = ""

    def test_textos_cortos_presentes(self):
        self.assertIn("Cualquier archivo", self.content)
        self.assertIn("Tu galería", self.content)
        self.assertIn("Fotos/Vídeos", self.content)

    def test_textos_largos_ausentes(self):
        self.assertNotIn("Documentos y cualquier archivo", self.content)
        self.assertNotIn("Desde tu galería", self.content)
        self.assertNotIn("Fotos / Vídeos", self.content)

    def test_estilos_menu(self):
        self.assertIn("minWidth: 200", self.content)
        self.assertIn("maxWidth: '86%'", self.content)
        self.assertIn("flexShrink: 1", self.content)

    def test_number_of_lines(self):
        self.assertEqual(self.content.count("numberOfLines={1}"), 13)

    def test_accessibility_labels(self):
        self.assertIn("Subir archivos", self.content)
        self.assertIn("Subir fotos o vídeos", self.content)

if __name__ == '__main__':
    unittest.main()
