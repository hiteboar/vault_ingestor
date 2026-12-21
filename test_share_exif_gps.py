"""Tarea 44: Share Intent con EXIF y GPS intactos."""
import json
import pathlib
import shutil
import subprocess

import pytest
from PIL import Image

try:
    import piexif
    HAS_PIEXIF = True
except ImportError:
    HAS_PIEXIF = False

from core.ingest import register_saved_file
from core.media_metadata import extract_gps


def test_register_saved_file_gps_fallback(tmp_path):
    img_path = tmp_path / "test_no_exif.jpg"
    img = Image.new("RGB", (100, 100), color="red")
    img.save(img_path, "JPEG")

    valid_fallback = {"lat": 40.4, "lon": -3.7}
    result = register_saved_file(img_path, hash_index=None, gps_fallback=valid_fallback)
    assert result.gps == valid_fallback

    invalid_fallback = {"lat": 999, "lon": 0}
    result_invalid = register_saved_file(img_path, hash_index=None, gps_fallback=invalid_fallback)
    assert result_invalid.gps is None


def test_register_saved_file_exif_gps_overrides_fallback(tmp_path):
    if not HAS_PIEXIF:
        pytest.skip("piexif no está instalado")

    img_path = tmp_path / "test_exif.jpg"
    img = Image.new("RGB", (100, 100), color="blue")
    img.save(img_path, "JPEG")

    def to_deg(val):
        d = int(val)
        m = int((val - d) * 60)
        s = int(((val - d) * 60 - m) * 60000)
        return ((d, 1), (m, 1), (s, 1000))

    gps_ifd = {
        piexif.GPSIFD.GPSLatitudeRef: b"N",
        piexif.GPSIFD.GPSLatitude: to_deg(41.0),
        piexif.GPSIFD.GPSLongitudeRef: b"W",
        piexif.GPSIFD.GPSLongitude: to_deg(3.0),
    }
    exif_dict = {"GPS": gps_ifd}
    exif_bytes = piexif.dump(exif_dict)
    piexif.insert(exif_bytes, str(img_path))

    fallback = {"lat": 10.0, "lon": 10.0}
    result = register_saved_file(img_path, hash_index=None, gps_fallback=fallback)
    
    assert result.gps is not None
    assert pytest.approx(result.gps["lat"], abs=0.1) == 41.0
    assert pytest.approx(result.gps["lon"], abs=0.1) == -3.0


def test_extract_gps_heic_mock(tmp_path, monkeypatch):
    heic_path = tmp_path / "test.heic"
    heic_path.write_bytes(b"dummy_heic_bytes")

    class DummyTag:
        def __init__(self, values):
            self.values = values

    class DummyExifFile:
        def __init__(self, *args, **kwargs):
            pass

        def get(self, item, default=None):
            tags = {
                "GPS GPSLatitudeRef": DummyTag("N"),
                "GPS GPSLatitude": DummyTag([40, 24, 0]),
                "GPS GPSLongitudeRef": DummyTag("W"),
                "GPS GPSLongitude": DummyTag([3, 42, 0]),
            }
            return tags.get(item, default)

        def __getitem__(self, item):
            tags = {
                "GPS GPSLatitudeRef": DummyTag("N"),
                "GPS GPSLatitude": DummyTag([40, 24, 0]),
                "GPS GPSLongitudeRef": DummyTag("W"),
                "GPS GPSLongitude": DummyTag([3, 42, 0]),
            }
            return tags.get(item)

    import exifread
    monkeypatch.setattr(exifread, "process_file", lambda f, details=True: DummyExifFile())

    gps = extract_gps(heic_path)
    assert gps is not None
    assert pytest.approx(gps["lat"], abs=0.01) == 40.4
    assert pytest.approx(gps["lon"], abs=0.01) == -3.7



RAIZ = pathlib.Path(__file__).parent
MOVIL = RAIZ / "vault_mobile"


def test_cola_conserva_gps_y_no_inventa_cero():
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js no está disponible en el entorno")
    script = (
        "const core = require('./uploadQueueCore');\n"
        "const e1 = core.createEntry({id: '1', localUri: 'u1', name: 'n1', gpsLat: 40.4, gpsLon: -3.7}, 0);\n"
        "const e2 = core.createEntry({id: '2', localUri: 'u2', name: 'n2', gpsLat: null, gpsLon: null}, 0);\n"
        "const e3 = core.createEntry({id: '3', localUri: 'u3', name: 'n3', gpsLat: 999, gpsLon: 0}, 0);\n"
        "const res = [ [e1.gpsLat, e1.gpsLon], [e2.gpsLat, e2.gpsLon], [e3.gpsLat, e3.gpsLon] ];\n"
        "console.log(JSON.stringify(res));\n"
    )
    resultado = subprocess.run(
        [node_bin, "-e", script],
        cwd=str(MOVIL),
        capture_output=True,
        text=True,
        check=True
    )
    datos = json.loads(resultado.stdout.strip())
    assert datos == [[40.4, -3.7], [None, None], [None, 0]]

def test_cableado_gps_compartir():
    app_content = (MOVIL / "App.js").read_text(encoding="utf-8")
    api_js_content = (MOVIL / "api.js").read_text(encoding="utf-8")
    upload_queue_content = (MOVIL / "uploadQueue.js").read_text(encoding="utf-8")
    main_py_content = (RAIZ / "api" / "main.py").read_text(encoding="utf-8")

    assert "gpsLat: asset.gpsLat" in app_content
    assert "Sin fecha ni ubicacion en el origen" in app_content
    assert "gps_lat" in api_js_content
    assert "gps_lon" in api_js_content
    assert "gpsLat: entry.gpsLat" in upload_queue_content
    assert "gps_fallback" in main_py_content
    assert "gps_lat" in main_py_content


def test_gps_fallback_bool_rechazado(tmp_path):
    img_path = tmp_path / "bool.jpg"
    Image.new("RGB", (10, 10)).save(img_path, "JPEG")
    result = register_saved_file(img_path, hash_index=None, gps_fallback={"lat": True, "lon": False})
    assert result.gps is None
