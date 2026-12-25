import json
import struct
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent
VAULT_MOBILE = RAIZ / "vault_mobile"
APP_JSON = VAULT_MOBILE / "app.json"
ASSETS_DIR = VAULT_MOBILE / "assets"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
COLOR_FONDO = "#002e1a"

ASSETS_ESPERADOS = [
    ("icon.png", 1024, 1024),
    ("adaptive-icon.png", 1024, 1024),
    ("splash.png", 1242, 2436),
    ("favicon.png", 48, 48),
]


def _leer_dimensiones_png(ruta: Path) -> tuple[int, int]:
    with ruta.open("rb") as f:
        cabecera = f.read(24)

    assert len(cabecera) == 24, f"{ruta.name} es demasiado pequeño para ser un PNG válido"
    assert cabecera[:8] == PNG_SIGNATURE, f"{ruta.name} no tiene firma PNG válida"
    assert cabecera[12:16] == b"IHDR", f"{ruta.name} no comienza con chunk IHDR"

    ancho, alto = struct.unpack(">II", cabecera[16:24])
    return ancho, alto


def _cargar_expo_config() -> dict:
    assert APP_JSON.is_file(), f"No existe {APP_JSON}"
    datos = json.loads(APP_JSON.read_text(encoding="utf-8"))
    assert "expo" in datos and isinstance(datos["expo"], dict)
    return datos["expo"]


@pytest.mark.parametrize("nombre,ancho_esperado,alto_esperado", ASSETS_ESPERADOS)
def test_png_existe_y_tiene_dimensiones_correctas(
    nombre: str, ancho_esperado: int, alto_esperado: int
) -> None:
    ruta = ASSETS_DIR / nombre
    assert ruta.is_file(), f"Falta el asset requerido: {ruta}"

    ancho, alto = _leer_dimensiones_png(ruta)
    assert (ancho, alto) == (
        ancho_esperado,
        alto_esperado,
    ), f"{nombre}: esperado {ancho_esperado}x{alto_esperado}, obtenido {ancho}x{alto}"


def test_app_json_referencia_icon_y_favicon() -> None:
    expo = _cargar_expo_config()

    assert expo.get("icon") == "./assets/icon.png"
    assert expo.get("web", {}).get("favicon") == "./assets/favicon.png"

    assert (VAULT_MOBILE / expo["icon"]).is_file()
    assert (VAULT_MOBILE / expo["web"]["favicon"]).is_file()


def test_app_json_splash_configurado() -> None:
    expo = _cargar_expo_config()
    splash = expo.get("splash", {})

    assert splash.get("image") == "./assets/splash.png"
    assert splash.get("resizeMode") == "contain"
    assert str(splash.get("backgroundColor", "")).lower() == COLOR_FONDO
    assert (VAULT_MOBILE / splash["image"]).is_file()


def test_app_json_android_adaptive_icon_configurado() -> None:
    expo = _cargar_expo_config()
    adaptive_icon = expo.get("android", {}).get("adaptiveIcon", {})

    assert adaptive_icon.get("foregroundImage") == "./assets/adaptive-icon.png"
    assert str(adaptive_icon.get("backgroundColor", "")).lower() == COLOR_FONDO
    assert (VAULT_MOBILE / adaptive_icon["foregroundImage"]).is_file()
