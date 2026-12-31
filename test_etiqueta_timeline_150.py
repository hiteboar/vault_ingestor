from pathlib import Path


def test_show_context_tag_linea_corregida():
    ruta = Path(__file__).parent / "vault_mobile" / "App.js"
    texto = ruta.read_text(encoding="utf-8")
    lineas = [l for l in texto.splitlines() if "showContextTag" in l]
    assert lineas, "No hay línea showContextTag"
    linea = lineas[0]
    assert "privado_" in linea
    assert "privateFolder" in linea
    assert "typeof item.context === 'string'" in linea
    assert "item.context !== 'root'" in linea
    assert "startsWith('privado_')" in linea
    # forma antigua rechazada: ausente
    assert "!typeof" not in linea
    assert "!== root" not in linea
    assert "contextTag" in texto

