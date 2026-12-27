import unittest
class TestPanelSubidaAbajo(unittest.TestCase):
    def test_bottom(self):
        app=open("vault_mobile/App.js",encoding="utf-8").read()
        self.assertIn("justifyContent: 'flex-end'",app)
        self.assertIn("borderTopLeftRadius: 20",app)
        self.assertIn("paddingBottom: Math.max(insets.bottom, 16)",app)
if __name__=="__main__":
    unittest.main()
