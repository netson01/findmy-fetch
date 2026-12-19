"""FindMy BaseAnisetteProvider backed by os-findmy-e machoadi (iTunes CoreADI 4.19)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from findmy.reports.anisette import BaseAnisetteProvider
from typing_extensions import override

ROOT = Path(__file__).resolve().parent
MACHODI = ROOT / "vendor" / "os-findmy-e" / "tools" / "machoadi"
CLI = MACHODI / "mac_anisette.py"
WINDOW = 30

# Must match mac_anisette.DEFAULT_CLIENT_INFO (provisioned identity).
_CLIENT = "<MacBookPro13,2> <macOS;13.1;22C65> <com.apple.AuthKit/1 (com.apple.akd/1.0)>"
_USER_AGENT = "akd/1.0 CFNetwork/1404.0.5 Darwin/22.2.0"

_HOOK_INSTALLED = False


def ensure_coreadi_env(binary: Path) -> None:
    """Point machoadi at our CoreADI.x86_64 (absolute path required)."""
    path = Path(binary).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    os.environ["COREADI_PATH"] = str(path)
    default = (
        ROOT
        / "vendor/os-findmy-e/ext/itunes/mac/coreadi-pkg/rootfs"
        / "System/Library/PrivateFrameworks/CoreADI.framework/Versions/A/CoreADI.x86_64"
    )
    default.parent.mkdir(parents=True, exist_ok=True)
    if not default.exists():
        try:
            default.symlink_to(path)
        except OSError:
            pass


def install_provider_hook() -> None:
    """Teach FindMy Account.from_json about type=macCoreAdi."""
    global _HOOK_INSTALLED
    if _HOOK_INSTALLED:
        return
    import findmy.reports.account as account_mod
    import findmy.reports.anisette as anisette_mod

    original = anisette_mod.get_provider_from_mapping

    def patched(mapping, *, libs_path=None):  # type: ignore[no-untyped-def]
        if isinstance(mapping, dict) and mapping.get("type") == "macCoreAdi":
            return MacCoreAdiProvider.from_json(mapping)
        return original(mapping, libs_path=libs_path)

    anisette_mod.get_provider_from_mapping = patched
    # account.py binds the symbol at import time — patch both.
    account_mod.get_provider_from_mapping = patched
    _HOOK_INSTALLED = True


class MacCoreAdiProvider(BaseAnisetteProvider):
    """OTP/MID from emulated Mac CoreADI state directory."""

    def __init__(self, state: str | Path, *, timeout: float = 180.0) -> None:
        self._state = Path(state).resolve()
        identity_path = self._state / "identity.json"
        if not identity_path.is_file():
            raise FileNotFoundError(
                f"{identity_path} missing; run: python scripts/provision_macadi.py"
            )
        self.identity: dict[str, Any] = json.loads(identity_path.read_text())
        self._timeout = timeout
        self._window: int | None = None
        self._headers: dict[str, str] | None = None
        super().__init__()

    def _fetch(self) -> dict[str, str]:
        window = int(time.time()) // WINDOW
        if self._headers is None or window != self._window:
            env = os.environ.copy()
            if "COREADI_PATH" not in env:
                default_bin = ROOT / "bin" / "CoreADI.x86_64"
                if default_bin.is_file():
                    env["COREADI_PATH"] = str(default_bin.resolve())
            done = subprocess.run(
                [sys.executable, str(CLI), "headers", "--state", str(self._state)],
                capture_output=True,
                text=True,
                timeout=self._timeout,
                env=env,
                cwd=str(MACHODI),
            )
            if done.returncode != 0:
                raise RuntimeError(
                    f"mac_anisette headers failed ({done.returncode}):\n{done.stderr.strip()}"
                )
            self._headers = json.loads(done.stdout)
            self._window = window
        return self._headers

    @property
    @override
    def otp(self) -> str:
        return self._fetch()["X-Apple-I-MD"]

    @property
    @override
    def machine(self) -> str:
        return self._fetch()["X-Apple-I-MD-M"]

    @property
    @override
    def router(self) -> str:
        return str(self._fetch().get("X-Apple-I-MD-RINFO") or "50660608")

    @property
    @override
    def timestamp(self) -> str:
        return self._fetch()["X-Apple-I-Client-Time"]

    @property
    @override
    def client(self) -> str:
        return self.identity.get("client_info") or _CLIENT

    @property
    @override
    def user_agent(self) -> str:
        return _USER_AGENT

    @property
    def serial(self) -> str:
        return str(self.identity.get("serial") or "0")

    @property
    def uid(self) -> str:
        return str(self.identity["local_user_uuid"])

    @property
    def devid(self) -> str:
        return str(self.identity["device_id"])

    @override
    async def get_headers(
        self,
        user_id: str,
        device_id: str,
        serial: str = "0",
        with_client_info: bool = False,
    ) -> dict[str, str]:
        # Always use provisioned identity; ignore random uid/devid from account.
        # Never ask base class for with_client_info (it injects Xcode, refused since Sep 2026).
        headers = await super().get_headers(
            self.uid,
            self.devid,
            self.serial,
            with_client_info=False,
        )
        headers["X-Mme-Client-Info"] = self.client
        return headers

    @override
    async def close(self) -> None:
        self._headers = None
        self._window = None

    @override
    def to_json(self, dst: str | Path | None = None, /) -> dict:
        mapping = {"type": "macCoreAdi", "state": str(self._state)}
        if dst is not None:
            Path(dst).write_text(json.dumps(mapping, indent=2))
        return mapping

    @classmethod
    @override
    def from_json(cls, val: str | Path | dict, /) -> MacCoreAdiProvider:
        if not isinstance(val, dict):
            val = json.loads(Path(val).read_text())
        state = Path(val["state"])
        if not state.is_absolute():
            base = Path(os.environ.get("FINDMY_WORKDIR") or ROOT)
            state = (base / state).resolve()
        return cls(state)
