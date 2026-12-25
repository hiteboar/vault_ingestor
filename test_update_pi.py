from dataclasses import dataclass
from pathlib import Path
import sys
import unittest
import asyncio

sys.path.insert(0, str(Path(__file__).resolve().parent))
from core.update_pi import ActualizadorPi, ResultadoActualizacion


class FakeRunner:
    def __init__(self, responses=None, block_event=None):
        self.calls = []
        # responses: dict o lista de tuplas (comando_str, (exit_code, stdout))
        self.responses = responses or {}
        self.block_event = block_event
        self.pull_count = 0

    async def __call__(self, args: list[str], cwd: str) -> tuple[int, str]:
        cmd_str = " ".join(args)
        self.calls.append(args)

        if self.block_event and "pull" in cmd_str:
            await self.block_event.wait()

        # Comportamiento por defecto según comando
        if cmd_str == "git status --porcelain":
            return self.responses.get(cmd_str, (0, ""))
        elif cmd_str == "git rev-parse --abbrev-ref HEAD":
            return self.responses.get(cmd_str, (0, "main\n"))
        elif cmd_str == "git rev-parse HEAD":
            # Distinguir entre antes y después
            rev_counts = sum(1 for c in self.calls if "rev-parse HEAD" in " ".join(c))
            if rev_counts == 1:
                return self.responses.get("rev-parse-head-1", (0, "1111111111111111111111111111111111111111\n"))
            else:
                return self.responses.get("rev-parse-head-2", (0, "2222222222222222222222222222222222222222\n"))
        elif cmd_str == "git pull --ff-only origin main":
            return self.responses.get(cmd_str, (0, "Fast-forward\n"))
        elif "systemctl restart vault_api.service" in cmd_str:
            return self.responses.get("systemctl", (0, ""))
        elif "git reset --hard" in cmd_str:
            return self.responses.get("git reset", (0, ""))

        return self.responses.get(cmd_str, (0, ""))


class FakeHttp:
    def __init__(self, health_sequence=None, items_sequence=None):
        self.health_calls = 0
        self.items_calls = 0
        self.health_sequence = health_sequence or [200]
        self.items_sequence = items_sequence or [401]

    async def __call__(self, url: str) -> int:
        if "/api/health" in url:
            idx = min(self.health_calls, len(self.health_sequence) - 1)
            self.health_calls += 1
            val = self.health_sequence[idx]
            if isinstance(val, Exception):
                raise val
            return val
        elif "/api/items" in url:
            idx = min(self.items_calls, len(self.items_sequence) - 1)
            self.items_calls += 1
            val = self.items_sequence[idx]
            if isinstance(val, Exception):
                raise val
            return val
        return 404


