import hashlib
import json
import os
import secrets
import string
import time
from pathlib import Path
from typing import Dict, List, Optional


class AuthManager:
    def __init__(self, state_dir: Path):
        self.state_dir = state_dir
        self.state_file = state_dir / "linked_devices.json"
        self.pin_file = state_dir / "pending_pins.json"
        self.invites_file = state_dir / "pending_invites.json"
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            print(f"[AUTH_ERROR] Could not create state directory: {e}")

        self.linked_devices = self._load(self.state_file)
        self.pending_pins = {}
        self.pending_invites = self._load(self.invites_file)
        self._migrate_devices()

    @staticmethod
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _now_iso() -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    @staticmethod
    def _unique_device_id(used: set) -> str:
        while True:
            device_id = secrets.token_hex(6)
            if device_id not in used:
                return device_id

    def _load(self, path: Path) -> Dict:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save(self, path: Path, data: Dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{path.name}.{secrets.token_hex(4)}.tmp"
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def _migrate_devices(self):
        used = {
            d["id"]
            for d in self.linked_devices.values()
            if isinstance(d, dict) and d.get("id")
        }
        changed = False
        for d in self.linked_devices.values():
            if not isinstance(d, dict):
                continue
            if not d.get("id"):
                new_id = self._unique_device_id(used)
                d["id"] = new_id
                used.add(new_id)
                changed = True
            if not d.get("name"):
                d["name"] = "Dispositivo"
                changed = True
        if changed:
            self._save(self.state_file, self.linked_devices)

    def _prune_invites(self, now: Optional[float] = None) -> bool:
        if now is None:
            now = time.time()
        expired = [
            k
            for k, v in self.pending_invites.items()
            if not isinstance(v, dict) or now > v.get("expires_at", 0)
        ]
        if not expired:
            return False
        for k in expired:
            del self.pending_invites[k]
        self._save(self.invites_file, self.pending_invites)
        return True

    def _unique_pin(self) -> str:
        used_hashes = {
            v.get("pin_hash")
            for v in self.pending_invites.values()
            if isinstance(v, dict) and v.get("pin_hash")
        }
        while True:
            pin = "".join(secrets.choice(string.digits) for _ in range(6))
            if pin not in self.pending_pins and self._hash(pin) not in used_hashes:
                return pin

    def _new_device(
        self, role: str, allowed_folders: List[str], name: Optional[str] = None
    ) -> str:
        now_iso = self._now_iso()
        used = {
            d["id"]
            for d in self.linked_devices.values()
            if isinstance(d, dict) and d.get("id")
        }
        token = secrets.token_urlsafe(32)
        self.linked_devices[token] = {
            "id": self._unique_device_id(used),
            "name": name or "Dispositivo",
            "role": role,
            "allowed_folders": ["*"] if allowed_folders is None else list(allowed_folders),
            "linked_at": now_iso,
            "last_seen": now_iso,
        }
        self._save(self.state_file, self.linked_devices)
        return token

    def generate_pin(
        self,
        role: str = "admin",
        allowed_folders: Optional[List[str]] = None,
        name: Optional[str] = None,
    ) -> str:
        if allowed_folders is None:
            allowed_folders = ["*"]
        self._prune_invites()
        pin = self._unique_pin()
        self.pending_pins[pin] = {
            "role": role,
            "allowed_folders": list(allowed_folders),
            "name": name,
            "expires_at": time.time() + 300,
        }
        return pin

    def verify_pin(self, pin: str, device_name: Optional[str] = None) -> Optional[str]:
        if pin not in self.pending_pins:
            return None
        session = self.pending_pins.pop(pin)
        if time.time() > session["expires_at"]:
            return None
        name = device_name or session.get("name") or "Dispositivo"
        return self._new_device(
            session.get("role", "admin"),
            session.get("allowed_folders", ["*"]),
            name,
        )

    def create_invite(
        self,
        name: Optional[str] = None,
        allowed_folders: Optional[List[str]] = None,
        role: str = "standard",
        expires_minutes: int = 60,
    ) -> Dict:
        now = time.time()
        self._prune_invites(now)
        minutes = max(5, min(1440, int(expires_minutes)))
        folders = ["*"] if allowed_folders is None else list(allowed_folders)
        invite_token = secrets.token_urlsafe(32)
        pin = self._unique_pin()
        expires_in = minutes * 60
        expires_at = now + expires_in
        self.pending_invites[self._hash(invite_token)] = {
            "pin_hash": self._hash(pin),
            "name": name,
            "role": role,
            "allowed_folders": folders,
            "created_at": now,
            "expires_at": expires_at,
        }
        self._save(self.invites_file, self.pending_invites)
        return {
            "invite_token": invite_token,
            "pin": pin,
            "expires_at": expires_at,
            "expires_in": expires_in,
            "name": name,
            "role": role,
            "allowed_folders": folders,
        }

    def redeem_invite(
        self,
        invite_token: Optional[str] = None,
        pin: Optional[str] = None,
        device_name: Optional[str] = None,
    ) -> Optional[str]:
        match_key = None
        if invite_token:
            target = self._hash(invite_token.strip())
            for k in self.pending_invites:
                if secrets.compare_digest(k, target):
                    match_key = k
                    break
        elif pin:
            target = self._hash(str(pin).strip())
            for k, v in self.pending_invites.items():
                if isinstance(v, dict) and secrets.compare_digest(
                    str(v.get("pin_hash", "")), target
                ):
                    match_key = k
                    break
        if match_key is None:
            return None
        entry = self.pending_invites.pop(match_key)
        self._save(self.invites_file, self.pending_invites)
        if not isinstance(entry, dict) or time.time() > entry.get("expires_at", 0):
            return None
        name = device_name or entry.get("name") or "Dispositivo"
        return self._new_device(
            entry.get("role", "standard"),
            entry.get("allowed_folders", ["*"]),
            name,
        )

    def list_devices(self) -> List[Dict]:
        devices = [
            {
                "id": d.get("id"),
                "name": d.get("name"),
                "role": d.get("role"),
                "allowed_folders": d.get("allowed_folders"),
                "linked_at": d.get("linked_at"),
                "last_seen": d.get("last_seen"),
            }
            for d in self.linked_devices.values()
            if isinstance(d, dict)
        ]
        devices.sort(key=lambda item: item.get("linked_at") or "")
        return devices

    def revoke_device(self, device_id: str) -> bool:
        for token, d in list(self.linked_devices.items()):
            if isinstance(d, dict) and d.get("id") == device_id:
                del self.linked_devices[token]
                self._save(self.state_file, self.linked_devices)
                return True
        return False

    def revoke_other_devices(self, current_token: str) -> int:
        if current_token not in self.linked_devices:
            return 0
        current_device = self.linked_devices[current_token]
        other_tokens = [t for t in self.linked_devices if t != current_token]
        if not other_tokens:
            return 0
        self.linked_devices = {current_token: current_device}
        self._save(self.state_file, self.linked_devices)
        return len(other_tokens)

    def is_token_valid(self, token: str) -> bool:
        if token in self.linked_devices:
            self.linked_devices[token]["last_seen"] = self._now_iso()
            self._save(self.state_file, self.linked_devices)
            return True
        return False

    def get_device_info(self, token: str) -> Optional[Dict]:
        if self.is_token_valid(token):
            return self.linked_devices[token]
        return None

    def get_admins_count(self) -> int:
        return sum(1 for d in self.linked_devices.values() if d.get("role") == "admin")

    def revoke_token(self, token: str):
        if token in self.linked_devices:
            del self.linked_devices[token]
            self._save(self.state_file, self.linked_devices)
