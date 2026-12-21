import importlib.util
from pathlib import Path

# Carga del módulo desde Path(__file__).parent/scripts/ci_local.py usando importlib.util
scripts_path = Path(__file__).parent / "scripts" / "ci_local.py"
spec = importlib.util.spec_from_file_location("ci_local", scripts_path)
ci_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_local)

filtrar_requirements = ci_local.filtrar_requirements
resumen_pytest = ci_local.resumen_pytest


def test_ci_local_behavior():
    # 1. filtrar_requirements
    reqs_input = "requests==1\npywebview==5\nPystray==0.19\npytest"
    resultado_reqs = filtrar_requirements(reqs_input)

    assert "requests" in resultado_reqs
    assert "pytest" in resultado_reqs
    assert "pywebview" not in resultado_reqs
    assert "pystray" not in resultado_reqs

    # 2. resumen_pytest (caso con salida estándar)
    output_pytest = "a\n\n== 3 passed ==\n"
    assert resumen_pytest(output_pytest) == "== 3 passed =="

    # 3. resumen_pytest (caso sin salida)
    assert resumen_pytest("") == "Sin salida de pytest"
