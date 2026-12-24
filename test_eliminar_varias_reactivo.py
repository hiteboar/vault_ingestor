import json
from pathlib import Path
import shutil
import subprocess
import pytest

RAIZ = Path(__file__).resolve().parent
MOVIL = RAIZ / "vault_mobile"

def _node(script_content):
    if not shutil.which("node"):
        pytest.skip("Node.js no está instalado en el sistema")
    
    res = subprocess.run(
        ["node", "-e", script_content],
        cwd=str(MOVIL),
        capture_output=True,
        text=True
    )
    if res.returncode != 0:
        pytest.fail(f"Error ejecutando Node: {res.stderr}")
    return json.loads(res.stdout)

def test_bulk_delete_core_funcionalidad_y_errores():
    script = """
    const { runBulkDelete } = require('./bulkDeleteCore');

    async function run() {
        const llamadas = [];
        const progresos = [];
        const ids = [1, 2, 3, 4, 5];

        const deleteOne = async (id) => {
            llamadas.push(id);
            if (id === 2 || id === 4) {
                throw new Error('fallo ' + id);
            }
        };

        const onProgress = (prog) => {
            progresos.push(JSON.parse(JSON.stringify(prog)));
        };

        const resultado = await runBulkDelete(ids, deleteOne, onProgress);

        console.log(JSON.stringify({
            deletedIds: resultado.deletedIds,
            failed: resultado.failed,
            progresos,
            llamadas
        }));
    }

    run().catch(err => {
        console.error(err);
        process.exit(1);
    });
    """
    data = _node(script)

    assert data["deletedIds"] == [1, 3, 5]
    
    failed_ids = [f["id"] for f in data["failed"]]
    assert failed_ids == [2, 4]
    assert data["failed"][0]["error"] == "fallo 2"
    assert data["failed"][1]["error"] == "fallo 4"

    assert data["llamadas"] == [1, 2, 3, 4, 5]

    assert len(data["progresos"]) == 5
    for idx, prog in enumerate(data["progresos"]):
        assert prog["done"] == idx + 1
        assert prog["total"] == 5

def test_bulk_delete_core_vacio():
    script = """
    const { runBulkDelete } = require('./bulkDeleteCore');

    async function run() {
        let llamado = false;
        const deleteOne = async (id) => { llamado = true; };
        
        const resultado1 = await runBulkDelete([], deleteOne);
        const resultado2 = await runBulkDelete(null, deleteOne);

        console.log(JSON.stringify({
            resultado1,
            resultado2,
            llamado
        }));
    }

    run().catch(err => {
        console.error(err);
        process.exit(1);
    });
    """
    data = _node(script)

    assert data["resultado1"] == {"deletedIds": [], "failed": []}
    assert data["resultado2"] == {"deletedIds": [], "failed": []}
    assert data["llamado"] is False

def test_app_js_estatico():
    app_path = MOVIL / "App.js"
    if not app_path.exists():
        pytest.skip("App.js no existe en esta entrega parcial")
    
    contenido = app_path.read_text(encoding="utf-8")
    assert "runBulkDelete" in contenido
    assert "Eliminando…" in contenido
    assert "disabled={deleting || downloading}" in contenido
