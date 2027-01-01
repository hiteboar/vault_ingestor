# Archivo: /home/peco/sistema-multiagente/repos/vault_ingestor/tests/test_carpetas_elementos.py
import unittest
import subprocess
import json
import os

class TestCarpetasElementos(unittest.TestCase):
    """
    Pruebas para vault_ingestor: validación de lógica de carpetas y elementos.
    Requiere node instalado en el entorno.
    """

    @unittest.skipIf(not os.system("node -v > /dev/null 2>&1") == 0, "Node.js no instalado")
    def test_logica_carpetas_js(self):
        js_code = """
        const c=require('./vault_mobile/carpetasCore');
        const items=[{id:'1',context:'root'},{id:'2',context:'privado_x'},{id:'3',context:'privado_y'},{id:'4',context:'Compartida'}];
        console.log(JSON.stringify({
            adm:c.listaCarpetas(items,{Vacia:{}},'privado_x','admin'),
            std:c.listaCarpetas(items,{Vacia:{}},'privado_x','standard'),
            tog:Array.from(c.toggleSeleccion(new Set(['A']),'B')),
            ids:c.idsDeCarpetas(items,['Compartida','privado_x'])
        }));
        """
        
        # Ejecución del envoltorio JS
        result = subprocess.check_output(['node', '-e', js_code], text=True)
        data = json.loads(result)

        # Asserts de lógica
        # adm: root, privado_x, Compartida, Vacia, privado_y
        self.assertIn('root', [x['name'] for x in data['adm']])
        self.assertIn('privado_x', [x['name'] for x in data['adm']])
        self.assertIn('Compartida', [x['name'] for x in data['adm']])
        self.assertIn('Vacia', [x['name'] for x in data['adm']])
        self.assertNotIn('privado_y', [x['name'] for x in data['adm']])  # 149

        # std: sin root/privado_y, con Vacia
        self.assertNotIn('root', [x['name'] for x in data['std']])
        self.assertNotIn('privado_y', [x['name'] for x in data['std']])
        self.assertIn('Vacia', [x['name'] for x in data['std']])

        # tog: A, B
        self.assertCountEqual(data['tog'], ['A', 'B'])

        # ids: 2, 4
        self.assertCountEqual(data['ids'], ['2', '4'])

    def test_estatico_acciones_carpetas(self):
        app=open('vault_mobile/App.js',encoding='utf-8').read()
        for texto in ['>Abrir<','>Mapa<','>Compartir<','onLongPress','Descargar carpetas','Eliminar carpetas']:
            self.assertIn(texto,app)

if __name__ == '__main__':
    unittest.main()
