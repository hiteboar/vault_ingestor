import hashlib
import json
import os
import re
import secrets
import string
import time
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional


def _slugify(text: Optional[str], fallback: str = "user") -> str:
    def _clean(value: Optional[str]) -> str:
        raw = "" if value is None else str(value)
        normalized = unicodedata.normalize("NFKD", raw)
        ascii_only = normalized.encode("ascii", "ignore").decode("ascii").lower()
        return re.sub(r"[^a-z0-9]+", "_", ascii_only).strip("_")[:32].strip("_")

    return _clean(text) or _clean(fallback) or "user"
class AuthManager:
    def __init__(self, state_dir: Path):
        self.state_dir = state_dir
        self.state_file = state_dir / "linked_devices.json"
        self.pin_file = state_dir / "pending_pins.json"
        self.invites_file = state_dir / "pending_invites.json"
        self.users_file = state_dir / "users.json"
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            print(f"[AUTH_ERROR] Could not create state directory: {e}")

        self.linked_devices = self._load(self.state_file)
        self.pending_pins = {}
        self.pending_invites = self._load(self.invites_file)
        self.users = self._load(self.users_file)
        self._migrate_devices()
        self._sync_users()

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

    @staticmethod
    def _merge_user_folders(
        private_folder: Optional[str], *folder_lists: Optional[List[str]]
    ) -> List[str]:
        merged: List[str] = []
        if private_folder:
            merged.append(private_folder)
        for folders in folder_lists:
            if not isinstance(folders, list):
                continue
            for folder in folders:
                if not folder or folder == "*":
                    continue
                if folder.startswith("privado_") and folder != private_folder:
                    continue
                if folder not in merged:
                    merged.append(folder)
        return merged

    def _sync_users(self, save: bool = True):
        if not isinstance(self.users, dict):
            self.users = {}
        changed = False
        sources = list(self.pending_invites.values()) + list(self.linked_devices.values())
        for d in sources:
            if not isinstance(d, dict) or d.get("role") != "standard":
                continue
            uid = d.get("user_id")
            if not uid:
                continue
            existing = self.users.get(uid)
            if not isinstance(existing, dict):
                existing = {}
            existing_name = str(existing.get("name") or "").strip()
            candidate_name = str(d.get("name") or "").strip()
            final_name = existing_name or candidate_name or uid
            final_private = existing.get("private_folder") or d.get("private_folder")
            final_folders = self._merge_user_folders(
                final_private,
                existing.get("allowed_folders"),
                d.get("allowed_folders"),
            )
            if (
                uid not in self.users
                or not isinstance(self.users.get(uid), dict)
                or existing.get("user_id") != uid
                or existing.get("name") != final_name
                or existing.get("role") != "standard"
                or existing.get("private_folder") != final_private
                or existing.get("allowed_folders") != final_folders
                or not existing.get("actualizado_en")
            ):
                self.users[uid] = {
                    "user_id": uid,
                    "name": final_name,
                    "role": "standard",
                    "private_folder": final_private,
                    "allowed_folders": final_folders,
                    "actualizado_en": self._now_iso(),
                }
                changed = True
        if save and changed:
            self._save(self.users_file, self.users)

    def _remember_user(
        self,
        user_id: Optional[str],
        name: Optional[str] = None,
        private_folder: Optional[str] = None,
        allowed_folders: Optional[List[str]] = None,
    ) -> Optional[Dict]:
        if not user_id:
            return None
        existing = self.users.get(user_id)
        if not isinstance(existing, dict):
            existing = {}
        clean_name = str(name).strip() if name is not None else ""
        existing_name = str(existing.get("name") or "").strip()
        final_name = clean_name or existing_name or user_id
        final_private = existing.get("private_folder") or private_folder
        final_folders = self._merge_user_folders(
            final_private,
            existing.get("allowed_folders"),
            allowed_folders,
        )
        record = {
            "user_id": user_id,
            "name": final_name,
            "role": "standard",
            "private_folder": final_private,
            "allowed_folders": final_folders,
            "actualizado_en": self._now_iso(),
        }
        self.users[user_id] = record
        self._save(self.users_file, self.users)
        return record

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
        self,
        role: str,
        allowed_folders: List[str],
        name: Optional[str] = None,
        user_id: Optional[str] = None,
        private_folder: Optional[str] = None,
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
            "user_id": user_id,
            "private_folder": private_folder,
            "linked_at": now_iso,
            "last_seen": now_iso,
        }
        self._save(self.state_file, self.linked_devices)
        if user_id and role == "standard":
            self._remember_user(
                user_id,
                private_folder=private_folder,
                allowed_folders=allowed_folders,
            )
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
            "user_id": "admin" if role == "admin" else None,
            "private_folder": None,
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
            user_id=session.get("user_id"),
            private_folder=session.get("private_folder"),
        )

    def create_invite(
        self,
        name: Optional[str] = None,
        allowed_folders: Optional[List[str]] = None,
        role: str = "standard",
        expires_minutes: int = 60,
        user_id: Optional[str] = None,
    ) -> Dict:
        now = time.time()
        self._prune_invites(now)
        minutes = max(5, min(1440, int(expires_minutes)))
        folders = ["*"] if allowed_folders is None else list(allowed_folders)
        all_records = [
            d
            for d in list(self.users.values())
            + list(self.linked_devices.values())
            + list(self.pending_invites.values())
            if isinstance(d, dict)
        ]

        if role != "standard":
            assigned_user_id = user_id or ("admin" if role == "admin" else None)
            private_folder = None
        else:
            matches = []
            if user_id:
                matches = [d for d in all_records if d.get("user_id") == user_id]
                if not matches:
                    raise ValueError("user_id desconocido")
                assigned_user_id = user_id
                if not name or not str(name).strip():
                    existing_name = next((d.get("name") for d in matches if d.get("name")), None)
                    if existing_name:
                        name = existing_name
                private_folder = next(
                    (d.get("private_folder") for d in matches if d.get("private_folder")),
                    None,
                )
                if not private_folder:
                    private_folder = f"privado_{_slugify(name or assigned_user_id, assigned_user_id)}"
            else:
                assigned_user_id = f"usr_{secrets.token_hex(6)}"
                private_folder = f"privado_{_slugify(name or assigned_user_id, assigned_user_id)}"

            other_private_folders = {
                d.get("private_folder")
                for d in all_records
                if d.get("private_folder") and d.get("user_id") != assigned_user_id
            }
            if private_folder in other_private_folders:
                private_folder = f"{private_folder}_{assigned_user_id[-4:]}"

            if user_id:
                passed_folders = [] if allowed_folders is None else list(allowed_folders)
                if "*" in passed_folders:
                    folders = ["*"]
                else:
                    folders = self._merge_user_folders(
                        private_folder,
                        *(m.get("allowed_folders") for m in matches),
                        passed_folders,
                    )
            elif "*" in folders:
                folders = ["*"]
            else:
                folders = [private_folder] + [f for f in folders if f != private_folder and not f.startswith("privado_")]

        invite_token = secrets.token_urlsafe(32)
        pin = self._unique_pin()
        expires_in = minutes * 60
        expires_at = now + expires_in
        self.pending_invites[self._hash(invite_token)] = {
            "pin_hash": self._hash(pin),
            "name": name,
            "role": role,
            "allowed_folders": folders,
            "user_id": assigned_user_id,
            "private_folder": private_folder,
            "created_at": now,
            "expires_at": expires_at,
        }
        self._save(self.invites_file, self.pending_invites)
        if role == "standard":
            self._remember_user(
                assigned_user_id,
                name=name,
                private_folder=private_folder,
                allowed_folders=folders,
            )
        return {
            "invite_token": invite_token,
            "pin": pin,
            "expires_at": expires_at,
            "expires_in": expires_in,
            "name": name,
            "role": role,
            "allowed_folders": folders,
            "user_id": assigned_user_id,
            "private_folder": private_folder,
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
            user_id=entry.get("user_id"),
            private_folder=entry.get("private_folder"),
        )

    def list_devices(self) -> List[Dict]:
        devices = [
            {
                "id": d.get("id"),
                "name": d.get("name"),
                "role": d.get("role"),
                "allowed_folders": d.get("allowed_folders"),
                "user_id": d.get("user_id"),
                "private_folder": d.get("private_folder"),
                "linked_at": d.get("linked_at"),
                "last_seen": d.get("last_seen"),
            }
            for d in self.linked_devices.values()
            if isinstance(d, dict)
        ]
        devices.sort(key=lambda item: item.get("linked_at") or "")
        return devices

    def update_device_folders(
        self, device_id: str, folders: List[str]
    ) -> Optional[Dict]:
        for d in self.linked_devices.values():
            if isinstance(d, dict) and d.get("id") == device_id:
                priv = d.get("private_folder")
                if "*" in folders:
                    new = ["*"]
                else:
                    clean = list(
                        dict.fromkeys(
                            f
                            for f in folders
                            if f and not f.startswith("privado_") and f != priv
                        )
                    )
                    new = ([priv] if priv else []) + clean
                d["allowed_folders"] = new
                self._save(self.state_file, self.linked_devices)
                return {
                    "id": d.get("id"),
                    "name": d.get("name"),
                    "role": d.get("role"),
                    "allowed_folders": d.get("allowed_folders"),
                    "user_id": d.get("user_id"),
                    "private_folder": d.get("private_folder"),
                    "linked_at": d.get("linked_at"),
                    "last_seen": d.get("last_seen"),
                }
        return None

    def grant_folder_to_user(self, user_id: str, folder: str) -> int:
        if not user_id or not folder or folder == "*":
            return 0
        updated = 0
        changed = False
        for d in self.linked_devices.values():
            if not isinstance(d, dict) or d.get("user_id") != user_id:
                continue
            if folder == d.get("private_folder"):
                continue
            folders = d.get("allowed_folders")
            if not isinstance(folders, list):
                folders = []
            if "*" in folders:
                continue
            if folder not in folders:
                d["allowed_folders"] = list(folders) + [folder]
                changed = True
                updated += 1
        if changed:
            self._save(self.state_file, self.linked_devices)
        return updated

    def revoke_folder_from_user(self, user_id: str, folder: str) -> int:
        if not user_id or not folder or folder == "*":
            return 0
        updated = 0
        changed = False
        for d in self.linked_devices.values():
            if not isinstance(d, dict) or d.get("user_id") != user_id:
                continue
            if folder == d.get("private_folder"):
                continue
            folders = d.get("allowed_folders")
            if not isinstance(folders, list) or "*" in folders:
                continue
            if folder in folders:
                d["allowed_folders"] = [f for f in folders if f != folder]
                changed = True
                updated += 1
        if changed:
            self._save(self.state_file, self.linked_devices)
        return updated

    def list_users(self) -> List[Dict]:
        users_by_id: Dict[str, Dict] = {}
        device_counts: Dict[str, int] = {}
        if isinstance(self.users, dict):
            for uid, u in self.users.items():
                if not isinstance(u, dict) or u.get("role", "standard") != "standard":
                    continue
                resolved_uid = u.get("user_id") or uid
                if not resolved_uid or resolved_uid in users_by_id:
                    continue
                users_by_id[resolved_uid] = {
                    "user_id": resolved_uid,
                    "name": u.get("name") or resolved_uid,
                    "role": "standard",
                    "devices": 0,
                    "private_folder": u.get("private_folder"),
                }
        for d in self.linked_devices.values():
            if not isinstance(d, dict):
                continue
            uid = d.get("user_id")
            if not uid:
                continue
            device_counts[uid] = device_counts.get(uid, 0) + 1
            if uid not in users_by_id:
                users_by_id[uid] = {
                    "user_id": uid,
                    "name": d.get("name") or uid,
                    "role": d.get("role", "standard"),
                    "devices": 0,
                    "private_folder": d.get("private_folder"),
                }
            elif not users_by_id[uid].get("private_folder") and d.get("private_folder"):
                users_by_id[uid]["private_folder"] = d.get("private_folder")
        for uid, user in users_by_id.items():
            user["devices"] = device_counts.get(uid, 0)
        users = list(users_by_id.values())
        users.sort(key=lambda u: (u.get("name") or "", u.get("user_id") or ""))
        return users

    def revoke_user_devices(self, user_id: str) -> int:
        if not user_id:
            return 0
        tokens = [
            token
            for token, d in self.linked_devices.items()
            if isinstance(d, dict) and d.get("user_id") == user_id
        ]
        if not tokens:
            return 0
        for token in tokens:
            del self.linked_devices[token]
        self._save(self.state_file, self.linked_devices)
        return len(tokens)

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
