import unittest
import tempfile
from pathlib import Path

from core.auth import AuthManager


class TestReinvitar147(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name)
        self.auth = AuthManager(self.state_dir)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_reinvitar_flujo_completo(self):
        # 1. create_invite(name=Teresa, allowed_folders=[compartida])
        invite_data = self.auth.create_invite(name="Teresa", allowed_folders=["compartida"])
        invite_token = invite_data.get("invite_token")
        invite_private_folder = invite_data.get("private_folder")
        self.assertIsNotNone(invite_token)
        self.assertIsNotNone(invite_private_folder)

        # 2. redeem_invite(invite_token)
        device_token = self.auth.redeem_invite(invite_token)
        self.assertIsNotNone(device_token)

        # 3. device user_id/private_folder via get_device_info(token)
        dev_info = self.auth.get_device_info(device_token)
        self.assertIsNotNone(dev_info)
        user_id = dev_info.get("user_id")
        private_folder = dev_info.get("private_folder")
        self.assertIsNotNone(user_id)
        self.assertIsNotNone(private_folder)
        self.assertEqual(private_folder, invite_private_folder)

        # 4. revoke_user_devices(user_id)
        revoked = self.auth.revoke_user_devices(user_id)
        self.assertEqual(revoked, 1)

        # 5. list_users incluye user devices=0
        users = self.auth.list_users()
        teresa_user = next(
            (u for u in users if u.get("id") == user_id or u.get("user_id") == user_id),
            None,
        )
        self.assertIsNotNone(teresa_user)
        self.assertEqual(teresa_user.get("devices_count", teresa_user.get("devices", 0)), 0)

        # 6. create_invite(allowed_folders=[], user_id=user_id) mismo user_id/private_folder y allowed incluye compartida+private_folder
        new_invite_data = self.auth.create_invite(name="Teresa", allowed_folders=[], user_id=user_id)
        new_token = new_invite_data.get("invite_token")
        self.assertIsNotNone(new_token)
        self.assertEqual(new_invite_data.get("user_id"), user_id)
        self.assertEqual(new_invite_data.get("private_folder"), private_folder)

        new_device_token = self.auth.redeem_invite(new_token)
        self.assertIsNotNone(new_device_token)
        new_dev_info = self.auth.get_device_info(new_device_token)
        self.assertIsNotNone(new_dev_info)
        self.assertEqual(new_dev_info.get("user_id"), user_id)
        self.assertEqual(new_dev_info.get("private_folder"), private_folder)

        allowed = new_dev_info.get("allowed_folders", [])
        self.assertIn("compartida", allowed)
        self.assertIn(private_folder, allowed)

        # 7. segundo redeem mismo invite None
        second_redeem = self.auth.redeem_invite(new_token)
        self.assertIsNone(second_redeem)

        # 8. create_invite user_id desconocido ValueError
        with self.assertRaises(ValueError):
            self.auth.create_invite(name="Inexistente", allowed_folders=[], user_id="user_desconocido_99999")

        # 9. texto App.js contiene Reinvitar y usersSinDispositivos
        app_js_path = Path(__file__).parent / "vault_mobile" / "App.js"
        content = app_js_path.read_text(encoding="utf-8")
        self.assertIn("Reinvitar", content)
        self.assertIn("usersSinDispositivos", content)


if __name__ == "__main__":
    unittest.main()
