"""Register the helper with Chrome as a native messaging host (Windows, current user)."""
from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Callable

HOST_NAME = "com.jobcopilot.helper"
REGISTRY_KEY = rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}"


def extension_id(spki_der: bytes) -> str:
    """Chrome's extension id: first 32 hex chars of sha256(SPKI DER), each digit 0-f mapped to a-p."""
    hex32 = hashlib.sha256(spki_der).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in hex32)


def winreg_writer(key_path: str, value: str) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, value)


def install(home: Path, manifest_key_b64: str, write_registry: Callable[[str, str], None] = winreg_writer) -> dict:
    ext_id = extension_id(base64.b64decode(manifest_key_b64))
    home = Path(home).resolve()   # Chrome starts the host from its own folder: every path written is absolute
    host_dir = home / "data" / "native-host"
    host_dir.mkdir(parents=True, exist_ok=True)
    cmd = host_dir / "jobcopilot-host.cmd"
    cmd.write_text(f'@echo off\r\nset "JOBFLOW_HOME={home}"\r\n"{sys.executable}" -m jobflow.helper\r\n',
                   encoding="utf-8", newline="")
    manifest = host_dir / f"{HOST_NAME}.json"
    manifest.write_text(json.dumps({
        "name": HOST_NAME,
        "description": "Job Copilot helper",
        "path": str(cmd),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ext_id}/"],
    }, indent=2), encoding="utf-8")
    write_registry(REGISTRY_KEY, str(manifest))
    return {"extension_id": ext_id, "manifest": str(manifest)}
