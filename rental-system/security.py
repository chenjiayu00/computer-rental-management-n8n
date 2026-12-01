import ctypes
import json
import os
import secrets
import time
from ctypes import wintypes
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from rental_db import Settings


COOKIE = "computer_rental_session"
SESSION_LIFETIME = 12 * 60 * 60
ROOT = Path(__file__).resolve().parent

ROLE_NAMES = {
    "admin": "系统管理员", "operator": "运营人员", "warehouse": "仓库管理员",
    "technician": "售后技术人员", "finance": "财务人员", "manager": "企业管理人员",
}
READ = {
    "admin": {"assets", "models", "customers", "orders", "delivery", "returns", "tickets", "finance", "reports", "system"},
    "operator": {"assets", "models", "customers", "orders", "delivery", "returns", "tickets", "finance"},
    "warehouse": {"assets", "models", "customers", "orders", "delivery", "returns", "tickets"},
    "technician": {"assets", "models", "customers", "orders", "returns", "tickets"},
    "finance": {"customers", "orders", "returns", "finance", "reports"},
    "manager": {"assets", "models", "customers", "orders", "delivery", "returns", "tickets", "finance", "reports"},
}
for modules in READ.values():
    modules.add("employees")
WRITE = {
    "admin": READ["admin"] - {"reports"},
    "operator": {"customers", "orders", "delivery", "returns", "tickets"},
    "warehouse": {"assets", "models", "delivery", "returns"},
    "technician": {"tickets"},
    "finance": {"finance"},
    "manager": set(),
}


class DataBlob(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect_bytes(value, *, decrypt=False):
    if os.name != "nt":
        raise OSError("本机数据库凭据使用 Windows DPAPI 保护")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    description = ctypes.POINTER(wintypes.LPWSTR) if decrypt else wintypes.LPCWSTR
    blob_pointer = ctypes.POINTER(DataBlob)
    operation.argtypes = [blob_pointer, description, blob_pointer, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, blob_pointer]
    operation.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    source, result = DataBlob(len(value), buffer), DataBlob()
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        kernel.LocalFree(result.data)


def state_path(folder=None):
    return Path(folder or os.environ.get("COMPUTER_RENTAL_STATE") or ROOT / "instance") / "mysql.bin"


def reminder_token_path(folder=None):
    return state_path(folder).with_name("n8n-reminders.bin")


def load_reminder_token(folder=None):
    return protect_bytes(reminder_token_path(folder).read_bytes(), decrypt=True)


def review_token_path(folder=None):
    return state_path(folder).with_name("n8n-order-review.bin")


def load_review_token(folder=None):
    return protect_bytes(review_token_path(folder).read_bytes(), decrypt=True)


def load_settings(folder=None):
    return Settings(**json.loads(protect_bytes(state_path(folder).read_bytes(), decrypt=True)))


def save_settings(settings, folder=None):
    path = state_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = protect_bytes(json.dumps(asdict(settings)).encode())
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary.write(payload)
    os.replace(temporary.name, path)


class Sessions:
    def __init__(self):
        self.entries = {}
        self.lock = RLock()

    def put(self, user_id, previous):
        with self.lock:
            self.entries.pop(previous, None)
            now = time.monotonic()
            self.entries = {key: record for key, record in self.entries.items() if record[1] > now}
            token = secrets.token_urlsafe(32)
            self.entries[token] = (user_id, now + SESSION_LIFETIME)
            return token

    def user(self, token):
        with self.lock:
            record = self.entries.get(token)
            if record and record[1] > time.monotonic():
                return record[0]
            self.entries.pop(token, None)
            return None

    def revoke(self, token):
        with self.lock:
            self.entries.pop(token, None)

    def revoke_user(self, user_id):
        with self.lock:
            self.entries = {key: record for key, record in self.entries.items() if record[0] != user_id}
