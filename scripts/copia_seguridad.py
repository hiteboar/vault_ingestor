"""Copias de seguridad verificadas de Vault.

maintenance.py cubre miniaturas, escaneo y limpieza, no copias; este módulo
añade respaldo y verificación sin duplicar esa lógica.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

PREFIJO = "vault-backup-"
MANIFIESTO = "manifiesto.json"
ARCHIVOS_ESTADO = [
    ".vault/linked_devices.json",
    ".vault/pending_invites.json",
    "dedup/hash_index.json",
    "map_places.json",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for bloque in iter(lambda: f.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def _ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def _rel_segura(base: Path, rel: str | Path) -> Path:
    base_res = base.resolve()
    p = Path(rel)
    if p.is_absolute():
        raise ValueError(f"Ruta absoluta no permitida: {rel}")
    destino = (base_res / p).resolve()
    if destino != base_res and base_res not in destino.parents:
        raise ValueError(f"Ruta fuera del directorio base: {rel}")
    return destino


def crear_copia(
    storage: str | Path,
    destino: str | Path,
    meta_log: str | Path | None = None,
    retener: int | None = None,
) -> Path:
    storage = Path(storage)
    destino = Path(destino)
    if not storage.is_dir():
        raise ValueError(f"El origen no existe o no es directorio: {storage}")

    stor_res = storage.resolve()
    dest_res = destino.resolve()
    if dest_res == stor_res or stor_res in dest_res.parents:
        raise ValueError("El destino no puede estar dentro del directorio origen")

    meta = Path(meta_log) if meta_log is not None else storage / "metadata.jsonl"
    if not meta.is_file():
        raise ValueError(f"No existe el registro de metadatos: {meta}")

    destino.mkdir(parents=True, exist_ok=True)
    destino.chmod(0o700)

    sello = _ahora()
    nombre = f"{PREFIJO}{sello}"
    final = destino / nombre
    indice = 2
    while final.exists():
        nombre = f"{PREFIJO}{sello}-{indice}"
        final = destino / nombre
        indice += 1

    temporal = destino / f".tmp-{nombre}"
    try:
        temporal.mkdir(parents=True, exist_ok=False)
        shutil.copy2(meta, temporal / "metadata.jsonl")

        for rel in ARCHIVOS_ESTADO:
            origen_archivo = storage / rel
            if origen_archivo.is_file():
                destino_archivo = temporal / rel
                destino_archivo.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(origen_archivo, destino_archivo)

        uploaded = storage / "uploaded_files"
        if uploaded.is_dir():
            shutil.copytree(uploaded, temporal / "uploaded_files")

        archivos = []
        total_bytes = 0
        for p in sorted(temporal.rglob("*")):
            if p.is_file():
                tamano = p.stat().st_size
                total_bytes += tamano
                archivos.append(
                    {
                        "ruta": p.relative_to(temporal).as_posix(),
                        "tamano": tamano,
                        "sha256": _sha256(p),
                    }
                )

        manifiesto = {
            "version": 1,
            "creada_en": datetime.now(timezone.utc).isoformat(),
            "storage_origen": str(stor_res),
            "archivos": archivos,
            "total_archivos": len(archivos),
            "total_bytes": total_bytes,
        }
        (temporal / MANIFIESTO).write_text(
            json.dumps(manifiesto, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        vault_dir = temporal / ".vault"
        if vault_dir.exists():
            vault_dir.chmod(0o700)

        temporal.rename(final)
    except Exception:
        shutil.rmtree(temporal, ignore_errors=True)
        raise

    if retener is not None:
        podar(destino, retener, confirmar=True)

    return final


def verificar_copia(copia: str | Path) -> list[str]:
    copia = Path(copia)
    manifiesto_path = copia / MANIFIESTO
    if not manifiesto_path.is_file():
        return [f"falta {MANIFIESTO}"]

    try:
        manifiesto = json.loads(manifiesto_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{MANIFIESTO} inválido: {exc}"]

    if not isinstance(manifiesto, dict) or not isinstance(manifiesto.get("archivos"), list):
        return [f"{MANIFIESTO} con estructura inválida"]

    errores: list[str] = []
    rutas_manifiesto: set[str] = set()

    for entrada in manifiesto["archivos"]:
        if not isinstance(entrada, dict) or not isinstance(entrada.get("ruta"), str):
            errores.append("entrada inválida en manifiesto")
            continue
        ruta = entrada["ruta"]
        rutas_manifiesto.add(ruta)
        try:
            archivo = _rel_segura(copia, ruta)
        except ValueError as exc:
            errores.append(f"{ruta}: {exc}")
            continue
        if not archivo.is_file():
            errores.append(f"falta archivo: {ruta}")
            continue
        if archivo.stat().st_size != entrada.get("tamano"):
            errores.append(f"tamaño distinto: {ruta}")
        if _sha256(archivo) != entrada.get("sha256"):
            errores.append(f"sha256 distinto: {ruta}")

    meta_path = copia / "metadata.jsonl"
    if not meta_path.is_file():
        errores.append("falta metadata.jsonl")
    else:
        uploaded_dir = copia / "uploaded_files"
        try:
            lineas = meta_path.read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            errores.append(f"no se pudo leer metadata.jsonl: {exc}")
            lineas = []
        for num, linea in enumerate(lineas, 1):
            if not linea.strip():
                continue
            try:
                reg = json.loads(linea)
            except json.JSONDecodeError as exc:
                errores.append(f"metadata.jsonl:{num}: JSON inválido ({exc})")
                continue
            if not isinstance(reg, dict):
                errores.append(f"metadata.jsonl:{num}: registro no es objeto")
                continue
            saved = reg.get("saved_path")
            if not isinstance(saved, str) or not saved:
                errores.append(f"metadata.jsonl:{num}: falta saved_path")
                continue
            saved_norm = saved.replace("\\", "/")
            if "uploaded_files/" not in saved_norm:
                errores.append(f"metadata.jsonl:{num}: saved_path sin uploaded_files/: {saved}")
                continue
            resto = saved_norm.split("uploaded_files/", 1)[1]
            if not resto:
                errores.append(f"metadata.jsonl:{num}: ruta vacía tras uploaded_files/")
                continue
            try:
                destino_media = _rel_segura(uploaded_dir, resto)
            except ValueError as exc:
                errores.append(f"metadata.jsonl:{num}: {exc}")
                continue
            if not destino_media.is_file():
                errores.append(f"metadata.jsonl:{num}: falta archivo en copia: uploaded_files/{resto}")

    ld_rel = ".vault/linked_devices.json"
    ld_path = copia / ld_rel
    if ld_rel not in rutas_manifiesto:
        errores.append("falta linked_devices.json")
    if ld_path.is_file():
        try:
            datos_ld = json.loads(ld_path.read_text(encoding="utf-8"))
            if not isinstance(datos_ld, dict):
                errores.append("linked_devices.json no es un objeto JSON")
        except (OSError, json.JSONDecodeError) as exc:
            errores.append(f"linked_devices.json inválido: {exc}")
    elif ld_rel in rutas_manifiesto:
        errores.append("falta linked_devices.json")

    return errores


import argparse
import sys


def listar_copias(destino: Path | str) -> list[Path]:
    ruta_destino = Path(destino)
    if not ruta_destino.is_dir():
        return []
    return sorted(
        (
            p
            for p in ruta_destino.iterdir()
            if p.is_dir() and not p.is_symlink() and p.name.startswith(PREFIJO)
        ),
        key=lambda p: p.name,
    )


def podar(
    destino: Path | str, retener: int, confirmar: bool = False
) -> list[Path]:
    if retener < 1:
        raise ValueError("retener debe ser mayor o igual que 1")
    copias = listar_copias(destino)
    excedentes = copias[:-retener] if len(copias) > retener else []
    if confirmar:
        for copia in excedentes:
            if copia.name.startswith(PREFIJO) and copia.is_dir() and not copia.is_symlink():
                shutil.rmtree(copia)
    return excedentes


def restaurar_copia(
    copia: Path | str, destino: Path | str, confirmar: bool = False
) -> Path:
    ruta_copia = Path(copia)
    ruta_destino = Path(destino)

    errores = verificar_copia(ruta_copia)
    if errores:
        raise ValueError("Copia inválida: " + "; ".join(errores))

    if ruta_destino.exists() and (
        not ruta_destino.is_dir() or any(ruta_destino.iterdir())
    ):
        if not confirmar:
            raise ValueError(
                f"El destino {ruta_destino} existe y no está vacío; usa confirmar=True para apartarlo"
            )
        base = f"{ruta_destino.name}.apartado-{_ahora()}"
        apartado = ruta_destino.with_name(base)
        indice = 2
        while apartado.exists():
            apartado = ruta_destino.with_name(f"{base}-{indice}")
            indice += 1
        ruta_destino.rename(apartado)

    ruta_destino.mkdir(parents=True, exist_ok=True)

    meta_origen = ruta_copia / "metadata.jsonl"
    meta_destino = ruta_destino / "metadata.jsonl"
    if meta_origen.is_file():
        shutil.copy2(meta_origen, meta_destino)

    for rel in ARCHIVOS_ESTADO:
        origen = ruta_copia / rel
        if origen.is_file():
            objetivo = ruta_destino / rel
            objetivo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origen, objetivo)
        elif origen.is_dir():
            shutil.copytree(origen, ruta_destino / rel, dirs_exist_ok=True)

    uploads_origen = ruta_copia / "uploaded_files"
    if uploads_origen.is_dir():
        shutil.copytree(
            uploads_origen, ruta_destino / "uploaded_files", dirs_exist_ok=True
        )

    if meta_destino.is_file():
        lineas_nuevas: list[str] = []
        with meta_destino.open("r", encoding="utf-8") as fh:
            for linea in fh:
                if not linea.strip():
                    lineas_nuevas.append(linea)
                    continue
                registro = json.loads(linea)
                if isinstance(registro, dict) and isinstance(
                    registro.get("saved_path"), str
                ):
                    guardado = registro["saved_path"].replace("\\", "/")
                    marcador = "uploaded_files/"
                    if marcador in guardado:
                        resto = guardado.split(marcador, 1)[1].lstrip("/")
                        registro["saved_path"] = str(
                            (ruta_destino / "uploaded_files" / resto).resolve()
                        )
                lineas_nuevas.append(json.dumps(registro, ensure_ascii=False) + "\n")
        meta_destino.write_text("".join(lineas_nuevas), encoding="utf-8")

    vault_dir = ruta_destino / ".vault"
    if vault_dir.exists():
        vault_dir.chmod(0o700)

    return ruta_destino


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Gestión de copias de seguridad de vault_ingestor."
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p_crear = sub.add_parser("crear", help="Crea una nueva copia de seguridad.")
    p_crear.add_argument("--storage", required=True, help="Directorio de almacenamiento.")
    p_crear.add_argument("--destino", required=True, help="Directorio donde guardar copias.")
    p_crear.add_argument("--meta-log", default=None, help="Ruta a metadata.jsonl.")
    p_crear.add_argument("--retener", type=int, default=None, help="Copias recientes a retener.")

    p_ver = sub.add_parser("verificar", help="Verifica la integridad de una copia.")
    p_ver.add_argument("--copia", required=True, help="Directorio de la copia.")

    p_rest = sub.add_parser("restaurar", help="Restaura una copia en un destino.")
    p_rest.add_argument("--copia", required=True, help="Directorio de la copia.")
    p_rest.add_argument("--destino", required=True, help="Directorio destino.")
    p_rest.add_argument(
        "--confirmar", action="store_true", help="Permite apartar un destino no vacío."
    )

    p_list = sub.add_parser("listar", help="Lista las copias disponibles.")
    p_list.add_argument("--destino", required=True, help="Directorio de copias.")

    p_podar = sub.add_parser("podar", help="Elimina copias antiguas excedentes.")
    p_podar.add_argument("--destino", required=True, help="Directorio de copias.")
    p_podar.add_argument(
        "--retener", type=int, required=True, help="Número de copias recientes a retener."
    )
    p_podar.add_argument(
        "--confirmar", action="store_true", help="Confirma el borrado real."
    )

    args = parser.parse_args(argv)

    try:
        if args.comando == "crear":
            if args.retener is not None and args.retener < 1:
                raise ValueError("retener debe ser mayor o igual que 1")
            meta_log = Path(args.meta_log) if args.meta_log else None
            copia = crear_copia(Path(args.storage), Path(args.destino), meta_log)
            print(f"Copia creada: {copia}")
            if args.retener is not None:
                podadas = podar(args.destino, args.retener, confirmar=True)
                if podadas:
                    print(f"Copias podadas ({len(podadas)}):")
                    for p in podadas:
                        print(f"  {p}")
            return 0

        if args.comando == "verificar":
            errores = verificar_copia(Path(args.copia))
            if errores:
                for err in errores:
                    print(err)
                return 1
            print("OK")
            return 0

        if args.comando == "restaurar":
            ruta = restaurar_copia(
                Path(args.copia), Path(args.destino), confirmar=args.confirmar
            )
            print(f"Copia restaurada en: {ruta}")
            return 0

        if args.comando == "listar":
            copias = listar_copias(args.destino)
            if not copias:
                print("No se encontraron copias.")
            else:
                for c in copias:
                    print(c)
            return 0

        if args.comando == "podar":
            excedentes = podar(
                args.destino, args.retener, confirmar=args.confirmar
            )
            if not args.confirmar:
                print("Simulación (usa --confirmar para borrar):")
            if not excedentes:
                print("No hay copias excedentes para podar.")
            else:
                etiqueta = "Eliminadas" if args.confirmar else "Se eliminarían"
                print(f"{etiqueta} ({len(excedentes)}):")
                for c in excedentes:
                    print(f"  {c}")
            return 0

    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
