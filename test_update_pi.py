import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.update_pi import ActualizadorPi


async def fake_sleep(_seconds: float) -> None:
    return None


class FakeRunner:
    def __init__(self, responses=None, block_event=None):
        self.responses = dict(responses) if responses else {}
        self.block_event = block_event
        self.calls: list[list[str]] = []
        self._head_calls = 0
        self._seq_indices: dict[str, int] = {}

    def _resolve(self, key: str, default: tuple[int, str]) -> tuple[int, str]:
        value = self.responses.get(key, default)
        if isinstance(value, list):
            idx = self._seq_indices.get(key, 0)
            self._seq_indices[key] = idx + 1
            return value[min(idx, len(value) - 1)]
        return value

    async def __call__(self, args: list[str], cwd: str) -> tuple[int, str]:
        self.calls.append(list(args))
        cmd = " ".join(args)

        if self.block_event is not None and "pull" in cmd:
            await self.block_event.wait()

        if cmd == "git rev-parse --abbrev-ref HEAD":
            return self._resolve("rama", (0, "main\n"))

        if cmd == "git rev-parse HEAD":
            self._head_calls += 1
            if self._head_calls == 1:
                return self._resolve("rev-parse-head-1", (0, "1" * 40 + "\n"))
            return self._resolve("rev-parse-head-2", (0, "2" * 40 + "\n"))

        if cmd == "git fetch origin main":
            if cmd in self.responses:
                return self._resolve(cmd, (0, ""))
            return self._resolve("fetch", (0, ""))

        if cmd == "git diff --name-only HEAD..origin/main":
            return self._resolve("diff-entrantes", (0, ""))

        if cmd == "git status --porcelain=v1 -uall":
            return self._resolve("status", (0, ""))

        if cmd == "git -c core.fileMode=false diff HEAD --name-only":
            return self._resolve("diff-contenido", (0, ""))

        if cmd.startswith("git checkout HEAD --"):
            if cmd in self.responses:
                return self._resolve(cmd, (0, ""))
            return self._resolve("checkout", (0, ""))

        if cmd.startswith("git stash push"):
            return self._resolve(
                "stash-push",
                (0, "Saved working directory and index state WIP on main\n"),
            )

        if cmd == "git stash list -1 --format=%gd":
            return self._resolve("stash-list", (0, "stash@{0}\n"))

        if cmd == "git pull --ff-only origin main":
            return self._resolve(cmd, (0, "Fast-forward\n"))

        if "systemctl restart vault_api" in cmd:
            return self._resolve("systemctl", (0, ""))

        if cmd.startswith("git reset"):
            if cmd in self.responses:
                return self._resolve(cmd, (0, ""))
            return self._resolve("reset", (0, ""))

        return self._resolve(cmd, (0, ""))


class FakeHttp:
    def __init__(self, health_sequence=None, items_sequence=None):
        self.health_sequence = (
            list(health_sequence) if health_sequence is not None else [200]
        )
        self.items_sequence = (
            list(items_sequence) if items_sequence is not None else [401]
        )
        self.calls: list[str] = []
        self._health_idx = 0
        self._items_idx = 0

    async def __call__(self, url: str) -> int:
        self.calls.append(url)
        if "/api/health" in url:
            seq = self.health_sequence
            val = seq[min(self._health_idx, len(seq) - 1)]
            self._health_idx += 1
        else:
            seq = self.items_sequence
            val = seq[min(self._items_idx, len(seq) - 1)]
            self._items_idx += 1

        if isinstance(val, BaseException):
            raise val
        if isinstance(val, type) and issubclass(val, BaseException):
            raise val()
        return int(val)


def comandos(runner: FakeRunner) -> list[str]:
    return [" ".join(args) for args in runner.calls]