class TestActualizadorPi(unittest.IsolatedAsyncioTestCase):

    async def test_1_exito_con_head_nuevo(self):
        runner = FakeRunner()
        http = FakeHttp(health_sequence=[200], items_sequence=[401])
        sleeps = []

        async def fake_sleep(sec):
            sleeps.append(sec)

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep
        )

        res = await actualizador.ejecutar()

        self.assertTrue(res.ok)
        self.assertTrue(res.reiniciar_bot)
        self.assertIn("1111111", res.mensaje)
        self.assertIn("2222222", res.mensaje)

        # Verificar orden: pull antes que restart vault_api
        pull_idx = -1
        restart_idx = -1
        for i, args in enumerate(runner.calls):
            cmd = " ".join(args)
            if "pull" in cmd:
                pull_idx = i
            if "systemctl restart vault_api.service" in cmd and restart_idx == -1:
                restart_idx = i

        self.assertNotEqual(pull_idx, -1)
        self.assertNotEqual(restart_idx, -1)
        self.assertLess(pull_idx, restart_idx)

    async def test_2_exito_sin_cambios(self):
        # Mismo HEAD antes y después
        runner = FakeRunner({
            "rev-parse-head-1": (0, "1111111111111111111111111111111111111111\n"),
            "rev-parse-head-2": (0, "1111111111111111111111111111111111111111\n"),
        })
        http = FakeHttp(health_sequence=[200], items_sequence=[401])

        async def fake_sleep(sec):
            pass

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep
        )

        res = await actualizador.ejecutar()

        self.assertTrue(res.ok)
        self.assertTrue(res.reiniciar_bot)
        self.assertIn("ya estaba en la última versión", res.mensaje)
        
        # Comprobar que no hay git reset
        for args in runner.calls:
            self.assertNotIn("reset", " ".join(args))

    async def test_3_arbol_sucio(self):
        runner = FakeRunner({
            "git status --porcelain": (0, "M core/update_pi.py\n")
        })
        http = FakeHttp()

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=asyncio.sleep
        )

        res = await actualizador.ejecutar()

        self.assertFalse(res.ok)
        # No hay pull ni restart
        for args in runner.calls:
            cmd = " ".join(args)
            self.assertNotIn("pull", cmd)
            self.assertNotIn("systemctl", cmd)

    async def test_4_rama_distinta_de_main(self):
        runner = FakeRunner({
            "git rev-parse --abbrev-ref HEAD": (0, "feature/otra\n")
        })
        http = FakeHttp()

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=asyncio.sleep
        )

        res = await actualizador.ejecutar()

        self.assertFalse(res.ok)
        self.assertIn("feature/otra", res.mensaje)
        for args in runner.calls:
            cmd = " ".join(args)
            self.assertNotIn("pull", cmd)

    async def test_5_pull_falla(self):
        runner = FakeRunner({
            "git pull --ff-only origin main": (1, "error: Merge conflict\n")
        })
        http = FakeHttp()

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=asyncio.sleep
        )

        res = await actualizador.ejecutar()

        self.assertFalse(res.ok)
        for args in runner.calls:
            cmd = " ".join(args)
            self.assertNotIn("systemctl", cmd)
            self.assertNotIn("reset", cmd)

    async def test_6_health_nunca_200(self):
        runner = FakeRunner()
        # Health siempre da 500 o similar
        http = FakeHttp(health_sequence=[500, 500, 500, 500, 500, 200])

        async def fake_sleep(sec):
            pass

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep
        )

        res = await actualizador.ejecutar()

        self.assertFalse(res.ok)
        self.assertFalse(res.reiniciar_bot)
        self.assertIn("restauró", res.mensaje)

        # Comprobar git reset --hard al head_antes
        reset_encontrado = False
        for args in runner.calls:
            cmd = " ".join(args)
            if "git reset --hard 1111111111111111111111111111111111111111" in cmd:
                reset_encontrado = True
        self.assertTrue(reset_encontrado)

    async def test_7_items_devuelve_200(self):
        runner = FakeRunner()
        # Health bien, pero items da 200 en lugar de 401
        http = FakeHttp(health_sequence=[200], items_sequence=[200])

        async def fake_sleep(sec):
            pass

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep
        )

        res = await actualizador.ejecutar()

        self.assertFalse(res.ok)
        # Rollback presente
        reset_encontrado = any("reset" in " ".join(args) for args in runner.calls)
        self.assertTrue(reset_encontrado)

    async def test_8_concurrencia(self):
        block_event = asyncio.Event()
        runner = FakeRunner(block_event=block_event)
        http = FakeHttp(health_sequence=[200], items_sequence=[401])

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=asyncio.sleep
        )

        # Lanzar la primera ejecución (se quedará bloqueada en el pull)
        task1 = asyncio.create_task(actualizador.ejecutar())
        
        # Dar un pequeño respiro para que entre en ejecucion y active el lock
        await asyncio.sleep(0.01)

        # Lanzar la segunda ejecución concurrente
        res2 = await actualizador.ejecutar()
        self.assertFalse(res2.ok)
        self.assertIn("en curso", res2.mensaje.lower())

        # Liberar el bloqueo de la primera
        block_event.set()
        res1 = await task1

        self.assertTrue(res1.ok)

    async def test_9_health_tarda_y_sleeps(self):
        runner = FakeRunner()
        # Health falla 2 veces con excepcion, luego 200
        http = FakeHttp(
            health_sequence=[ConnectionError("fail1"), ConnectionError("fail2"), 200],
            items_sequence=[401]
        )
        sleeps = []

        async def fake_sleep(sec):
            sleeps.append(sec)

        actualizador = ActualizadorPi(
            project_dir="/fake/dir",
            runner=runner,
            http_get=http,
            sleep=fake_sleep
        )

        res = await actualizador.ejecutar()

        self.assertTrue(res.ok)
        self.assertEqual(sleeps, [2, 2])
