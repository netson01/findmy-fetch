"""Pack and unpack the Find My v2 session snapshot stored in Cloudflare KV."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def pack_state(workdir: Path, keys_dir: Path | None = None) -> dict:
    workdir = Path(workdir)
    account_path = workdir / "account.json"
    if not account_path.is_file():
        raise FileNotFoundError(f"missing {account_path}")
    account = json.loads(account_path.read_text())
    anisette = account.get("anisette")
    if isinstance(anisette, dict) and anisette.get("type") == "macCoreAdi":
        anisette = dict(anisette)
        anisette["state"] = "state/macadi"
        account["anisette"] = anisette

    macadi = workdir / "state" / "macadi"
    identity = macadi / "identity.json"
    if not identity.is_file():
        raise FileNotFoundError(f"missing {identity}")
    store = {}
    store_dir = macadi / "store"
    if store_dir.is_dir():
        for path in sorted(store_dir.iterdir()):
            if path.is_file() and not path.name.endswith(".lck"):
                store[path.name] = _b64(path.read_bytes())

    keys = {}
    folder = Path(keys_dir) if keys_dir else workdir / "keys"
    if folder.is_dir():
        for path in sorted(folder.glob("*.json")):
            keys[path.name] = json.loads(path.read_text())

    prov = None
    if (workdir / "prov_data.json").is_file():
        prov = json.loads((workdir / "prov_data.json").read_text())
        if isinstance(prov, dict) and prov.get("type") == "macCoreAdi":
            prov = dict(prov)
            prov["state"] = "state/macadi"

    alignment = {}
    if (workdir / "alignment.json").is_file():
        alignment = json.loads((workdir / "alignment.json").read_text())

    return {
        "version": 1,
        "account": account,
        "prov": prov,
        "alignment": alignment,
        "macadi": {
            "identity": json.loads(identity.read_text()),
            "store": store,
        },
        "keys": keys,
    }


def unpack_state(snapshot: dict, workdir: Path) -> None:
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        raise ValueError("unsupported state snapshot")
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    macadi = workdir / "state" / "macadi"
    store_dir = macadi / "store"
    store_dir.mkdir(parents=True, exist_ok=True)

    account = dict(snapshot["account"])
    anisette = account.get("anisette")
    if isinstance(anisette, dict) and anisette.get("type") == "macCoreAdi":
        anisette = dict(anisette)
        anisette["state"] = str(macadi.resolve())
        account["anisette"] = anisette
    account_path = workdir / "account.json"
    account_path.write_text(json.dumps(account, indent=2))
    os.chmod(account_path, 0o600)

    if snapshot.get("prov"):
        prov = dict(snapshot["prov"])
        if prov.get("type") == "macCoreAdi":
            prov["state"] = str(macadi.resolve())
        prov_path = workdir / "prov_data.json"
        prov_path.write_text(json.dumps(prov, indent=2))
        os.chmod(prov_path, 0o600)

    (workdir / "alignment.json").write_text(json.dumps(snapshot.get("alignment") or {}, indent=2))

    macadi_data = snapshot["macadi"]
    (macadi / "identity.json").write_text(json.dumps(macadi_data["identity"], indent=2) + "\n")
    for name, blob in (macadi_data.get("store") or {}).items():
        if "/" in name or name.endswith(".lck"):
            continue
        (store_dir / name).write_bytes(_unb64(blob))

    keys_dir = workdir / "keys"
    keys_dir.mkdir(exist_ok=True)
    for name, data in (snapshot.get("keys") or {}).items():
        if "/" in name:
            continue
        (keys_dir / name).write_text(json.dumps(data, indent=2))