class TestActualizadorPi(unittest.IsolatedAsyncioTestCase):
    async def test_01_exito_head_nuevo(self):
        runner = FakeRunner()
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertTrue(res.ok)
        self.assertTrue(res.reiniciar_bot)
        self.assertIn("1111111", res.mensaje)
        self.assertIn("2222222", res.mensaje)
        idx_pull = next(
            i for i, c in enumerate(cmds) if c == "git pull --ff-only origin main"
        )
        idx_restart = next(
            i for i, c in enumerate(cmds) if "systemctl restart vault_api" in c
        )
        self.assertLess(idx_pull, idx_restart)

    async def test_02_sin_cambios(self):
        runner = FakeRunner(
            responses={"rev-parse-head-2": (0, "1" * 40 + "\n")}
        )
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertTrue(res.ok)
        self.assertIn("ya estaba en la última versión", res.mensaje)
        self.assertFalse(any("git reset" in c for c in cmds))

    async def test_03_no_seguidos_sin_colision(self):
        runner = FakeRunner(
            responses={
                "status": (0, "?? notas.txt\n?? api/main.py.bak\n"),
                "diff-entrantes": (0, "core/otro.py\n"),
            }
        )
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertTrue(res.ok)
        self.assertFalse(any("stash push" in c for c in cmds))
        self.assertIn("ignorado", res.mensaje.lower())

    async def test_04_colision_no_seguido(self):
        runner = FakeRunner(
            responses={
                "status": (0, "?? core/nuevo.py\n"),
                "diff-entrantes": (0, "core/nuevo.py\n"),
            }
        )
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertFalse(res.ok)
        self.assertFalse(res.reiniciar_bot)
        self.assertIn("core/nuevo.py", res.mensaje)
        self.assertFalse(any("stash" in c for c in cmds))
        self.assertFalse(any("git pull" in c for c in cmds))
        self.assertFalse(any("systemctl" in c for c in cmds))

    async def test_05_solo_modo(self):
        runner = FakeRunner(
            responses={
                "status": (0, " M core/update_pi.py\n"),
                "diff-contenido": (0, ""),
            }
        )
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertTrue(res.ok)
        self.assertTrue(
            any(
                c.startswith("git checkout HEAD --")
                and "core/update_pi.py" in c
                for c in cmds
            )
        )
        self.assertFalse(any("stash" in c for c in cmds))
        self.assertIn("modo", res.mensaje.lower())

    async def test_06_cambios_contenido(self):
        runner = FakeRunner(
            responses={
                "status": (0, " M core/update_pi.py\n"),
                "diff-contenido": (0, "core/update_pi.py\n"),
            }
        )
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertTrue(res.ok)
        idx_stash = next(
            i for i, c in enumerate(cmds) if c.startswith("git stash push")
        )
        idx_pull = next(
            i for i, c in enumerate(cmds) if c == "git pull --ff-only origin main"
        )
        self.assertLess(idx_stash, idx_pull)
        self.assertIn("vault-update-", cmds[idx_stash])
        self.assertIn("core/update_pi.py", res.mensaje)
        self.assertIn("stash@{0}", res.mensaje)
        self.assertIn("git stash apply", res.mensaje)
        self.assertFalse(
            any("stash pop" in c or "stash apply" in c for c in cmds)
        )

    async def test_07_stash_falla(self):
        runner = FakeRunner(
            responses={
                "status": (0, " M core/update_pi.py\n"),
                "diff-contenido": (0, "core/update_pi.py\n"),
                "stash-push": (1, "error\n"),
            }
        )
        http = FakeHttp()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep,
        )

        res = await actualizador.ejecutar()
        cmds = comandos(runner)

        self.assertFalse(res.ok)
        self.assertFalse(res.reiniciar_bot)
        self.assertFalse(any("git pull" in c for c in cmds))
        self.assertFalse(any("systemctl" in c for c in cmds))

    async def test_08_rama_distinta(self):
        runner = FakeRunner(responses={"rama": (0, "feature/otra\n")})
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=FakeHttp(), sleep=fake_sleep
        )
        res = await actualizador.ejecutar()
        self.assertFalse(res.ok)
        self.assertIn("feature/otra", res.mensaje)
        cmds = [" ".join(c) for c in runner.calls]
        self.assertNotIn("git pull --ff-only origin main", cmds)

    async def test_09_pull_falla(self):
        runner = FakeRunner(responses={"git pull --ff-only origin main": (1, "error\n")})
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=FakeHttp(), sleep=fake_sleep
        )
        res = await actualizador.ejecutar()
        self.assertFalse(res.ok)
        cmds = [" ".join(c) for c in runner.calls]
        self.assertNotIn("systemctl restart bot", cmds)
        self.assertFalse(any("reset --hard" in c for c in cmds))

    async def test_10_health_nunca_200(self):
        http = FakeHttp(health_sequence=[500, 500, 500, 500, 500, 200])
        runner = FakeRunner()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=http, sleep=fake_sleep
        )
        res = await actualizador.ejecutar()
        self.assertFalse(res.ok)
        cmds = [" ".join(c) for c in runner.calls]
        self.assertNotIn("systemctl restart bot", cmds)
        self.assertIn("restauró", res.mensaje.lower())
        reset_cmd = f"git reset --hard {'1' * 40}"
        self.assertIn(reset_cmd, cmds)

    async def test_11_health_falla_con_contenido_apartado(self):
        responses = {
            "status": (0, " M core/update_pi.py\n"),
            "diff-contenido": (0, "core/update_pi.py\n"),
        }
        http = FakeHttp(health_sequence=[500, 500, 500, 500, 500, 200])
        runner = FakeRunner(responses=responses)
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=http, sleep=fake_sleep
        )
        res = await actualizador.ejecutar()
        self.assertFalse(res.ok)
        reset_cmd = f"git reset --hard {'1' * 40}"
        cmds = [" ".join(c) for c in runner.calls]
        self.assertIn(reset_cmd, cmds)
        self.assertIn("stash", res.mensaje.lower())
        self.assertFalse(any("stash pop" in c for c in cmds))
        self.assertFalse(any("stash apply" in c for c in cmds))

    async def test_12_items_200(self):
        http = FakeHttp(items_sequence=[200])
        runner = FakeRunner()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=http, sleep=fake_sleep
        )
        res = await actualizador.ejecutar()
        self.assertFalse(res.ok)
        reset_cmd = f"git reset --hard {'1' * 40}"
        cmds = [" ".join(c) for c in runner.calls]
        self.assertIn(reset_cmd, cmds)

    async def test_13_concurrencia(self):
        block_event = asyncio.Event()
        runner = FakeRunner(block_event=block_event)
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=FakeHttp(), sleep=fake_sleep
        )
        task1 = asyncio.create_task(actualizador.ejecutar())
        await asyncio.sleep(0.01)
        res2 = await actualizador.ejecutar()
        self.assertFalse(res2.ok)
        self.assertIn("en curso", res2.mensaje.lower())
        block_event.set()
        res1 = await task1
        self.assertTrue(res1.ok)

    async def test_14_health_tarda(self):
        sleeps = []

        async def custom_sleep(secs):
            sleeps.append(secs)

        http = FakeHttp(health_sequence=[ConnectionError, ConnectionError, 200])
        runner = FakeRunner()
        actualizador = ActualizadorPi(
            project_dir="/fake/dir", runner=runner, http_get=http, sleep=custom_sleep
        )
        res = await actualizador.ejecutar()
        self.assertTrue(res.ok)
        self.assertEqual(sleeps, [2, 2])
