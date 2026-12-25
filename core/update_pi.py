"""Actualización remota segura de vault_ingestor en la Raspberry Pi.

Ejecuta de forma serializada las comprobaciones previas de git, prepara el
árbol de trabajo antes de actualizar la rama ``main`` mediante
``git pull --ff-only``, reinicia ``vault_api.service``, verifica la salud y
protección de la API y realiza rollback automático si algo falla.

Los cambios locales de contenido se apartan en un stash con marca de tiempo
UTC y nunca se reaplican automáticamente (tampoco en rollback): esto garantiza
actualizar sin pisar ni perder cambios de contenido y sin afectar a la
funcionalidad de la aplicación. El reinicio de ``vault_bot.service`` no lo
ejecuta este módulo, sino el llamador tras enviar la respuesta al usuario
cuando ``reiniciar_bot=True``, ya que el propio bot se reinicia a sí mismo.
"""

from __future__ import annotations

import ast
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Optional, Union
import urllib.error
import urllib.request

Runner = Callable[[list[str], str], Awaitable[tuple[int, str]]]
HttpGet = Callable[[str], Awaitable[int]]
Sleep = Callable[[float], Awaitable[None]]

_TIMEOUT_RUNNER_S = 180
_TIMEOUT_HTTP_S = 5
_LIMITE_SALIDA = 500
_MAX_RUTAS_MENSAJE = 5


@dataclass
class ResultadoActualizacion:
    ok: bool
    mensaje: str
    head_antes: Optional[str] = None
    head_despues: Optional[str] = None
    reiniciar_bot: bool = False


@dataclass
class _ResumenPrePull:
    no_seguidos_ignorados: int = 0
    solo_modo_descartados: int = 0
    rutas_apartadas: list[str] = field(default_factory=list)
    stash_marca: Optional[str] = None
    stash_ref: Optional[str] = None

    def formatear_nota(self) -> str:
        partes: list[str] = []
        if self.no_seguidos_ignorados > 0:
            n = self.no_seguidos_ignorados
            etiqueta = (
                "1 archivo no seguido ignorado"
                if n == 1
                else f"{n} archivos no seguidos ignorados"
            )
            partes.append(etiqueta)
        if self.solo_modo_descartados > 0:
            n = self.solo_modo_descartados
            etiqueta = (
                "1 cambio solo de modo descartado"
                if n == 1
                else f"{n} cambios solo de modo descartados"
            )
            partes.append(etiqueta)
        if self.rutas_apartadas and self.stash_marca:
            lista = _formatear_lista_rutas(self.rutas_apartadas)
            if self.stash_ref:
                referencia = f"{self.stash_ref} ({self.stash_marca})"
                cmd_apply = f"git stash apply {self.stash_ref}"
            else:
                referencia = self.stash_marca
                cmd_apply = "git stash apply <ref>"
            partes.append(
                f"cambios de contenido apartados en stash {referencia} "
                f"({lista}); no se reaplicó automáticamente para no afectar "
                f"a la app (recupéralo manualmente con «git stash list» y "
                f"«{cmd_apply}»)"
            )
        if not partes:
            return ""
        return "\nNota: " + "; ".join(partes) + "."


def _truncar(texto: str, limite: int = _LIMITE_SALIDA) -> str:
    limpio = texto.strip()
    if len(limpio) <= limite:
        return limpio
    return limpio[: limite - 1] + "…"


def _head_corto(head: Optional[str]) -> str:
    return head[:7] if head else "desconocido"


def _formatear_lista_rutas(
    rutas: list[str],
    maximo: int = _MAX_RUTAS_MENSAJE,
) -> str:
    if len(rutas) <= maximo:
        return ", ".join(rutas)
    restantes = len(rutas) - maximo
    return f"{', '.join(rutas[:maximo])} y {restantes} más"


def _desentrecomillar_ruta(ruta: str) -> str:
    limpia = ruta.strip()
    if len(limpia) >= 2 and limpia.startswith('"') and limpia.endswith('"'):
        try:
            valor = ast.literal_eval(limpia)
            if isinstance(valor, str):
                return valor
        except (SyntaxError, ValueError):
            pass
    return limpia


