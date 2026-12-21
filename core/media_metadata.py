"""Extraccion de fecha real (EXIF/MP4/nombre) y GPS compartida.

Antes vivia en api/main.py y solo la usaba la API: el bot de Telegram
guardaba sin fecha real ni GPS. Al vivir en core/, bot y API ingieren
con los mismos criterios (tarea 30).
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    import exifread
except ImportError:
    exifread = None

try:
    import piexif
except ImportError:
    piexif = None

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass


def extract_mp4_creation_time(file_path: Path) -> Optional[str]:
    """Pure Python parser to extract creation time from MP4/MOV atoms (mvhd)."""
    try:
        with open(file_path, "rb") as f:
            data = f.read(1024 * 1024)
            idx = data.find(b"mvhd")
            if idx == -1:
                try:
                    f.seek(-1024 * 1024, 2)
                    data2 = f.read(1024 * 1024)
                    idx = data2.find(b"mvhd")
                    if idx != -1:
                        data = data2
                except:
                    pass
            
            if idx != -1:
                version = data[idx + 4]
                import struct
                if version == 0:
                    creation_time_secs = struct.unpack(">I", data[idx + 8:idx + 12])[0]
                elif version == 1:
                    creation_time_secs = struct.unpack(">Q", data[idx + 8:idx + 16])[0]
                else:
                    return None
                
                # Apple epoch (seconds since midnight Jan 1, 1904) to Unix epoch (Jan 1, 1970)
                epoch_diff = 2082844800
                utc_timestamp = creation_time_secs - epoch_diff
                if 0 < utc_timestamp < 4102444800: # reasonable range (1970 to 2100)
                    dt = datetime.fromtimestamp(utc_timestamp, tz=timezone.utc)
                    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception as e:
        print(f"[MP4_PARSER_ERROR] {e}")
    return None

def extract_metadata_timestamp(file_path: Path, content_type: Optional[str] = None, filename_hint: Optional[str] = None) -> Optional[str]:
    """Extracts date/time from EXIF, FFprobe, or Filename. Returns None if none found."""
    ext = file_path.suffix.lower()
    filename = filename_hint or file_path.name
    
    is_image = (ext in {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}) or (content_type and content_type.startswith("image/"))
    is_video = (ext in {".mp4", ".mov", ".avi", ".mkv", ".webm"}) or (content_type and content_type.startswith("video/"))
    
    # Structural fallback if unrecognized or generic extension/mimetype (e.g. from Android share intents)
    if not is_image and not is_video:
        try:
            from PIL import Image as PILImage
            with PILImage.open(file_path) as img:
                is_image = True
        except:
            pass
            
        if not is_image:
            try:
                import subprocess
                cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(file_path)]
                result = subprocess.run(cmd, capture_output=True, text=True)
                if result.returncode == 0:
                    meta = json.loads(result.stdout)
                    if "format" in meta:
                        is_video = True
            except:
                pass
    
    # 1. Try EXIF for images (supporting JPG, JPEG, PNG, WEBP, HEIC, HEIF)
    if is_image:
        # Try exifread first (highly reliable for HEIC/JPEG and pure Python)
        if exifread:
            try:
                with open(file_path, 'rb') as f:
                    tags = exifread.process_file(f, details=False)
                    tag = tags.get('EXIF DateTimeOriginal') or tags.get('Image DateTime') or tags.get('EXIF DateTimeDigitized')
                    if tag:
                        try:
                            date_str = str(tag).strip().replace('\x00', '')
                            dt = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                        except:
                            pass
            except:
                pass

        # Fallback to PIL (Pillow) if exifread is not available or didn't find anything
        try:
            from PIL import Image as PILImage
            from PIL.ExifTags import TAGS
            with PILImage.open(file_path) as img:
                exif = img._getexif()
                if exif:
                    # Buscar etiquetas de fecha comunes
                    for tag_id, value in exif.items():
                        tag = TAGS.get(tag_id, tag_id)
                        if tag in ('DateTimeOriginal', 'DateTime', 'DateTimeDigitized') and value:
                            try:
                                # EXIF format is usually "YYYY:MM:DD HH:MM:SS"
                                # But sometimes it has weird or null characters at the end
                                date_str = str(value).strip().replace('\x00', '')
                                dt = datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
                                return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                            except:
                                pass
        except:
            pass
            
    # 2. Try FFprobe for videos
    elif is_video:
        try:
            import subprocess
            cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(file_path)]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                meta = json.loads(result.stdout)
                tags = meta.get("format", {}).get("tags", {})
                # Try various creation tags
                creation_time = tags.get("creation_time") or tags.get("com.apple.quicktime.creationdate")
                if creation_time:
                    return creation_time
        except:
            pass
            
        # Pure Python fallback for MP4/MOV if ffprobe is not installed or fails
        if ext in {".mp4", ".mov"}:
            ts = extract_mp4_creation_time(file_path)
            if ts:
                return ts
            
    # 3. Try to extract from filename (Pattern: YYYYMMDD or YYYY-MM-DD)
    # Common on mobiles: IMG_20230515_... or VID_20230515_...
    import re
    date_match = re.search(r'(\d{4})[-_]?(\d{2})[-_]?(\d{2})', filename)
    if date_match:
        try:
            year, month, day = date_match.groups()
            # Check if it looks like a reasonable date
            if 1990 <= int(year) <= 2100 and 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
                return f"{year}-{month}-{day}T12:00:00Z"
        except:
            pass
            
    return None

def extract_timestamp(file_path: Path) -> str:
    """Extracts the most accurate date possible from a file and returns it in ISO format."""
    ts = extract_metadata_timestamp(file_path)
    if ts:
        return ts

    # 4. Fallback to system modification date (in UTC)
    try:
        mtime = file_path.stat().st_mtime
        return datetime.fromtimestamp(mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _dms_to_decimal(dms, ref: str) -> float:
    try:
        vals = [float(v.num) / float(v.den) if hasattr(v, 'num') and hasattr(v, 'den') else float(v) for v in dms]
        dec = vals[0] + vals[1]/60 + vals[2]/3600
        return -dec if ref and ref.upper() in ['S', 'W'] else dec
    except Exception as e:
        print(f"[GPS_DMS_ERROR] Error parsing HEIC DMS {dms} Ref {ref}: {e}")
        raise e

def extract_gps(file_path: Path) -> Optional[dict]:
    """Extracts GPS coordinates (latitude, longitude) from an image or video."""
    ext = file_path.suffix.lower()
    try:
        if ext in {".jpg", ".jpeg", ".png", ".webp"}:
            from PIL import Image as PILImage
            from PIL.ExifTags import TAGS, GPSTAGS
            with PILImage.open(file_path) as img:
                exif = img._getexif()
                if exif and 34853 in exif: # GPSInfo
                    gps_info = {}
                    for key, val in exif[34853].items():
                        decode = GPSTAGS.get(key, key)
                        gps_info[decode] = val
                    if "GPSLatitude" in gps_info and "GPSLongitude" in gps_info:
                        def parse_dms(dms, ref):
                            try:
                                dec = float(dms[0]) + float(dms[1])/60 + float(dms[2])/3600
                                return -dec if ref in ['S', 'W'] else dec
                            except Exception as e:
                                print(f"[GPS_DMS_ERROR] Error parsing DMS {dms} Ref {ref}: {e}")
                                raise e
                        try:
                            lat = parse_dms(gps_info["GPSLatitude"], gps_info.get("GPSLatitudeRef", "N"))
                            lon = parse_dms(gps_info["GPSLongitude"], gps_info.get("GPSLongitudeRef", "E"))
                            return {"lat": lat, "lon": lon}
                        except Exception as e:
                            print(f"[GPS_PARSE_ERROR] Error parsing GPS coords: {e}")
        elif ext in {".heic", ".heif"}:
            if exifread is not None:
                with open(file_path, "rb") as f:
                    tags = exifread.process_file(f, details=False)
                    lat_tag = tags.get("GPS GPSLatitude")
                    lat_ref = tags.get("GPS GPSLatitudeRef")
                    lon_tag = tags.get("GPS GPSLongitude")
                    lon_ref = tags.get("GPS GPSLongitudeRef")
                    if lat_tag and lon_tag:
                        lat_vals = lat_tag.values
                        lon_vals = lon_tag.values
                        lat_ref_str = str(lat_ref.values) if lat_ref else "N"
                        lon_ref_str = str(lon_ref.values) if lon_ref else "E"
                        lat = _dms_to_decimal(lat_vals, lat_ref_str)
                        lon = _dms_to_decimal(lon_vals, lon_ref_str)
                        return {"lat": lat, "lon": lon}
        elif ext in {".mp4", ".mov", ".avi", ".mkv"}:
            import subprocess
            import re
            cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(file_path)]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                meta = json.loads(result.stdout)
                tags = meta.get("format", {}).get("tags", {})
                loc = tags.get("location") or tags.get("com.apple.quicktime.location.ISO6709")
                if loc:
                    match = re.search(r'([+-]\d+\.\d+)([+-]\d+\.\d+)', str(loc))
                    if match:
                        return {"lat": float(match.group(1)), "lon": float(match.group(2))}
    except Exception as e:
        print(f"[GPS_EXTRACT_ERROR] Could not extract GPS for {file_path.name}: {e}")
    return None


def decimal_to_dms(decimal: float):
    """Converts decimal degrees to piexif DMS tuple format ((deg, 1), (min, 1), (sec, 100))."""
    degrees = int(abs(decimal))
    minutes = int((abs(decimal) - degrees) * 60)
    seconds = round(((abs(decimal) - degrees) * 60 - minutes) * 60 * 100)
    return ((degrees, 1), (minutes, 1), (seconds, 100))

def update_physical_gps(file_path: Path, lat: float, lon: float):
    """Updates EXIF GPS coordinates preserving filesystem modification times."""
    if file_path.suffix.lower() not in {".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
        return False
        
    try:
        import os
        if piexif is None:
            return False
            
        stat_info = file_path.stat()
        original_atime = stat_info.st_atime
        original_mtime = stat_info.st_mtime
        
        try:
            exif_dict = piexif.load(str(file_path))
        except piexif.InvalidImageDataError:
            exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "Interop": {}, "1st": {}, "thumbnail": None}
            
        if "GPS" not in exif_dict:
            exif_dict["GPS"] = {}
            
        exif_dict["GPS"][piexif.GPSIFD.GPSLatitudeRef] = b'N' if lat >= 0 else b'S'
        exif_dict["GPS"][piexif.GPSIFD.GPSLatitude] = decimal_to_dms(lat)
        exif_dict["GPS"][piexif.GPSIFD.GPSLongitudeRef] = b'E' if lon >= 0 else b'W'
        exif_dict["GPS"][piexif.GPSIFD.GPSLongitude] = decimal_to_dms(lon)
        exif_dict["GPS"][piexif.GPSIFD.GPSVersionID] = (2, 2, 0, 0)
        
        exif_bytes = piexif.dump(exif_dict)
        piexif.insert(exif_bytes, str(file_path))
        
        os.utime(file_path, (original_atime, original_mtime))
        return True
    except Exception as e:
        print(f"[GPS_UPDATE_ERROR] Error updating EXIF for {file_path.name}: {e}")
        return False
