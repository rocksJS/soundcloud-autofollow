"""Настройки SoundCloud Unfollow и безопасное хранение секретов.

На Windows секреты (Client Secret и OAuth-токены) шифруются через DPAPI
(CryptProtectData) и привязаны к текущему пользователю. На других системах
сохраняются в base64 — это лишь защита от случайного просмотра.
"""

from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import sys
from pathlib import Path

APP_NAME = "SoundCloudUnfollow"

DEFAULTS = {
    "client_id": "",
    "redirect_uri": "http://localhost:3000/callback",
    "remember_secret": True,
    "keep": [],
    "delay_ms": 1500,
    "max_unfollow": 0,
}


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / APP_NAME


class _Blob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Шифрование/расшифровка через Windows DPAPI."""
    if sys.platform != "win32":
        raise OSError("DPAPI доступен только в Windows")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()

    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            ctypes.c_wchar_p(APP_NAME),
            None,
            None,
            None,
            0,
            ctypes.byref(blob_out),
        )
    else:
        description = ctypes.c_wchar_p()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            ctypes.byref(description),
            None,
            None,
            None,
            0,
            ctypes.byref(blob_out),
        )

    if not ok:
        raise ctypes.WinError()

    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def protect(value: str) -> str:
    raw = value.encode("utf-8")
    if sys.platform == "win32":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode("ascii")
        except OSError:
            pass
    return "plain:" + base64.b64encode(raw).decode("ascii")


def unprotect(value: str) -> str:
    if not value:
        return ""
    try:
        scheme, _, payload = value.partition(":")
        raw = base64.b64decode(payload)
        if scheme == "dpapi":
            return _dpapi(raw, False).decode("utf-8")
        if scheme == "plain":
            return raw.decode("utf-8")
    except (ValueError, OSError, UnicodeDecodeError):
        pass
    return ""


class Config:
    """Настройки в %APPDATA%\\SoundCloudUnfollow\\config.json."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else config_dir() / "config.json"
        self.data = copy.deepcopy(DEFAULTS)
        self.client_secret = ""
        self.tokens: dict = {}
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for key in DEFAULTS:
            if key in raw:
                self.data[key] = raw[key]
        if not isinstance(self.data.get("keep"), list):
            self.data["keep"] = []
        self.client_secret = unprotect(str(raw.get("client_secret", "")))
        tokens_raw = unprotect(str(raw.get("tokens", "")))
        if tokens_raw:
            try:
                tokens = json.loads(tokens_raw)
                if isinstance(tokens, dict):
                    self.tokens = tokens
            except ValueError:
                self.tokens = {}

    def save(self) -> None:
        payload = dict(self.data)
        if self.data.get("remember_secret") and self.client_secret:
            payload["client_secret"] = protect(self.client_secret)
        else:
            payload.pop("client_secret", None)
        if self.tokens and self.data.get("remember_secret"):
            payload["tokens"] = protect(json.dumps(self.tokens, ensure_ascii=False))
        else:
            payload.pop("tokens", None)

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), "utf-8")
        os.replace(temporary, self.path)

        if os.name != "nt":
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