def _dividir_renombrado(texto: str) -> tuple[str, Optional[str]]:
    en_comillas = False
    escape = False
    for idx, ch in enumerate(texto):
        if escape:
            escape = False
            continue
        if ch == "\\" and en_comillas:
            escape = True
            continue
        if ch == '"':
            en_comillas = not en_comillas
            continue
        if not en_comillas and texto[idx : idx + 4] == " -> ":
            vieja = _desentrecomillar_ruta(texto[:idx])
            nueva = _desentrecomillar_ruta(texto[idx + 4 :])
            return vieja, nueva
    return _desentrecomillar_ruta(texto), None


def _rutas_colisionan(ruta_a: str, ruta_b: str) -> bool:
    a = ruta_a.rstrip("/")
    b = ruta_b.rstrip("/")
    if not a or not b:
        return False
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _parsear_status_porcelain(
    salida: str,
) -> tuple[list[str], list[str], list[tuple[str, Optional[str]]]]:
    """Devuelve (conflictos, no_seguidos, seguidos) desde porcelain=v1."""
    conflictos: list[str] = []
    no_seguidos: list[str] = []
    seguidos: list[tuple[str, Optional[str]]] = []

    for linea in salida.splitlines():
        if len(linea) < 4:
            continue
        xy = linea[:2]
        resto = linea[3:]
        if xy == "!!":
            continue
        if "U" in xy or xy in ("AA", "DD"):
            vieja, nueva = _dividir_renombrado(resto)
            conflictos.append(f"{vieja} -> {nueva}" if nueva else vieja)
            continue
        if xy == "??":
            no_seguidos.append(_desentrecomillar_ruta(resto))
            continue
        if "R" in xy or "C" in xy:
            seguidos.append(_dividir_renombrado(resto))
        else:
            seguidos.append((_desentrecomillar_ruta(resto), None))

    return conflictos, no_seguidos, seguidos


async def _runner_real(args: list[str], cwd: str) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(
            proc.communicate(),
            timeout=_TIMEOUT_RUNNER_S,
        )
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        try:
            await proc.wait()
        except Exception:
            pass
        return 124, "timeout tras 180s"

    salida = (stdout or b"").decode("utf-8", errors="replace")
    return (proc.returncode if proc.returncode is not None else 1), salida


def _http_get_sync(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT_HTTP_S) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        code = int(exc.code)
        exc.close()
        return code


async def _http_get_real(url: str) -> int:
    return await asyncio.to_thread(_http_get_sync, url)


