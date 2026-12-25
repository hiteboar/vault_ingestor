"""Actualización remota segura de vault_ingestor en la Raspberry Pi.

Ejecuta de forma serializada las comprobaciones previas de git, actualiza la
rama ``main`` mediante ``git pull --ff-only``, reinicia ``vault_api.service``,
verifica la salud y protección de la API y realiza rollback automático si algo
falla. El reinicio de ``vault_bot.service`` no lo ejecuta este módulo, sino el
llamador tras enviar la respuesta al usuario cuando ``reiniciar_bot=True``, ya
que el propio bot se reinicia a sí mismo.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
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


@dataclass
class ResultadoActualizacion:
    ok: bool
    mensaje: str
    head_antes: Optional[str] = None
    head_despues: Optional[str] = None
    reiniciar_bot: bool = False


def _truncar(texto: str, limite: int = _LIMITE_SALIDA) -> str:
    limpio = texto.strip()
    if len(limpio) <= limite:
        return limpio
    return limpio[: limite - 1] + "…"


def _head_corto(head: Optional[str]) -> str:
    return head[:7] if head else "desconocido"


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
            try:
                # 1. Comprobar árbol limpio
                rc, salida = await self._runner(
                    ["git", "status", "--porcelain"],
                    self.project_dir,
                )
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "❌ Error al comprobar git status: "
                            f"{_truncar(salida)}"
                        ),
                    )
                if salida.strip():
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=(
                            "⚠️ Hay cambios locales sin confirmar en la Pi; "
                            "actualización cancelada sin tocar nada."
                        ),
                    )

                # 2. Comprobar rama main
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

                # 3. Obtener HEAD actual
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

                # 4. Actualizar con fast-forward
                rc, salida = await self._runner(
                    ["git", "pull", "--ff-only", "origin", "main"],
                    self.project_dir,
                )
                if rc != 0:
                    return ResultadoActualizacion(
                        ok=False,
                        mensaje=f"❌ git pull falló: {_truncar(salida)}",
                        head_antes=head_antes,
                    )

                # 5. Obtener nuevo HEAD
                rc, salida = await self._runner(
                    ["git", "rev-parse", "HEAD"],
                    self.project_dir,
                )
                nuevo_head = salida.strip()
                head_despues = nuevo_head if (rc == 0 and nuevo_head) else head_antes

                # 6. Reiniciar API
                rc, _ = await self._runner(
                    ["sudo", "-n", "systemctl", "restart", "vault_api.service"],
                    self.project_dir,
                )
                if rc != 0:
                    return await self._rollback(
                        motivo="no se pudo reiniciar vault_api.service",
                        head_antes=head_antes,
                        head_despues=head_despues,
                    )

                # 7. Verificar salud de la API
                health_ok = await self._verificar_health(intentos=5)
                if not health_ok:
                    return await self._rollback(
                        motivo=(
                            "la API no respondió 200 en /api/health "
                            "tras el reinicio"
                        ),
                        head_antes=head_antes,
                        head_despues=head_despues,
                    )

                # 8. Verificar protección de /api/items sin token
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
                    )

                # 10. Éxito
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
                    mensaje=mensaje,
                    head_antes=head_antes,
                    head_despues=head_despues,
                    reiniciar_bot=True,
                )
            except Exception as exc:
                detalle = _truncar(str(exc) or type(exc).__name__)
                return ResultadoActualizacion(
                    ok=False,
                    mensaje=f"❌ Error inesperado durante la actualización: {detalle}",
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
            errores.append("la API no respondió 200 en /api/health tras el rollback")

        corto = _head_corto(head_antes)
        if not errores:
            mensaje = (
                f"❌ Actualización fallida: {motivo}. Se restauró la versión "
                f"anterior {corto} y se reinició la API."
            )
        else:
            detalle = _truncar("; ".join(errores))
            mensaje = (
                f"❌ Actualización fallida: {motivo}, y el rollback no se pudo "
                f"completar ({detalle}); revisa la Pi por SSH (Tailscale)."
            )

        return ResultadoActualizacion(
            ok=False,
            mensaje=mensaje,
            head_antes=head_antes,
            head_despues=head_despues,
            reiniciar_bot=False,
        )
