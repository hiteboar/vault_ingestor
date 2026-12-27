import unittest
class TestToggleRecuerdosVisual(unittest.TestCase):
    def test_visual_sin_cambiar_comportamiento(self):
        app=open("vault_mobile/App.js",encoding="utf-8").read()
        for texto in ["Agrupar carpetas","Agrupado","Todo junto","folder-multiple","timeline-clock-outline","onValueChange={setCompressedMode}","value={compressedMode}","showContextTag={!compressedMode"]:
            self.assertIn(texto,app)
        self.assertNotIn(">Comprimir<",app)
if __name__=="__main__": unittest.main()
