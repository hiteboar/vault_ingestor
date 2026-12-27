import os
import unittest
import pytest
from pydantic import ValidationError
from api.main import LocationUpdate

BASE = os.path.dirname(os.path.abspath(__file__))

class TestEditarGpsInfo(unittest.TestCase):
    def test_rangos(self):
        self.assertEqual(LocationUpdate(lat=41.0, lon=2.0).lat, 41.0)
        with self.assertRaises(ValidationError):
            LocationUpdate(lat=91.0, lon=0.0)
        with self.assertRaises(ValidationError):
            LocationUpdate(lat=0.0, lon=181.0)
    def test_ui_info(self):
        app = open(os.path.join(BASE, "vault_mobile", "App.js"), encoding="utf-8").read()
        api = open(os.path.join(BASE, "vault_mobile", "api.js"), encoding="utf-8").read()
        self.assertIn("updateItemGps", api)
        self.assertIn("Guardar ubicación", app)
        self.assertIn("lat < -90", app)
        self.assertIn("setItems", app)

if __name__ == "__main__":
    unittest.main()