class ActualizadorPi:
    def __init__(
        self,
        project_dir: Union[str, Path],
        runner: Optional[Runner] = None,
        http_get: Optional[HttpGet] = None,
        sleep: Optional[Sleep] = None,
        api_port: int = 8001,
    ) -> None:
        self.project_dir: str = str(project_dir)
        self._runner: Runner = runner or _runner_real
        self._http_get: HttpGet = http_get or _http_get_real
        self._sleep: Sleep = sleep or asyncio.sleep
        self._api_port: int = api_port
        self._lock = asyncio.Lock()

    async def ejecutar(self) -> ResultadoActualizacion:
        if self._lock.locked():
            return ResultadoActualizacion(
                ok=False,
                mensaje="⏳ Ya hay una actualización en curso; espera a que termine.",
            )

        async with self._lock:
            head_antes: Optional[str] = None
            head_despues: Optional[str] = None
            resumen = _ResumenPrePull()
            try:
                # 1. Comprobar rama main
                rc, salida = await self._runner(
                    ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                    self.project_dir,
                )
                rama = salida.strip()
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "❌ No se pudo determinar la rama actual: "
                            f"{_truncar(salida)}"
                        ),
                    )
                if rama != "main":
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            f"⚠️ Rama actual «{rama}» (se esperaba «main»); "
                            "actualización cancelada sin tocar nada."
                        ),
                    )

                # 2. Obtener HEAD actual
                rc, salida = await self._runner(
                    ["git", "rev-parse", "HEAD"],
                    self.project_dir,
                )
                head_antes = salida.strip() or None
                if rc != 0 or not head_antes:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "❌ No se pudo obtener el commit actual (HEAD): "
                            f"{_truncar(salida)}"
                        ),
                    )

                # 3. Traer referencias remotas de origin/main
                rc, salida = await self._runner(
                    ["git", "fetch", "origin", "main"],
                    self.project_dir,
                )
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "❌ git fetch origin main falló; actualización "
                            f"cancelada sin tocar nada: {_truncar(salida)}"
                        ),
                        head_antes=head_antes,
                    )

                # 4. Obtener rutas entrantes desde origin/main
                rc, salida = await self._runner(
                    ["git", "diff", "--name-only", "HEAD..origin/main"],
                    self.project_dir,
                )
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "❌ No se pudieron comprobar los cambios entrantes "
                            "(HEAD..origin/main); actualización cancelada sin "
                            f"tocar nada: {_truncar(salida)}"
                        ),
                        head_antes=head_antes,
                    )
                rutas_entrantes = [
                    _desentrecomillar_ruta(linea)
                    for linea in salida.splitlines()
                    if linea.strip()
                ]

                # 5. Inspeccionar estado local con porcelain=v1 -uall
                rc, salida = await self._runner(
                    ["git", "status", "--porcelain=v1", "-uall"],
                    self.project_dir,
                )
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "❌ Error al comprobar git status; actualización "
                            f"cancelada sin tocar nada: {_truncar(salida)}"
                        ),
                        head_antes=head_antes,
                    )

                conflictos, no_seguidos, seguidos = _parsear_status_porcelain(
                    salida,
                )

                # 6. Cancelar si hay conflictos sin fusionar
                if conflictos:
                    lista_conflictos = _formatear_lista_rutas(conflictos)
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "⚠️ Hay conflictos sin fusionar en la Pi "
                            f"({lista_conflictos}); actualización cancelada "
                            "sin tocar nada."
                        ),
                        head_antes=head_antes,
                    )

                # 7. Comprobar colisiones de archivos no seguidos con entrantes
                colisiones = [
                    ruta_ns
                    for ruta_ns in no_seguidos
                    if any(
                        _rutas_colisionan(ruta_ns, ruta_ent)
                        for ruta_ent in rutas_entrantes
                    )
                ]
                if colisiones:
                    lista_colisiones = _formatear_lista_rutas(colisiones)
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "⚠️ Archivo no seguido colisiona con cambios "
                            f"entrantes ({lista_colisiones}); actualización "
                            "cancelada sin tocar nada."
                        ),
                        head_antes=head_antes,
                    )
                resumen.no_seguidos_ignorados = len(no_seguidos)

                # 8. Clasificar cambios seguidos (solo modo vs contenido)
                if seguidos:
                    rc, salida = await self._runner(
                        [
                            "git",
                            "-c",
                            "core.fileMode=false",
                            "diff",
                            "HEAD",
                            "--name-only",
                        ],
                        self.project_dir,
                    )
                    if rc != 0:
                        return ResultadoActualizacion(
                            ok=False,
                            mensaje=(
                                "❌ Error al clasificar cambios locales; "
                                "actualización cancelada sin tocar nada: "
                                f"{_truncar(salida)}"
                            ),
                            head_antes=head_antes,
                        )
                    rutas_contenido_git = {
                        _desentrecomillar_ruta(linea)
                        for linea in salida.splitlines()
                        if linea.strip()
                    }

                    rutas_solo_modo: list[str] = []
                    rutas_stash_args: list[str] = []
                    rutas_contenido_mostrar: list[str] = []

                    for vieja, nueva in seguidos:
                        if nueva is not None:
                            es_contenido = (
                                vieja in rutas_contenido_git
                                or nueva in rutas_contenido_git
                            )
                            if es_contenido:
                                rutas_stash_args.extend([vieja, nueva])
                                rutas_contenido_mostrar.append(
                                    f"{vieja} -> {nueva}"
                                )
                            else:
                                rutas_solo_modo.extend([vieja, nueva])
                        else:
                            if vieja in rutas_contenido_git:
                                rutas_stash_args.append(vieja)
                                rutas_contenido_mostrar.append(vieja)
                            else:
                                rutas_solo_modo.append(vieja)

                    rutas_solo_modo = list(dict.fromkeys(rutas_solo_modo))
                    rutas_stash_args = list(dict.fromkeys(rutas_stash_args))

                    # 9. Descartar cambios solo de modo sin perder contenido
                    if rutas_solo_modo:
                        rc, salida = await self._runner(
                            ["git", "checkout", "HEAD", "--", *rutas_solo_modo],
                            self.project_dir,
                        )
                        if rc != 0:
                            return ResultadoActualizacion(
                                ok=False,
                                mensaje=(
                                    "❌ No se pudieron descartar los cambios "
                                    "solo de modo; actualización cancelada: "
                                    f"{_truncar(salida)}"
                                ),
                                head_antes=head_antes,
                            )
                        resumen.solo_modo_descartados = len(rutas_solo_modo)

                    # 10. Apartar cambios de contenido en stash con marca UTC
                    if rutas_stash_args:
                        marca_utc = datetime.now(timezone.utc).strftime(
                            "%Y%m%d-%H%M%S"
                        )
                        marca_stash = f"vault-update-{marca_utc}"
                        rc, salida = await self._runner(
                            [
                                "git",
                                "stash",
                                "push",
                                "-m",
                                marca_stash,
                                "--",
                                *rutas_stash_args,
                            ],
                            self.project_dir,
                        )
                        if rc != 0 or "Saved working directory" not in salida:
                            nota_parcial = resumen.formatear_nota()
                            return ResultadoActualizacion(
                                ok=False,
                                mensaje=(
                                    "❌ No se pudieron apartar los cambios de "
                                    "contenido en stash; actualización "
                                    f"cancelada sin pull: {_truncar(salida)}"
                                    f"{nota_parcial}"
                                ),
                                head_antes=head_antes,
                            )

                        rc_ref, salida_ref = await self._runner(
                            ["git", "stash", "list", "-1", "--format=%gd"],
                            self.project_dir,
                        )
                        stash_ref = (
                            salida_ref.strip()
                            if (rc_ref == 0 and salida_ref.strip())
                            else None
                        )
                        resumen.rutas_apartadas = rutas_contenido_mostrar
                        resumen.stash_marca = marca_stash
                        resumen.stash_ref = stash_ref

                nota_pre_pull = resumen.formatear_nota()

                # 11. Actualizar con fast-forward
                rc, salida = await self._runner(
                    ["git", "pull", "--ff-only", "origin", "main"],
                    self.project_dir,
                )
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            f"❌ git pull falló: {_truncar(salida)}"
                            f"{nota_pre_pull}"
                        ),
                        head_antes=head_antes,
                    )

                # 12. Obtener nuevo HEAD
                rc, salida = await self._runner(
                    ["git", "rev-parse", "HEAD"],
                    self.project_dir,
                )
                nuevo_head = salida.strip()
                head_despues = (
                    nuevo_head if (rc == 0 and nuevo_head) else head_antes
                )

                # 13. Reiniciar API
                rc, _ = await self._runner(
                    ["sudo", "-n", "systemctl", "restart", "vault_api.service"],
                    self.project_dir,
                )
                if rc != 0:
                    return await self._rollback(
                        motivo="no se pudo reiniciar vault_api.service",
                        head_antes=head_antes,
                        head_despues=head_despues,
                        nota_pre_pull=nota_pre_pull,
                    )

                # 14. Verificar salud de la API
                health_ok = await self._verificar_health(intentos=5)
                if not health_ok:
                    return await self._rollback(
                        motivo=(
                            "la API no respondió 200 en /api/health "
                            "tras el reinicio"
                        ),
                        head_antes=head_antes,
                        head_despues=head_despues,
                        nota_pre_pull=nota_pre_pull,
                    )

                # 15. Verificar protección de /api/items sin token
                items_ok, ultimo_items = await self._verificar_items_sin_token(
                    intentos=3,
                )
                if not items_ok:
                    return await self._rollback(
                        motivo=(
                            "/api/items sin token no devolvió 401 "
                            f"(devolvió {ultimo_items})"
                        ),
                        head_antes=head_antes,
                        head_despues=head_despues,
                        nota_pre_pull=nota_pre_pull,
                    )

                # 16. Éxito
                corto_antes = _head_corto(head_antes)
                corto_despues = _head_corto(head_despues)
                if head_antes == head_despues:
                    mensaje = (
                        f"✅ Actualización completada: ya estaba en la última "
                        f"versión ({corto_despues}); API reiniciada y salud "
                        "verificada (health 200, items sin token 401). "
                        "Reiniciando el bot…"
                    )
                else:
                    mensaje = (
                        f"✅ Actualización completada: {corto_antes} → "
                        f"{corto_despues}. API reiniciada y salud verificada "
                        "(health 200, items sin token 401). "
                        "Reiniciando el bot…"
                    )
                return ResultadoActualizacion(
                    ok=True,
                    mensaje=f"{mensaje}{nota_pre_pull}",
                    head_antes=head_antes,
                    head_despues=head_despues,
                    reiniciar_bot=True,
                )
            except Exception as exc:
                detalle = _truncar(str(exc) or type(exc).__name__)
                nota_pre_pull = resumen.formatear_nota()
                return ResultadoActualizacion(
                    ok=False,
                    mensaje=(
                        "❌ Error inesperado durante la actualización: "
                        f"{detalle}{nota_pre_pull}"
                    ),
                    head_antes=head_antes,
                    head_despues=head_despues,
                    reiniciar_bot=False,
                )

    async def _verificar_health(self, intentos: int) -> bool:
        url = f"http://127.0.0.1:{self._api_port}/api/health"
        for intento in range(intentos):
            try:
                if await self._http_get(url) == 200:
                    return True
            except Exception:
                pass
            if intento < intentos - 1:
                await self._sleep(2)
        return False

    async def _verificar_items_sin_token(
        self,
        intentos: int = 3,
    ) -> tuple[bool, str]:
        url = f"http://127.0.0.1:{self._api_port}/api/items"
        ultimo = "sin respuesta"
        for intento in range(intentos):
            try:
                codigo = await self._http_get(url)
                if codigo == 401:
                    return True, "401"
                ultimo = str(codigo)
            except Exception as exc:
                ultimo = f"error: {_truncar(str(exc) or type(exc).__name__, 120)}"
            if intento < intentos - 1:
                await self._sleep(2)
        return False, ultimo

    async def _rollback(
        self,
        motivo: str,
        head_antes: str,
        head_despues: str,
        nota_pre_pull: str = "",
    ) -> ResultadoActualizacion:
        errores: list[str] = []

        if head_despues != head_antes:
            rc_reset, out_reset = await self._runner(
                ["git", "reset", "--hard", head_antes],
                self.project_dir,
            )
            if rc_reset != 0:
                errores.append(
                    f"git reset --hard falló: {_truncar(out_reset, 200)}"
                )

        rc_restart, out_restart = await self._runner(
            ["sudo", "-n", "systemctl", "restart", "vault_api.service"],
            self.project_dir,
        )
        if rc_restart != 0:
            errores.append(
                f"reinicio de vault_api.service falló: {_truncar(out_restart, 200)}"
            )

        health_ok = await self._verificar_health(intentos=3)
        if not health_ok:
            errores.append(
                "la API no respondió 200 en /api/health tras el rollback"
            )

        corto = _head_corto(head_antes)
        if not errores:
            mensaje = (
                f"❌ Actualización fallida: {motivo}. Se restauró la versión "
                f"anterior {corto} y se reinició la API.{nota_pre_pull}"
            )
        else:
            detalle = _truncar("; ".join(errores))
            mensaje = (
                f"❌ Actualización fallida: {motivo}, y el rollback no se pudo "
                f"completar ({detalle}); revisa la Pi por SSH (Tailscale)."
                f"{nota_pre_pull}"
            )

        return ResultadoActualizacion(
            ok=False,
            mensaje=mensaje,
            head_antes=head_antes,
            head_despues=head_despues,
            reiniciar_bot=False,
        )
